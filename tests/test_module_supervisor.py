"""Tests for the Joulina Core runtime module supervisor."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[1]
    / "joulina_apps"
    / "rootfs"
    / "module_supervisor.py"
)
SPEC = importlib.util.spec_from_file_location("joulina_module_supervisor", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_resolve_ui_asset_stays_in_core_bundle(tmp_path) -> None:
    component = tmp_path / "joulina_app_store"
    (component / "www").mkdir(parents=True)
    (component / "brand").mkdir()
    (component / "www" / "app.js").write_text("export {};\n")
    (component / "brand" / "icon.png").write_bytes(b"png")

    assert MODULE.resolve_ui_asset(component, "app.js") == (
        component / "www" / "app.js"
    ).resolve()
    assert MODULE.resolve_ui_asset(component, "brand/icon.png") == (
        component / "brand" / "icon.png"
    ).resolve()
    MODULE.COMPONENTS = tmp_path
    MODULE.APP_RUNTIME_ROOT = tmp_path / "core-apps"
    app = tmp_path / "joulina_chromium_bridge"
    (app / "www").mkdir(parents=True)
    (app / "www" / "bridge.js").write_text("export {};\n")
    assert MODULE.resolve_ui_asset(component, "apps/joulina_chromium_bridge/bridge.js") == (
        app / "www" / "bridge.js"
    ).resolve()
    runtime_app = MODULE.APP_RUNTIME_ROOT / "joulina_chromium_bridge"
    (runtime_app / "www").mkdir(parents=True)
    (runtime_app / "www" / "bridge.js").write_text("export {runtime: true};\n")
    assert MODULE.resolve_ui_asset(component, "apps/joulina_chromium_bridge/bridge.js") == (
        runtime_app / "www" / "bridge.js"
    ).resolve()
    try:
        MODULE.resolve_ui_asset(component, "../secrets.json")
    except ValueError:
        pass
    else:
        raise AssertionError("unsafe Core UI path was accepted")


def test_discover_accepts_declared_safe_module(tmp_path) -> None:
    component = tmp_path / "joulina_tracking"
    module_dir = component / "joulina_modules" / "engine"
    module_dir.mkdir(parents=True)
    (component / "manifest.json").write_text(
        json.dumps(
            {
                "domain": "joulina_tracking",
                "joulina": {
                    "modules": [
                        {
                            "id": "engine",
                            "version": "1.0.0",
                            "entrypoint": "joulina_modules/engine/main.py",
                        }
                    ]
                },
            }
        )
    )
    (module_dir / "main.py").write_text("print('ready')\n")
    MODULE.COMPONENTS = tmp_path

    discovered = MODULE.discover()

    assert list(discovered) == ["joulina_tracking.engine"]
    assert discovered["joulina_tracking.engine"][1]["owner"] == "joulina_tracking"


def test_discover_accepts_core_runtime_app_without_ha_adapter(tmp_path) -> None:
    """Core runtime apps are discovered outside custom_components."""
    runtime_root = tmp_path / "core-apps"
    app = runtime_root / "joulina_example"
    module_dir = app / "joulina_modules" / "engine"
    module_dir.mkdir(parents=True)
    (app / "manifest.json").write_text(
        json.dumps(
            {
                "domain": "joulina_example",
                "joulina": {
                    "runtime": "joulina_core",
                    "modules": [
                        {
                            "id": "engine",
                            "entrypoint": "joulina_modules/engine/main.py",
                        }
                    ],
                },
            }
        )
    )
    (module_dir / "main.py").write_text("print('ready')\n")
    MODULE.COMPONENTS = tmp_path / "custom-components"
    MODULE.APP_RUNTIME_ROOT = runtime_root

    discovered = MODULE.discover()

    assert list(discovered) == ["joulina_example.engine"]
    assert discovered["joulina_example.engine"][0] == app


def test_discover_rejects_unsafe_entrypoint(tmp_path) -> None:
    component = tmp_path / "joulina_tracking"
    component.mkdir()
    (component / "manifest.json").write_text(
        json.dumps(
            {
                "domain": "joulina_tracking",
                "joulina": {
                    "modules": [
                        {"id": "engine", "entrypoint": "../../outside.py"}
                    ]
                },
            }
        )
    )
    MODULE.COMPONENTS = tmp_path
    MODULE.APP_RUNTIME_ROOT = tmp_path / "core-apps"

    assert MODULE.discover() == {}


def test_gateway_token_is_persisted(tmp_path) -> None:
    MODULE.GATEWAY_TOKEN_PATH = tmp_path / "gateway-token"
    first = MODULE.ensure_gateway_token()
    second = MODULE.ensure_gateway_token()
    assert first
    assert first == second
    assert MODULE.GATEWAY_TOKEN_PATH.read_text() == first


def test_call_module_starts_missing_runtime_on_demand(tmp_path, monkeypatch) -> None:
    module_file = tmp_path / "module.py"
    module_file.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    print(json.dumps({'ok': True, 'paired': True}), flush=True)\n"
    )
    source = tmp_path
    spec = {
        "owner": "joulina_chromium_bridge",
        "id": "bridge",
        "entrypoint": "module.py",
    }
    monkeypatch.setattr(MODULE, "discover", lambda: {"joulina_chromium_bridge.bridge": (source, spec)})
    monkeypatch.setattr(
        MODULE,
        "start_module",
        lambda source, declared, digest: MODULE.RunningModule(
            key="joulina_chromium_bridge.bridge",
            source=source,
            fingerprint=digest,
            process=subprocess.Popen(
                [sys.executable, str(module_file)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ),
            python=Path(sys.executable),
            entrypoint=module_file,
            spec=declared,
        ),
    )
    running = {}
    try:
        result = MODULE.call_module(
            running,
            "joulina_chromium_bridge",
            "bridge",
            "consume_pairing",
            {"token": "test"},
        )
        assert result["paired"] is True
        assert "joulina_chromium_bridge.bridge" in running
    finally:
        for module in running.values():
            module.process.terminate()
            module.process.wait(timeout=5)


def test_call_module_uses_json_rpc_stdio(tmp_path) -> None:
    module_file = tmp_path / "module.py"
    module_file.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    request=json.loads(line)\n"
        "    print(json.dumps({'ok': True, 'result': request}), flush=True)\n"
    )
    process = subprocess.Popen(
        [sys.executable, str(module_file)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    running = MODULE.RunningModule(
        key="joulina_test.ping",
        source=tmp_path,
        fingerprint="test",
        process=process,
        python=Path(sys.executable),
        entrypoint=module_file,
        spec={"owner": "joulina_test", "id": "ping"},
    )
    try:
        response = MODULE.call_module(
            {running.key: running}, "joulina_test", "ping", "echo", {"value": 42}
        )
        assert response["result"] == {
            "operation": "echo",
            "payload": {"value": 42},
        }
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_validate_requirements_rejects_direct_urls(tmp_path) -> None:
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("git+https://example.invalid/module.git\n")

    try:
        MODULE.validate_requirements(requirements)
    except ValueError as err:
        assert "unsafe requirement" in str(err)
    else:
        raise AssertionError("unsafe module requirement was accepted")
