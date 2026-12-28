"""Tests for dynamically registered Joulina runtime entities."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
from homeassistant.const import Platform

COMPONENT_PATH = Path(__file__).parents[1] / "custom_components" / "joulina_app_store"
PACKAGE_NAME = "joulina_runtime_entities_under_test"
PACKAGE = ModuleType(PACKAGE_NAME)
PACKAGE.__path__ = [str(COMPONENT_PATH)]
sys.modules[PACKAGE_NAME] = PACKAGE


def _load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(
        f"{PACKAGE_NAME}.{name}", COMPONENT_PATH / filename
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CONST_MODULE = _load_module("const", "const.py")
RUNTIME_MODULE = _load_module("runtime_entities", "runtime_entities.py")


class FakeHass:
    """Minimal Home Assistant state used by the runtime registry tests."""

    def __init__(self) -> None:
        self.data = {}


def test_platforms_follow_home_assistant_enum() -> None:
    """Core automatically adopts entity platforms added to Home Assistant."""
    excluded = {
        Platform.AI_TASK,
        Platform.CONVERSATION,
        Platform.NOTIFY,
        Platform.STT,
        Platform.TTS,
        Platform.WAKE_WORD,
    }

    assert set(CONST_MODULE.PLATFORMS) == set(Platform) - excluded


def test_virtual_platform_modules_follow_matrix() -> None:
    """Every current entity platform gets one thin synthetic adapter."""
    package = f"{PACKAGE_NAME}.virtual"
    virtual_package = ModuleType(package)
    virtual_package.__path__ = []
    sys.modules[package] = virtual_package

    RUNTIME_MODULE.install_virtual_platforms(package, CONST_MODULE.PLATFORMS)

    for platform in CONST_MODULE.PLATFORMS:
        module = importlib.import_module(f"{package}.{platform.value}")
        assert callable(module.async_setup_entry)
        assert callable(module.async_unload_entry)


@pytest.mark.asyncio
async def test_runtime_snapshot_adds_groups_and_removes_entities() -> None:
    """A module can live-sync devices/entities without a platform or HA restart."""
    hass = FakeHass()
    runtime = RUNTIME_MODULE.registry(hass)
    added = []

    def add_entities(entities, _update_before_add):
        added.extend(entities)

    await runtime.register_platform(Platform.SENSOR, add_entities)
    first = await runtime.sync(
        hass,
        "joulina_tracking",
        "presence",
        [
            {
                "platform": "sensor",
                "unique_id": "tracker_123_area",
                "name": "Area",
                "state": "Kitchen",
                "entity_category": "diagnostic",
                "device": {
                    "id": "tracker-123",
                    "name": "Tracker 123",
                    "model": "Presence tracker",
                    "manufacturer": "Joulina",
                    "area": "Kitchen",
                },
            }
        ],
    )

    assert first == {"created": 1, "updated": 0, "removed": 0}
    assert len(added) == 1
    assert added[0].unique_id == "joulina_app_store_joulina_tracking_presence_tracker_123_area"
    assert added[0].device_info["identifiers"] == {
        ("joulina_app_store", "joulina_tracking:presence:tracker-123")
    }

    second = await runtime.sync(hass, "joulina_tracking", "presence", [])

    assert second == {"created": 0, "updated": 0, "removed": 1}
    assert runtime.entities == {}
