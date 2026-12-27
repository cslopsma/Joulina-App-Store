"""Public HACS App Store for private Joulina products."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from awesomeversion import AwesomeVersion
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.panel_custom import async_register_panel
from homeassistant.const import CONF_TOKEN
from homeassistant.core import ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service

from .const import CONF_REPOSITORY, DEFAULT_REPOSITORY, DOMAIN, TARGET_DOMAIN, VERSION
from .store import JoulinaAppStore, UpdateError, normalize_version

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

PANEL_PATH = "joulina-app-store"
APP_ID = TARGET_DOMAIN
DATA_RESTART_REQUIRED = f"{DOMAIN}_restart_required"


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Register the App Store panel and static frontend."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                "/joulina_app_store/app.js",
                str(Path(__file__).parent / "www" / "app.js"),
                False,
            )
        ]
    )
    await async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH,
        webcomponent_name="joulina-app-store",
        sidebar_title="Joulina Apps",
        sidebar_icon="mdi:apps",
        module_url=f"/joulina_app_store/app.js?v={VERSION}",
        config_panel_domain=DOMAIN,
        require_admin=True,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up services for the App Store."""
    _register_services(hass, entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the App Store entry; shared admin services remain registered."""
    return True


def _installed_version_sync(hass: HomeAssistant) -> str:
    """Read the installed Joulina version outside the event loop."""
    manifest_path = Path(
        hass.config.path("custom_components", TARGET_DOMAIN, "manifest.json")
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return "0.0.0"
    return str(manifest.get("version") or "0.0.0")


async def _installed_version(hass: HomeAssistant) -> str:
    """Read the installed Joulina version in the executor."""
    return await hass.async_add_executor_job(_installed_version_sync, hass)


def _store(hass: HomeAssistant, entry: ConfigEntry) -> JoulinaAppStore:
    """Build a store client from the private config entry."""
    return JoulinaAppStore(
        hass,
        entry.data.get(CONF_REPOSITORY, DEFAULT_REPOSITORY),
        entry.data.get(CONF_TOKEN, ""),
    )


def _register_services(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Register one safe, admin-only App Store API."""

    async def _get_store(call: ServiceCall) -> dict[str, Any]:
        installed = await _installed_version(hass)
        repository = entry.data.get(CONF_REPOSITORY, DEFAULT_REPOSITORY)
        token_configured = bool(entry.data.get(CONF_TOKEN))
        latest = installed
        release_url = None
        error = None
        if token_configured:
            try:
                release = await _store(hass, entry).latest_release()
                latest = release.version
                release_url = release.release_url
            except UpdateError as err:
                error = str(err)

        installed_version = AwesomeVersion(normalize_version(installed))
        latest_version = AwesomeVersion(normalize_version(latest))
        update_available = latest_version > installed_version
        return {
            "connection": {
                "repository": repository,
                "token_configured": token_configured,
                "connected": token_configured and error is None,
                "error": error,
            },
            "restart_required": bool(hass.data.get(DATA_RESTART_REQUIRED, False)),
            "apps": [
                {
                    "id": APP_ID,
                    "name": "Joulina-Tracking",
                    "description": (
                        "Private indoor tracking, BLE proxy management, Google Find My "
                        "and floorplan calibration."
                    ),
                    "installed": installed != "0.0.0",
                    "installed_version": installed,
                    "latest_version": latest,
                    "update_available": update_available,
                    "release_url": release_url,
                    "launch_path": "/joulina",
                }
            ],
        }

    async def _save_connection(call: ServiceCall) -> dict[str, Any]:
        repository = call.data[CONF_REPOSITORY].strip().strip("/")
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) is None:
            raise HomeAssistantError("Use the owner/repository format")
        token = call.data.get(CONF_TOKEN, "").strip()
        data = {**entry.data, CONF_REPOSITORY: repository}
        if call.data.get("clear_token"):
            data.pop(CONF_TOKEN, None)
        elif token:
            data[CONF_TOKEN] = token
        elif not data.get(CONF_TOKEN):
            raise HomeAssistantError("Enter a GitHub token")
        hass.config_entries.async_update_entry(entry, title=repository, data=data)
        return {"success": True, "token_configured": bool(data.get(CONF_TOKEN))}

    async def _install_app(call: ServiceCall) -> dict[str, Any]:
        if not entry.data.get(CONF_TOKEN):
            raise HomeAssistantError("Connect a private repository first")
        try:
            client = _store(hass, entry)
            release = await client.latest_release()
            backup_path = await client.install(release)
        except UpdateError as err:
            raise HomeAssistantError(str(err)) from err

        hass.data[DATA_RESTART_REQUIRED] = True
        return {
            "success": True,
            "version": release.version,
            "backup": str(backup_path) if backup_path else None,
            "restart_required": True,
        }

    if not hass.services.has_service(DOMAIN, "get_store"):
        async_register_admin_service(
            hass,
            DOMAIN,
            "get_store",
            _get_store,
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "save_connection",
            _save_connection,
            schema=vol.Schema(
                {
                    vol.Required(CONF_REPOSITORY): str,
                    vol.Optional(CONF_TOKEN, default=""): str,
                    vol.Optional("clear_token", default=False): bool,
                }
            ),
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "install_app",
            _install_app,
            supports_response=SupportsResponse.ONLY,
        )
