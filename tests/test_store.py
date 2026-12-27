"""Security tests for the public Joulina App Store."""

from __future__ import annotations

import hashlib
import io
import zipfile

import pytest

from custom_components.joulina_app_store.store import (
    UpdateError,
    expected_checksum,
    parse_release,
    verify_archive,
)

REPOSITORY = "owner/private-repo"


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
    assert expected_checksum(f"{digest}  joulina-tracking.zip\n") == digest


def test_verify_archive_rejects_checksum_mismatch() -> None:
    """A changed release archive cannot be installed."""
    payload = archive_bytes({"manifest.json": b"{}", "__init__.py": b""})
    with pytest.raises(UpdateError, match="checksum mismatch"):
        verify_archive(payload, f"{'0' * 64}  joulina-tracking.zip")


def test_verify_archive_rejects_unsafe_paths() -> None:
    """ZIP traversal paths are rejected before extraction."""
    payload = archive_bytes(
        {"manifest.json": b"{}", "__init__.py": b"", "../escape": b"x"}
    )
    digest = hashlib.sha256(payload).hexdigest()
    with pytest.raises(UpdateError, match="unsafe path"):
        verify_archive(payload, f"{digest}  joulina-tracking.zip")
