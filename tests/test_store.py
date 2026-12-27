"""Security tests for the public Joulina App Store."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import sys
import zipfile
from pathlib import Path

import pytest

STORE_PATH = (
    Path(__file__).parents[1] / "custom_components" / "joulina_app_store" / "store.py"
)
STORE_SPEC = importlib.util.spec_from_file_location("joulina_store_under_test", STORE_PATH)
assert STORE_SPEC and STORE_SPEC.loader
STORE_MODULE = importlib.util.module_from_spec(STORE_SPEC)
sys.modules[STORE_SPEC.name] = STORE_MODULE
STORE_SPEC.loader.exec_module(STORE_MODULE)
JoulinaAppStore = STORE_MODULE.JoulinaAppStore
UpdateError = STORE_MODULE.UpdateError
expected_checksum = STORE_MODULE.expected_checksum
parse_release = STORE_MODULE.parse_release
verify_archive = STORE_MODULE.verify_archive

REPOSITORY = "owner/private-repo"


class FakeConfig:
    """Minimal Home Assistant config path helper."""

    def __init__(self, root) -> None:
        """Store the temporary config root."""
        self.root = root

    def path(self, *parts: str) -> str:
        """Build a path below the temporary config root."""
        return str(self.root.joinpath(*parts))


class FakeHass:
    """Minimal Home Assistant instance for local installer tests."""

    def __init__(self, config_root) -> None:
        """Attach the fake config."""
        self.config = FakeConfig(config_root)


def release(assets: list[dict] | None = None) -> dict:
    """Build representative GitHub release metadata."""
    if assets is None:
        assets = [
            {
                "name": "joulina-tracking.zip",
                "url": "https://api.github.com/repos/owner/private-repo/releases/assets/1",
            },
            {
                "name": "SHA256SUMS",
                "url": "https://api.github.com/repos/owner/private-repo/releases/assets/2",
            },
        ]
    return {
        "tag_name": "v0.3.16",
        "html_url": "https://github.com/owner/private-repo/releases/tag/v0.3.16",
        "assets": assets,
    }


def archive_bytes(entries: dict[str, bytes]) -> bytes:
    """Create an in-memory component archive."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_parse_release_accepts_only_matching_github_assets() -> None:
    """A release must belong to the configured private repository."""
    parsed = parse_release(release(), REPOSITORY)
    assert parsed.version == "0.3.16"

    hostile = release()
    hostile["assets"][0]["url"] = (
        "https://api.github.com/repos/other/private-repo/releases/assets/1"
    )
    with pytest.raises(UpdateError, match="configured repository"):
        parse_release(hostile, REPOSITORY)


def test_expected_checksum_accepts_normal_sha256sum_format() -> None:
    """The checksum parser supports standard SHA-256 output."""
    digest = "a" * 64
    assert (
        expected_checksum(f"{digest}  custom-joulina-app.zip\n", "custom-joulina-app.zip")
        == digest
    )


def test_verify_archive_rejects_checksum_mismatch() -> None:
    """A changed release archive cannot be installed."""
    payload = archive_bytes({"manifest.json": b"{}", "__init__.py": b""})
    with pytest.raises(UpdateError, match="checksum mismatch"):
        verify_archive(
            payload, f"{'0' * 64}  custom-joulina-app.zip", "custom-joulina-app.zip"
        )


def test_verify_archive_rejects_unsafe_paths() -> None:
    """ZIP traversal paths are rejected before extraction."""
    payload = archive_bytes(
        {"manifest.json": b"{}", "__init__.py": b"", "../escape": b"x"}
    )
    digest = hashlib.sha256(payload).hexdigest()
    with pytest.raises(UpdateError, match="unsafe path"):
        verify_archive(payload, f"{digest}  custom-joulina-app.zip", "custom-joulina-app.zip")


def test_install_archive_creates_deleted_component_without_backup(tmp_path) -> None:
    """A first install succeeds when the target component directory is absent."""
    payload = archive_bytes(
        {
            "manifest.json": (
                b'{"domain":"joulina_tracking","name":"Joulina-Tracking",'
                b'"version":"0.3.16"}'
            ),
            "__init__.py": b"DOMAIN = 'joulina_tracking'",
        }
    )
    asset_name = "joulina-tracking.zip"
    checksum = f"{hashlib.sha256(payload).hexdigest()}  {asset_name}"
    archive = verify_archive(payload, checksum, asset_name)
    store = JoulinaAppStore(FakeHass(tmp_path), REPOSITORY, "token")

    result = store._install_archive(archive, "0.3.16")

    component = tmp_path / "custom_components" / "joulina_tracking"
    assert result.backup_path is None
    assert result.domain == "joulina_tracking"
    assert result.name == "Joulina-Tracking"
    assert result.launch_path == "/tracking"
    assert (component / "manifest.json").is_file()
    assert not list((tmp_path / "custom_components").glob(".joulina_install_*"))
