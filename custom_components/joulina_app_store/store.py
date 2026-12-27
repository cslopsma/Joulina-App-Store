"""Download and install Joulina products from private repositories."""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

GITHUB_API = "https://api.github.com"
UPDATE_ASSET = "joulina-tracking.zip"
UPDATE_CHECKSUM = "SHA256SUMS"
MAX_RELEASE_BYTES = 20 * 1024 * 1024
MAX_CHECKSUM_BYTES = 64 * 1024
TARGET_DOMAIN = "joulina_tracking"


class UpdateError(Exception):
    """A recoverable private release update failure."""


@dataclass(frozen=True)
class ReleaseInfo:
    """Validated release metadata and asset URLs."""

    version: str
    tag: str
    release_url: str
    zip_url: str
    checksum_url: str


def normalize_version(value: str) -> str:
    """Return a semantic version without a leading v."""
    return value.removeprefix("v").strip()


def parse_release(data: dict[str, Any], repository: str) -> ReleaseInfo:
    """Extract the required Joulina assets from a GitHub release response."""
    assets = {asset.get("name"): asset.get("url") for asset in data.get("assets", [])}
    zip_url = assets.get(UPDATE_ASSET)
    checksum_url = assets.get(UPDATE_CHECKSUM)
    if not zip_url or not checksum_url:
        raise UpdateError(f"Release must contain {UPDATE_ASSET} and {UPDATE_CHECKSUM}")

    for asset_url in (zip_url, checksum_url):
        parsed = urlparse(str(asset_url))
        expected_prefix = f"/repos/{repository}/releases/assets/"
        if parsed.scheme != "https" or parsed.netloc != "api.github.com":
            raise UpdateError("Release asset URL is not a GitHub API URL")
        if not parsed.path.startswith(expected_prefix):
            raise UpdateError("Release asset does not belong to the configured repository")

    tag = str(data.get("tag_name") or "")
    if not tag:
        raise UpdateError("Release has no tag name")
    version = normalize_version(tag)
    if not version:
        raise UpdateError("Release has an invalid version tag")

    return ReleaseInfo(
        version=version,
        tag=tag,
        release_url=str(data.get("html_url") or ""),
        zip_url=str(zip_url),
        checksum_url=str(checksum_url),
    )


def expected_checksum(checksums: str) -> str:
    """Return the SHA-256 digest for the release ZIP."""
    for line in checksums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == UPDATE_ASSET:
            digest = parts[0].lower()
            if len(digest) == 64 and all(char in "0123456789abcdef" for char in digest):
                return digest
            raise UpdateError("Release checksum is malformed")
    raise UpdateError(f"No checksum found for {UPDATE_ASSET}")


def verify_archive(payload: bytes, checksum: str) -> zipfile.ZipFile:
    """Verify release integrity and return a safe in-memory archive."""
    actual = hashlib.sha256(payload).hexdigest()
    if not hmac.compare_digest(actual, expected_checksum(checksum)):
        raise UpdateError("Release checksum mismatch")

    try:
        archive = zipfile.ZipFile(BytesIO(payload))
        names = archive.namelist()
    except zipfile.BadZipFile as err:
        raise UpdateError("Release asset is not a valid ZIP") from err

    if "manifest.json" not in names or "__init__.py" not in names:
        raise UpdateError("Release ZIP does not contain the Joulina component root")
    if any(Path(name).is_absolute() or ".." in Path(name).parts for name in names):
        raise UpdateError("Release ZIP contains an unsafe path")
    return archive


class JoulinaAppStore:
    """Fetch, validate, back up, and install a private GitHub app release."""

    def __init__(self, hass: HomeAssistant, repository: str, token: str) -> None:
        """Initialize the App Store for one private repository."""
        self.hass = hass
        self.repository = repository.strip().strip("/")
        self.token = token.strip()

    @property
    def headers(self) -> dict[str, str]:
        """Return authenticated GitHub API headers."""
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def latest_release(self) -> ReleaseInfo:
        """Fetch and parse the latest private GitHub release."""
        if not self.token:
            raise UpdateError("No GitHub token configured")

        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        session = async_get_clientsession(self.hass)
        url = f"{GITHUB_API}/repos/{self.repository}/releases/latest"
        async with session.get(url, headers=self.headers) as response:
            if response.status == 404:
                raise UpdateError("Release or repository not found; check token permissions")
            if response.status != 200:
                raise UpdateError(f"GitHub release request failed with HTTP {response.status}")
            return parse_release(await response.json(), self.repository)

    async def install(self, release: ReleaseInfo) -> Path | None:
        """Download and install a validated release."""
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        session = async_get_clientsession(self.hass)
        asset_headers = {**self.headers, "Accept": "application/octet-stream"}
        async with session.get(release.zip_url, headers=asset_headers) as response:
            if response.status != 200:
                raise UpdateError(f"ZIP download failed with HTTP {response.status}")
            if int(response.headers.get("Content-Length", 0)) > MAX_RELEASE_BYTES:
                raise UpdateError("Release ZIP exceeds the 20 MiB limit")
            payload = await response.read()
        async with session.get(release.checksum_url, headers=asset_headers) as response:
            if response.status != 200:
                raise UpdateError(f"Checksum download failed with HTTP {response.status}")
            if int(response.headers.get("Content-Length", 0)) > MAX_CHECKSUM_BYTES:
                raise UpdateError("Checksum asset is unexpectedly large")
            checksums = await response.text()

        if len(payload) > MAX_RELEASE_BYTES or len(checksums.encode()) > MAX_CHECKSUM_BYTES:
            raise UpdateError("Release assets exceed safe size limits")

        archive = verify_archive(payload, checksums)
        return await self.hass.async_add_executor_job(
            self._install_archive, archive, release.version
        )

    def _install_archive(self, archive: zipfile.ZipFile, version: str) -> Path | None:
        """Install an archive with rollback when a previous component exists."""
        from homeassistant.util.dt import utcnow

        component_dir = Path(self.hass.config.path("custom_components", TARGET_DOMAIN))
        backups_dir = Path(self.hass.config.path("backups", TARGET_DOMAIN))
        work_dir = component_dir.parent / f".{TARGET_DOMAIN}_install_{version}"
        backup_dir = backups_dir / f"{version}-{utcnow().strftime('%Y%m%d-%H%M%S-%f')}"
        backup_created = False

        for stale_dir in component_dir.parent.glob(f".{TARGET_DOMAIN}_update_*"):
            if stale_dir.is_dir():
                shutil.rmtree(stale_dir, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True)
        try:
            archive.extractall(work_dir)
            manifest_path = work_dir / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            if manifest.get("domain") != TARGET_DOMAIN:
                raise UpdateError("Downloaded manifest has the wrong integration domain")
            if normalize_version(str(manifest.get("version", ""))) != normalize_version(version):
                raise UpdateError("Downloaded manifest version does not match the release tag")

            if component_dir.exists():
                backups_dir.mkdir(parents=True, exist_ok=True)
                shutil.copytree(component_dir, backup_dir)
                backup_created = True

            try:
                shutil.rmtree(component_dir, ignore_errors=True)
                shutil.copytree(work_dir, component_dir)
            except Exception as err:
                shutil.rmtree(component_dir, ignore_errors=True)
                if backup_created:
                    shutil.copytree(backup_dir, component_dir)
                    raise UpdateError("Installation failed; previous component restored") from err
                raise UpdateError("Installation failed; partial component removed") from err

            return backup_dir if backup_created else None
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
