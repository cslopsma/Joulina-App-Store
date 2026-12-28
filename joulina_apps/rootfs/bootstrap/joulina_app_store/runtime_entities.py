"""Dynamic entity bridge for app-owned Joulina runtime modules."""

from __future__ import annotations

import sys
from importlib.util import find_spec
from types import ModuleType
from typing import TYPE_CHECKING, Any

from homeassistant.const import EntityCategory, Platform
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

DATA_RUNTIME_ENTITIES = f"{DOMAIN}_runtime_entities"


class JoulinaRuntimeEntity(Entity):
    """One entity driven by a module-owned runtime snapshot."""

    _attr_has_entity_name = True

    def __init__(self, hass: HomeAssistant, spec: dict[str, Any]) -> None:
        self.hass = hass
        self.update_spec(spec)

    def update_spec(self, spec: dict[str, Any]) -> None:
        """Apply one validated runtime entity snapshot."""
        owner = str(spec["owner"])
        module_id = str(spec["module"])
        self.spec = dict(spec)
        self._attr_unique_id = f"{DOMAIN}_{owner}_{module_id}_{spec['unique_id']}"
        self._attr_name = str(spec.get("name") or spec["unique_id"])
        self._attr_icon = spec.get("icon")
        self._attr_available = bool(spec.get("available", True))
        self._attr_should_poll = False
        if entity_category := spec.get("entity_category"):
            try:
                self._attr_entity_category = EntityCategory(entity_category)
            except ValueError:
                self._attr_entity_category = None
        device = spec.get("device") or {}
        if isinstance(device, dict) and device.get("id"):
            device_id = f"{owner}:{module_id}:{device['id']}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, device_id)},
                name=str(device.get("name") or device["id"]),
                manufacturer=str(device.get("manufacturer") or "Joulina"),
                model=str(device.get("model") or module_id),
                sw_version=str(device.get("version") or spec.get("version") or ""),
                suggested_area=device.get("area"),
            )

    @property
    def state(self) -> Any:
        """Return the module-provided entity state."""
        return self.spec.get("state")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return safe module-provided attributes."""
        attributes = self.spec.get("attributes") or {}
        return dict(attributes) if isinstance(attributes, dict) else {}

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit used by numeric entities."""
        value = self.spec.get("unit_of_measurement")
        return str(value) if value is not None else None

    @property
    def device_class(self) -> str | None:
        """Return the module-selected Home Assistant device class."""
        value = self.spec.get("device_class")
        return str(value) if value is not None else None

    @property
    def state_class(self) -> str | None:
        """Return the module-selected Home Assistant state class."""
        value = self.spec.get("state_class")
        return str(value) if value is not None else None

    async def _send_command(self, operation: str, **payload: Any) -> None:
        await self.hass.services.async_call(
            DOMAIN,
            "call_runtime_module",
            {
                "owner": self.spec["owner"],
                "module": self.spec["module"],
                "operation": operation,
                "payload": {
                    "entity": self.spec["unique_id"],
                    **payload,
                },
            },
            blocking=True,
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Forward a generic turn-on command."""
        await self._send_command("turn_on", **kwargs)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Forward a generic turn-off command."""
        await self._send_command("turn_off", **kwargs)

    async def async_press(self) -> None:
        """Forward a button press."""
        await self._send_command("press")

    async def async_select_option(self, option: str) -> None:
        """Forward a select choice."""
        await self._send_command("select_option", option=option)

    async def async_set_native_value(self, value: float) -> None:
        """Forward a numeric value."""
        await self._send_command("set_value", value=value)

    async def async_set_value(self, value: Any) -> None:
        """Forward a generic text/date/time value."""
        await self._send_command("set_value", value=value)

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Forward a cover-open command."""
        await self._send_command("open_cover", **kwargs)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Forward a cover-close command."""
        await self._send_command("close_cover", **kwargs)

    async def async_lock(self, **kwargs: Any) -> None:
        """Forward a lock command."""
        await self._send_command("lock", **kwargs)

    async def async_unlock(self, **kwargs: Any) -> None:
        """Forward an unlock command."""
        await self._send_command("unlock", **kwargs)

    async def async_activate(self, **kwargs: Any) -> None:
        """Forward a scene-like activation command."""
        await self._send_command("activate", **kwargs)


class RuntimeEntityRegistry:
    """Store dynamic entity instances and platform add callbacks."""

    def __init__(self) -> None:
        self.adders: dict[str, AddEntitiesCallback] = {}
        self.entities: dict[tuple[str, str, str, str], JoulinaRuntimeEntity] = {}

    async def register_platform(
        self,
        platform: Platform,
        add_entities: AddEntitiesCallback,
    ) -> None:
        """Register a loaded HA platform and add all already-known entities."""
        platform_id = platform.value
        self.adders[platform_id] = add_entities
        pending = [
            entity
            for (entity_platform, _owner, _module, _unique_id), entity in self.entities.items()
            if entity_platform == platform_id and entity.hass is not None
        ]
        if pending:
            add_entities(pending, True)

    async def sync(
        self,
        hass: HomeAssistant,
        owner: str,
        module: str,
        entities: list[dict[str, Any]],
    ) -> dict[str, int]:
        """Apply one complete owner/module snapshot without restarting HA."""
        retained: set[tuple[str, str, str, str]] = set()
        created: dict[str, list[JoulinaRuntimeEntity]] = {}
        for raw in entities:
            platform = str(raw.get("platform") or "")
            unique_id = str(raw.get("unique_id") or "")
            if platform not in self.adders:
                raise ValueError(f"Entity platform is not loaded: {platform}")
            if not unique_id:
                raise ValueError("Runtime entity unique_id is required")
            key = (platform, owner, module, unique_id)
            retained.add(key)
            spec = {**raw, "owner": owner, "module": module, "unique_id": unique_id}
            entity = self.entities.get(key)
            if entity is None:
                entity = JoulinaRuntimeEntity(hass, spec)
                self.entities[key] = entity
                created.setdefault(platform, []).append(entity)
            else:
                entity.update_spec(spec)
                entity.async_write_ha_state()

        removed = 0
        for key, entity in list(self.entities.items()):
            if key[1:3] != (owner, module) or key in retained:
                continue
            del self.entities[key]
            removed += 1
            if entity.entity_id is not None:
                await entity.async_remove()

        for platform, pending in created.items():
            if add_entities := self.adders.get(platform):
                add_entities(pending, True)

        return {
            "created": sum(len(items) for items in created.values()),
            "updated": len(retained) - sum(len(items) for items in created.values()),
            "removed": removed,
        }


def install_virtual_platforms(package: str, platforms: tuple[Platform, ...]) -> None:
    """Expose thin platform modules derived from Home Assistant's current enum."""
    for platform in platforms:
        module_name = f"{package}.{platform.value}"
        if module_name in sys.modules or find_spec(module_name) is not None:
            continue
        virtual_module = ModuleType(module_name)
        virtual_module.__package__ = package

        async def async_setup_entry(
            hass: HomeAssistant,
            entry: ConfigEntry,
            async_add_entities: AddEntitiesCallback,
            selected_platform: Platform = platform,
        ) -> None:
            await async_setup_platform_entry(
                hass, entry, async_add_entities, selected_platform
            )

        async def async_unload_entry(
            hass: HomeAssistant,
            entry: ConfigEntry,
            selected_platform: Platform = platform,
        ) -> bool:
            registry(hass).adders.pop(selected_platform.value, None)
            return True

        virtual_module.async_setup_entry = async_setup_entry
        virtual_module.async_unload_entry = async_unload_entry
        sys.modules[module_name] = virtual_module


def registry(hass: HomeAssistant) -> RuntimeEntityRegistry:
    """Return the shared runtime entity registry for this HA instance."""
    return hass.data.setdefault(DATA_RUNTIME_ENTITIES, RuntimeEntityRegistry())


async def async_setup_platform_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    platform: Platform,
) -> None:
    """Register one Home Assistant platform with the shared runtime registry."""
    await registry(hass).register_platform(platform, async_add_entities)
