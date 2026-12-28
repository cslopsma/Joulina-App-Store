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


def test_module_signature_changes_with_entrypoint(tmp_path, monkeypatch) -> None:
    component = tmp_path / "joulina_tracking"
    module_dir = component / "joulina_modules" / "google_auth"
    module_dir.mkdir(parents=True)
    entrypoint = module_dir / "auth_bridge.py"
    entrypoint.write_text("print('v1')\n")
    requirements = module_dir / "requirements.txt"
    requirements.write_text("aiohttp>=3.11\n")
    (component / "manifest.json").write_text(json.dumps({
        "domain": "joulina_tracking",
        "joulina": {"modules": [{
            "id": "google_auth",
            "entrypoint": "joulina_modules/google_auth/auth_bridge.py",
            "requirements": "joulina_modules/google_auth/requirements.txt",
            "autostart": False,
        }]},
    }))
    monkeypatch.setattr(MODULE, "COMPONENTS", tmp_path)
    runtime = MODULE.BrowserRuntime()

    before = runtime._module_signature("joulina_tracking", "google_auth")
    entrypoint.write_text("print('v2')\n")
    after = runtime._module_signature("joulina_tracking", "google_auth")

    assert before != after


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
