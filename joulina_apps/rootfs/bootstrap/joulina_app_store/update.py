"""Update entity for private Joulina-Tracking releases."""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from awesomeversion import AwesomeVersion
from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.const import CONF_TOKEN, EntityCategory, Platform

from .const import CONF_REPOSITORY, DEFAULT_REPOSITORY, TARGET_DOMAIN
from .runtime_entities import async_setup_platform_entry
from .store import JoulinaAppStore, ReleaseInfo, UpdateError, normalize_version

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
SCAN_INTERVAL = timedelta(hours=6)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities) -> None:
    """Set up release and runtime module update entities."""
    async_add_entities([JoulinaAppStoreEntity(hass, entry)], True)
    await async_setup_platform_entry(hass, entry, async_add_entities, Platform.UPDATE)


class JoulinaAppStoreEntity(UpdateEntity):
    """Expose private Joulina apps independently of the installed app."""

    _attr_has_entity_name = True
    _attr_name = "Joulina-Tracking"
    _attr_unique_id = "joulina_app_store_joulina_tracking"
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_supported_features = UpdateEntityFeature.INSTALL

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize release state."""
        self.hass = hass
        self.entry = entry
        self._release: ReleaseInfo | None = None
        self._attr_installed_version = "0.0.0"
        self._attr_latest_version = "0.0.0"
        self._attr_available = True
        self._attr_in_progress = False
        self._attr_release_url = None
        self._attr_release_summary = None
        self._attr_restart_required = False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose safe App Store state without the token."""
        return {
            "private_repository": self.entry.data.get(CONF_REPOSITORY, DEFAULT_REPOSITORY),
            "token_configured": bool(self.entry.data.get(CONF_TOKEN)),
            "restart_required": self._attr_restart_required,
        }

    def _installed_version_sync(self) -> str:
        """Read the target version outside Home Assistant's event loop."""
        manifest_path = Path(
            self.hass.config.path("custom_components", TARGET_DOMAIN, "manifest.json")
        )
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            return str(manifest.get("version") or "0.0.0")
        except (OSError, ValueError):
            return "0.0.0"

    async def _installed_version(self) -> str:
        """Read the target version in the executor."""
        return await self.hass.async_add_executor_job(self._installed_version_sync)

    def _store(self) -> JoulinaAppStore:
        """Build the App Store connection from private config-entry credentials."""
        return JoulinaAppStore(
            self.hass,
            self.entry.data.get(CONF_REPOSITORY, DEFAULT_REPOSITORY),
            self.entry.data.get(CONF_TOKEN, ""),
        )

    async def async_update(self) -> None:
        """Check the configured private repository for its latest release."""
        self._attr_installed_version = await self._installed_version()
        try:
            self._release = await self._store().latest_release()
        except UpdateError as err:
            self._release = None
            self._attr_latest_version = self._attr_installed_version
            self._attr_release_url = None
            self._attr_release_summary = None
            self._attr_available = False
            _LOGGER.warning("Joulina private release check failed: %s", err)
            return

        self._attr_latest_version = self._release.version
        self._attr_release_url = self._release.release_url or None
        self._attr_release_summary = self._release.release_summary or (
            f"Wijzigingen voor versie {self._release.version} staan op de releasepagina."
        )
        self._attr_available = True

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """Install the latest matching private release and request a restart."""
        if not self._release:
            await self.async_update()
        if not self._release:
            raise UpdateError("No update release is available")
        if version not in (None, self._release.version):
            raise UpdateError("The requested version is not available")

        installed = AwesomeVersion(normalize_version(await self._installed_version()))
        available = AwesomeVersion(normalize_version(self._release.version))
        if available <= installed:
            return

        self._attr_in_progress = True
        self.async_write_ha_state()
        try:
            backup_path = await self._store().install(self._release)
        finally:
            self._attr_in_progress = False

        self._attr_installed_version = self._release.version
        self._attr_latest_version = self._release.version
        summary = self._release.release_summary
        self._attr_release_summary = (
            f"{summary}\n\nRestart Home Assistant to load this version."
            if summary
            else "Restart Home Assistant to load this version."
        )
        self._attr_restart_required = True
        backup_text = f" Backup: {backup_path}." if backup_path else ""
        await self.hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": "Joulina-Tracking update installed",
                "message": (
                    f"Version {self._release.version} is installed."
                    f"{backup_text} Restart Home Assistant to load it."
                ),
                "notification_id": "joulina_app_store_release",
            },
            blocking=True,
        )
        self.async_write_ha_state()
