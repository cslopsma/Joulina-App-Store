"""Tests for the Joulina Core runtime module supervisor."""

from __future__ import annotations

import importlib.util
import json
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

    assert MODULE.discover() == {}


def test_validate_requirements_rejects_direct_urls(tmp_path) -> None:
    requirements = tmp_path / "requirements.txt"
    requirements.write_text("git+https://example.invalid/module.git\n")

    try:
        MODULE.validate_requirements(requirements)
    except ValueError as err:
        assert "unsafe requirement" in str(err)
    else:
        raise AssertionError("unsafe module requirement was accepted")
