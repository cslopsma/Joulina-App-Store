"""Tests for persisted browser-profile lifecycle."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[1]
    / "joulina_apps"
    / "rootfs"
    / "browser_launcher.py"
)
SPEC = importlib.util.spec_from_file_location("joulina_browser_launcher", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_failed_auth_preserves_chromium_profile(tmp_path, monkeypatch) -> None:
    runtime = tmp_path / "joulina_tracking" / "google_auth"
    profile = runtime / "chrome-profile"
    profile.mkdir(parents=True)
    marker = profile / "remembered-session"
    marker.write_text("session")
    (runtime / "auth-status.json").write_text(json.dumps({"state": "error"}))
    monkeypatch.setattr(MODULE, "RUNTIME_ROOT", tmp_path)

    MODULE.BrowserRuntime()._cleanup_temporary_runtime(
        "joulina_tracking", "google_auth"
    )

    assert marker.is_file()


def test_completed_auth_removes_chromium_profile(tmp_path, monkeypatch) -> None:
    runtime = tmp_path / "joulina_tracking" / "google_auth"
    profile = runtime / "chrome-profile"
    profile.mkdir(parents=True)
    marker = profile / "remembered-session"
    marker.write_text("session")
    status_path = runtime / "auth-status.json"
    status_path.write_text(json.dumps({"state": "completed"}))
    monkeypatch.setattr(MODULE, "RUNTIME_ROOT", tmp_path)

    MODULE.BrowserRuntime()._cleanup_temporary_runtime(
        "joulina_tracking", "google_auth"
    )

    assert profile.is_dir()
    assert not marker.exists()
    assert not status_path.exists()
