"""Download and install Joulina products from private repositories."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import shutil
import time
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from .contracts import ContractError, contract_from_manifest

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

def declared_launch_path(manifest: dict[str, Any]) -> str:
    """Return the panel route an installed product declares in its own manifest."""
    contract = manifest.get("joulina") if isinstance(manifest.get("joulina"), dict) else {}
    panel = contract.get("panel") if isinstance(contract.get("panel"), dict) else {}
    path = manifest.get("launch_path") or contract.get("launch_path") or panel.get("path")
    return f"/{str(path).strip('/')}" if path else ""


def backups_oldest_first(root: Path) -> list[str]:
    """List restorable backups by creation time; version text sorts 0.3.99 last."""

    def created(name: str) -> tuple[str, str]:
        stamp = re.search(r"\d{8}-\d{6}(?:-\d+)?$", name)
        return (stamp.group(0) if stamp else "", name)

    return sorted(
        (
            path.name
            for path in root.iterdir()
            if path.is_dir()
            and not path.name.startswith("rollback-")
            and (path / "manifest.json").is_file()
        ),
        key=created,
    )


def replace_component(component: Path, source: Path) -> None:
    """Swap one app directory by rename, so nothing ever reads a partial app."""
    staged = component.with_name(f".{component.name}.new")
    previous = component.with_name(f".{component.name}.old")
    component.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(staged, ignore_errors=True)
    shutil.rmtree(previous, ignore_errors=True)
    try:
        shutil.copytree(source, staged)
        if component.exists():
            component.rename(previous)
        try:
            staged.rename(component)
        except OSError:
            if previous.exists():
                previous.rename(component)
            raise
    finally:
        shutil.rmtree(staged, ignore_errors=True)
        shutil.rmtree(previous, ignore_errors=True)


def local_installed_apps_sync(
    hass: HomeAssistant, core_modules: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Inventory installed Joulina products without catalog or network access."""
    roots = (
        Path(hass.config.path(".joulina_core", "apps")),
        Path(hass.config.path("custom_components")),
    )
    manifests: dict[str, dict[str, Any]] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for manifest_path in root.glob("joulina_*/manifest.json"):
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if not isinstance(manifest, dict):
                continue
            domain = str(manifest.get("domain") or manifest_path.parent.name).strip()
            if domain == "joulina_app_store":
                continue
            manifests.setdefault(domain, manifest)

    apps = []
    modules = core_modules or []
    for domain, manifest in manifests.items():
        contract = manifest.get("joulina") if isinstance(manifest.get("joulina"), dict) else {}
        runtime = str(contract.get("runtime") or "home_assistant")
        category = str(manifest.get("category") or contract.get("category") or (
            "addon" if runtime == "joulina_addon" else "app"
        ))
        fallback_name = domain.removeprefix("joulina_").replace("_", " ").title()
        apps.append(
            {
                "id": domain,
                "name": str(manifest.get("name") or fallback_name),
                "description": str(manifest.get("description") or contract.get("description") or "Lokaal geïnstalleerd Joulina-product."),
                "repository": str(manifest.get("repository") or contract.get("repository") or ""),
                "category": category,
                "runtime": runtime,
                "official": True,
                "dependencies": [],
                "joulina": contract,
                "contract": contract,
                "installed": True,
                "installed_version": str(manifest.get("version") or "0.0.0"),
                "installed_contract": contract,
                "installed_contract_compatible": True,
                "runtime_loaded": True,
                "contract_health": {"healthy": True, "missing_services": []},
                "backups": [],
                "latest_version": str(manifest.get("version") or "0.0.0"),
                "update_available": False,
                "release_url": None,
                "install_url": None,
                "launch_path": declared_launch_path(manifest),
                "repository_access": "local",
                "access_message": None,
                "token_configured": False,
                "connected": False,
                "error": None,
                "local_only": True,
                "modules": [
                    dict(module)
                    for module in modules
                    if isinstance(module, dict) and module.get("owner") == domain
                ],
            }
        )
    return sorted(apps, key=lambda app: (app["category"] != "app", str(app["name"])))


GITHUB_API = "https://api.github.com"
UPDATE_CHECKSUM = "SHA256SUMS"
MAX_RELEASE_BYTES = 20 * 1024 * 1024
MAX_CHECKSUM_BYTES = 64 * 1024
DOWNLOAD_CHUNK_BYTES = 64 * 1024
DOMAIN_PREFIX = "joulina_"
CORE_RUNTIME_KINDS = {"joulina_core", "joulina_addon"}
HOT_UPDATE_ROOTS = ("joulina_modules", "www", "brand")
HA_MANIFEST_METADATA_ONLY = {
    "documentation",
    "issue_tracker",
    "joulina",
    "version",
}


def _file_map(root: Path) -> dict[str, bytes]:
    """Return archive component files suitable for restart classification."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def _manifest_requires_restart(old: bytes, new: bytes) -> bool:
    """Ignore version and dynamic Joulina contract changes in app manifests."""
    try:
        old_data = json.loads(old.decode("utf-8-sig"))
        new_data = json.loads(new.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        return True
    for key in HA_MANIFEST_METADATA_ONLY:
        old_data.pop(key, None)
        new_data.pop(key, None)
    return old_data != new_data


def _const_requires_restart(old: bytes, new: bytes) -> bool:
    """Ignore a const.py change when only the release VERSION value changed."""
    try:
        pattern = r'(?m)^VERSION\s*=\s*["\'][^"\']+["\']\s*$'
        old_normalized = re.sub(pattern, "VERSION = <release>", old.decode())
        new_normalized = re.sub(pattern, "VERSION = <release>", new.decode())
    except UnicodeDecodeError:
        return True
    return old_normalized != new_normalized


def archive_requires_restart(old_root: Path, new_root: Path) -> bool:
    """Report whether replacing an app archive changes loaded HA adapter code."""
    if not old_root.is_dir():
        return True
    old_files = _file_map(old_root)
    new_files = _file_map(new_root)
    for relative in sorted(set(old_files) | set(new_files)):
        if old_files.get(relative) == new_files.get(relative):
            continue
        parts = Path(relative).parts
        if parts and parts[0] in HOT_UPDATE_ROOTS:
            continue
        if (
            relative == "manifest.json"
            and relative in old_files
            and relative in new_files
            and not _manifest_requires_restart(old_files[relative], new_files[relative])
        ):
            continue
        if (
            relative == "const.py"
            and relative in old_files
            and relative in new_files
            and not _const_requires_restart(old_files[relative], new_files[relative])
        ):
            continue
        if relative.endswith((".md", ".txt")) and parts and parts[0] != "joulina_modules":
            continue
        return True
    return False


def _progress(hass, repository: str) -> dict[str, Any]:
    """Return the mutable per-repository install progress record."""
    store = hass.data.setdefault("joulina_app_store_install_progress", {})
    return store.setdefault(repository, {})


def _set_progress(hass, repository: str, **values: Any) -> None:
    """Update install progress atomically enough for the event-loop polling service."""
    record = _progress(hass, repository)
    record.update(values)
    record["repository"] = repository
    record["updated_at"] = time.time()


class UpdateError(Exception):
    """A recoverable private release update failure."""


class RepositoryAccessError(UpdateError):
    """The configured key cannot read the private app repository."""


@dataclass(frozen=True)
class ReleaseInfo:
    """Validated release metadata and asset URLs."""

    version: str
    tag: str
    release_url: str
    zip_url: str
    checksum_url: str
    asset_name: str
    release_summary: str = ""


@dataclass(frozen=True)
class InstallResult:
    """Safe installed-app metadata returned from a release archive."""

    backup_path: Path | None
    domain: str
    name: str
    version: str
    launch_path: str
    contract: dict[str, Any] | None = None
    restart_required: bool = True
    core_runtime: bool = False


def normalize_version(value: str) -> str:
    """Return a semantic version without a leading v."""
    return value.removeprefix("v").strip()


def parse_release(data: dict[str, Any], repository: str) -> ReleaseInfo:
    """Extract the required Joulina assets from a GitHub release response."""
    assets = {asset.get("name"): asset.get("url") for asset in data.get("assets", [])}
    zip_assets = [name for name in assets if name and str(name).lower().endswith(".zip")]
    stable_asset_name = f"{repository.rsplit('/', 1)[-1].lower()}.zip"
    canonical_assets = [
        name for name in zip_assets if str(name).lower() == stable_asset_name
    ]
    if len(zip_assets) == 1:
        asset_name = zip_assets[0]
    elif len(canonical_assets) == 1:
        asset_name = canonical_assets[0]
    else:
        raise UpdateError(
            f"Release must contain {stable_asset_name} or exactly one ZIP"
        )
    if UPDATE_CHECKSUM not in assets:
        raise UpdateError(f"Release must contain {UPDATE_CHECKSUM}")
    zip_url = assets[asset_name]
    checksum_url = assets[UPDATE_CHECKSUM]
    if not zip_url or not checksum_url:
        raise UpdateError("Release assets are missing download URLs")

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
        asset_name=str(asset_name),
        release_summary=str(data.get("body") or "").strip(),
    )


def expected_checksum(checksums: str, asset_name: str) -> str:
    """Return the SHA-256 digest for the release ZIP."""
    for line in checksums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == asset_name:
            digest = parts[0].lower()
            if len(digest) == 64 and all(char in "0123456789abcdef" for char in digest):
                return digest
            raise UpdateError("Release checksum is malformed")
    raise UpdateError(f"No checksum found for {asset_name}")


def verify_archive(payload: bytes, checksum: str, asset_name: str) -> zipfile.ZipFile:
    """Verify release integrity and return a safe in-memory archive."""
    actual = hashlib.sha256(payload).hexdigest()
    if not hmac.compare_digest(actual, expected_checksum(checksum, asset_name)):
        raise UpdateError("Release checksum mismatch")

    try:
        archive = zipfile.ZipFile(BytesIO(payload))
        names = archive.namelist()
    except zipfile.BadZipFile as err:
        raise UpdateError("Release asset is not a valid ZIP") from err

    if "manifest.json" not in names:
        raise UpdateError("Release ZIP does not contain manifest.json")
    if any(Path(name).is_absolute() or ".." in Path(name).parts for name in names):
        raise UpdateError("Release ZIP contains an unsafe path")
    try:
        manifest = json.loads(archive.read("manifest.json").decode("utf-8-sig"))
    except (KeyError, UnicodeDecodeError, ValueError) as err:
        raise UpdateError("Release manifest is invalid") from err
    contract = manifest.get("joulina") or {}
    core_runtime = isinstance(contract, dict) and contract.get("runtime") in CORE_RUNTIME_KINDS
    if "__init__.py" not in names and not core_runtime:
        raise UpdateError("Release ZIP does not contain the Joulina component root")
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
            if response.status in (401, 403):
                raise RepositoryAccessError("Geen leestoegang tot deze repository")
            if response.status == 404:
                repository_url = f"{GITHUB_API}/repos/{self.repository}"
                async with session.get(repository_url, headers=self.headers) as repo_response:
                    if repo_response.status in (401, 403, 404):
                        raise RepositoryAccessError("Geen leestoegang tot deze repository")
                    if repo_response.status != 200:
                        raise UpdateError(
                            f"GitHub repository request failed with HTTP {repo_response.status}"
                        )
                raise UpdateError("Repository heeft nog geen gepubliceerde release")
            if response.status != 200:
                raise UpdateError(f"GitHub release request failed with HTTP {response.status}")
            return parse_release(await response.json(), self.repository)

    async def download_verified_release(self, release: ReleaseInfo) -> tuple[str, bytes]:
        """Download a safe release ZIP for browser-side delivery without exposing the key."""
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        session = async_get_clientsession(self.hass)
        asset_headers = {**self.headers, "Accept": "application/octet-stream"}
        async with session.get(release.checksum_url, headers=asset_headers) as response:
            if response.status != 200:
                if response.status in (401, 403, 404):
                    raise RepositoryAccessError("Geen leestoegang tot deze repository")
                raise UpdateError(f"Checksum download failed with HTTP {response.status}")
            if int(response.headers.get("Content-Length", 0)) > MAX_CHECKSUM_BYTES:
                raise UpdateError("Checksum asset is unexpectedly large")
            checksums = await response.text()
        if len(checksums.encode()) > MAX_CHECKSUM_BYTES:
            raise UpdateError("Checksum asset is unexpectedly large")

        async with session.get(release.zip_url, headers=asset_headers) as response:
            if response.status != 200:
                if response.status in (401, 403, 404):
                    raise RepositoryAccessError("Geen leestoegang tot deze repository")
                raise UpdateError(f"ZIP download failed with HTTP {response.status}")
            if int(response.headers.get("Content-Length", 0)) > MAX_RELEASE_BYTES:
                raise UpdateError("Release ZIP exceeds the 20 MiB limit")
            payload = await response.read()
        if len(payload) > MAX_RELEASE_BYTES:
            raise UpdateError("Release ZIP exceeds the 20 MiB limit")
        actual = hashlib.sha256(payload).hexdigest()
        if not hmac.compare_digest(actual, expected_checksum(checksums, release.asset_name)):
            raise UpdateError("Release checksum mismatch")
        try:
            with zipfile.ZipFile(BytesIO(payload)) as archive:
                for name in archive.namelist():
                    path = Path(name)
                    if path.is_absolute() or ".." in path.parts:
                        raise UpdateError("Release ZIP contains an unsafe path")
        except zipfile.BadZipFile as err:
            raise UpdateError("Release asset is not a valid ZIP") from err
        return release.asset_name, payload

    async def install(self, release: ReleaseInfo) -> InstallResult:
        """Download, validate, and install a release while reporting progress."""
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        _set_progress(
            self.hass,
            self.repository,
            phase="download_metadata",
            label="Release voorbereiden",
            percent=2,
            downloaded=0,
            total=0,
            running=True,
            error=None,
        )
        session = async_get_clientsession(self.hass)
        asset_headers = {**self.headers, "Accept": "application/octet-stream"}
        try:
            async with session.get(release.zip_url, headers=asset_headers) as response:
                if response.status != 200:
                    raise UpdateError(f"ZIP download failed with HTTP {response.status}")
                total = int(response.headers.get("Content-Length", 0))
                if total > MAX_RELEASE_BYTES:
                    raise UpdateError("Release ZIP exceeds the 20 MiB limit")
                _set_progress(
                    self.hass,
                    self.repository,
                    phase="downloading",
                    label="App downloaden",
                    percent=3,
                    downloaded=0,
                    total=total,
                )
                payload = bytearray()
                async for chunk in response.content.iter_chunked(DOWNLOAD_CHUNK_BYTES):
                    payload.extend(chunk)
                    if len(payload) > MAX_RELEASE_BYTES:
                        raise UpdateError("Release ZIP exceeds the 20 MiB limit")
                    percent = 3 + int((len(payload) / max(total, len(payload), 1)) * 67)
                    _set_progress(
                        self.hass,
                        self.repository,
                        phase="downloading",
                        label="App downloaden",
                        percent=percent,
                        downloaded=len(payload),
                        total=total,
                    )
                payload = bytes(payload)
        except Exception as err:
            _set_progress(
                self.hass,
                self.repository,
                phase="error",
                label="Download mislukt",
                running=False,
                error=str(err),
            )
            raise
        _set_progress(
            self.hass,
            self.repository,
            phase="verifying",
            label="Download verifiëren",
            percent=72,
            downloaded=len(payload),
            total=len(payload),
        )
        async with session.get(release.checksum_url, headers=asset_headers) as response:
            if response.status != 200:
                raise UpdateError(f"Checksum download failed with HTTP {response.status}")
            if int(response.headers.get("Content-Length", 0)) > MAX_CHECKSUM_BYTES:
                raise UpdateError("Checksum asset is unexpectedly large")
            checksums = await response.text()

        if len(payload) > MAX_RELEASE_BYTES or len(checksums.encode()) > MAX_CHECKSUM_BYTES:
            raise UpdateError("Release assets exceed safe size limits")

        try:
            archive = verify_archive(payload, checksums, release.asset_name)
        except Exception as err:
            _set_progress(
                self.hass,
                self.repository,
                phase="error",
                label="Downloadverificatie mislukt",
                running=False,
                error=str(err),
            )
            raise
        _set_progress(
            self.hass,
            self.repository,
            phase="installing",
            label="App installeren",
            percent=82,
        )
        try:
            result = await self.hass.async_add_executor_job(
                self._install_archive, archive, release.version
            )
        except Exception as err:
            _set_progress(
                self.hass,
                self.repository,
                phase="error",
                label="Installatie mislukt",
                running=False,
                error=str(err),
            )
            raise
        _set_progress(
            self.hass,
            self.repository,
            phase="complete",
            label="Installatie gereed",
            percent=100,
            running=False,
            error=None,
        )
        return result


    def _install_archive(self, archive: zipfile.ZipFile, version: str) -> InstallResult:
        """Install a validated Joulina archive and return its manifest metadata."""
        from homeassistant.util.dt import utcnow

        work_root = Path(self.hass.config.path("custom_components"))
        work_dir = work_root / f".joulina_install_{version}"
        backup_created = False
        domain = ""
        component_dir: Path | None = None
        backup_dir: Path | None = None

        shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True)
        try:
            archive.extractall(work_dir)
            manifest_path = work_dir / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            try:
                contract = contract_from_manifest(manifest)
                if contract:
                    for module in contract.modules:
                        entrypoint = work_dir / module.entrypoint
                        if not entrypoint.is_file():
                            raise ContractError(
                                f"Core module {module.module_id} entrypoint is missing"
                            )
                        if module.requirements and not (
                            work_dir / module.requirements
                        ).is_file():
                            raise ContractError(
                                f"Core module {module.module_id} requirements are missing"
                            )
            except ContractError as err:
                raise UpdateError(f"Invalid Joulina contract: {err}") from err
            domain = str(manifest.get("domain") or "")
            if not domain.startswith(DOMAIN_PREFIX) or not domain.replace("_", "").isalnum():
                raise UpdateError("Downloaded manifest is not a Joulina app domain")
            if normalize_version(str(manifest.get("version", ""))) != normalize_version(version):
                raise UpdateError("Downloaded manifest version does not match the release tag")

            core_runtime = (
                isinstance(manifest.get("joulina"), dict)
                and manifest["joulina"].get("runtime") in CORE_RUNTIME_KINDS
            )
            component_dir = (
                Path(self.hass.config.path(".joulina_core", "apps", domain))
                if core_runtime
                else work_root / domain
            )
            backups_dir = Path(self.hass.config.path("backups", domain))
            backup_dir = backups_dir / f"{version}-{utcnow().strftime('%Y%m%d-%H%M%S-%f')}"


            for stale_dir in work_root.glob(f".{domain}_update_*"):
                if stale_dir.is_dir():
                    shutil.rmtree(stale_dir, ignore_errors=True)
            for stale_dir in work_root.glob(".joulina_install_*"):
                if stale_dir != work_dir and stale_dir.is_dir():
                    shutil.rmtree(stale_dir, ignore_errors=True)

            restart_required = (
                False if core_runtime else archive_requires_restart(component_dir, work_dir)
            )
            if component_dir.exists():
                backups_dir.mkdir(parents=True, exist_ok=True)
                shutil.copytree(
                    component_dir, backup_dir, ignore=shutil.ignore_patterns("__pycache__")
                )
                backup_created = True

            try:
                replace_component(component_dir, work_dir)
            except OSError as err:
                raise UpdateError(
                    "Installation failed; the previous version is unchanged"
                    if backup_created
                    else "Installation failed; nothing was installed"
                ) from err

            launch_path = declared_launch_path(manifest) or (
                f"/{domain.removeprefix(DOMAIN_PREFIX).replace('_', '-')}"
            )
            return InstallResult(
                backup_path=backup_dir if backup_created else None,
                domain=domain,
                name=str(manifest.get("name") or domain),
                version=version,
                launch_path=launch_path,
                contract=dict(manifest["joulina"]) if contract else None,
                restart_required=restart_required,
                core_runtime=core_runtime,
            )
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)


def clear_install_progress(hass, repository: str) -> None:
    """Remove completed or failed temporary progress state."""
    progress = hass.data.get("joulina_app_store_install_progress", {})
    progress.pop(repository, None)
