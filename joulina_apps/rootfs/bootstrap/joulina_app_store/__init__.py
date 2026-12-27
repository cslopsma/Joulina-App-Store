"""Public bootstrap Store for private Joulina products."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from awesomeversion import AwesomeVersion
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.panel_custom import async_register_panel
from homeassistant.core import ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service

from .const import (
    ACCESS_REQUEST_URL,
    CONF_REPOSITORIES,
    CONF_REPOSITORY,
    CONF_TOKEN,
    CONF_TOKEN_EXPIRES_AT,
    DOMAIN,
    OFFICIAL_ADDONS,
    OFFICIAL_APPS,
    TOKEN_CREATE_URL,
    VERSION,
)
from .store import JoulinaAppStore, UpdateError, normalize_version

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

PANEL_PATH = "joulina-app-store"
DATA_RESTART_REQUIRED = f"{DOMAIN}_restart_required"


def _frontend_cache_key(component_dir: Path) -> str:
    """Hash the panel content so Store frontend updates cannot reuse stale JS."""
    digest = hashlib.sha256(VERSION.encode())
    digest.update((component_dir / "www" / "app.js").read_bytes())
    return digest.hexdigest()[:12]


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Register the App Store panel and static frontend."""
    component_dir = Path(__file__).parent
    cache_key = await hass.async_add_executor_job(_frontend_cache_key, component_dir)
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                "/joulina_app_store/app.js",
                str(Path(__file__).parent / "www" / "app.js"),
                False,
            ),
            StaticPathConfig(
                "/joulina_app_store/brand",
                str(Path(__file__).parent / "brand"),
                True,
            ),
        ]
    )
    await async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH,
        webcomponent_name="joulina-app-store",
        sidebar_title="Joulina Apps",
        sidebar_icon="mdi:apps",
        module_url=f"/joulina_app_store/app.js?v={VERSION}-{cache_key}",
        config_panel_domain=DOMAIN,
        require_admin=True,
    )
    _register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the App Store entry; services are registered during component setup."""
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the App Store entry; shared admin services remain registered."""
    return True


def _installed_version_sync(hass: HomeAssistant, domain: str | None) -> str:
    """Read an installed Joulina app version outside the event loop."""
    if not domain:
        return "0.0.0"
    manifest_path = Path(hass.config.path("custom_components", domain, "manifest.json"))
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return "0.0.0"
    return str(manifest.get("version") or "0.0.0")


async def _installed_version(hass: HomeAssistant, domain: str | None) -> str:
    """Read an installed app version in the executor."""
    return await hass.async_add_executor_job(_installed_version_sync, hass, domain)


def _store_entry(hass: HomeAssistant) -> ConfigEntry | None:
    """Return the single Joulina Apps config entry when it exists."""
    entries = hass.config_entries.async_entries(DOMAIN)
    return entries[0] if entries else None


def _custom_repositories(entry: ConfigEntry | None) -> list[dict[str, Any]]:
    """Return safe custom repository records, migrating legacy entry data."""
    if entry is None:
        return []
    records = entry.data.get(CONF_REPOSITORIES, [])
    if isinstance(records, list):
        result = [dict(record) for record in records if isinstance(record, dict)]
        if result:
            return result
    legacy = str(entry.data.get(CONF_REPOSITORY) or "").strip()
    official_repositories = {str(app[CONF_REPOSITORY]) for app in OFFICIAL_APPS}
    if legacy and legacy not in official_repositories:
        return [{CONF_REPOSITORY: legacy}]
    return []


def _token_for(entry: ConfigEntry | None, connection: dict[str, Any]) -> str:
    """Use an active repository token override or global Joulina Apps key."""
    override = str(connection.get(CONF_TOKEN) or "").strip()
    if override:
        return override
    if entry is None:
        return ""
    if _token_days_left(str(entry.data.get(CONF_TOKEN_EXPIRES_AT) or "")) == 0:
        return ""
    return str(entry.data.get(CONF_TOKEN) or "").strip()


def _app_name(repository: str) -> str:
    """Build a readable custom app name from a repository."""
    return repository.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ").title()


def _token_days_left(value: str) -> int | None:
    """Return remaining full days for a configured access-key expiry date."""
    if not value:
        return None
    try:
        expiry = date.fromisoformat(value)
    except ValueError:
        return 0
    return max(0, (expiry - date.today()).days)


def _register_services(hass: HomeAssistant) -> None:
    """Register the safe, admin-only Joulina catalog API."""

    async def _ensure_entry() -> ConfigEntry:
        entry = _store_entry(hass)
        if entry is not None:
            return entry
        await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}, data={}
        )
        entry = _store_entry(hass)
        if entry is None:
            raise HomeAssistantError("Unable to initialize Joulina Apps")
        return entry

    async def _get_store(call: ServiceCall) -> dict[str, Any]:
        entry = _store_entry(hass)
        custom = _custom_repositories(entry)
        global_token_configured = bool(entry and entry.data.get(CONF_TOKEN))
        expires_at = str(entry.data.get(CONF_TOKEN_EXPIRES_AT) or "") if entry else ""
        days_left = _token_days_left(expires_at)
        apps: list[dict[str, Any]] = []

        for official in OFFICIAL_APPS:
            connection = dict(official)
            await _append_app(apps, connection, entry, official=True)
        for connection in custom:
            await _append_app(apps, connection, entry, official=False)

        repositories = [
            {
                "repository": connection[CONF_REPOSITORY],
                "token_configured": bool(connection.get(CONF_TOKEN)),
                "uses_global_token": not bool(connection.get(CONF_TOKEN)),
                "name": connection.get("name") or _app_name(connection[CONF_REPOSITORY]),
            }
            for connection in custom
        ]
        return {
            "auth": {
                "token_configured": global_token_configured,
                "connected": global_token_configured and days_left != 0,
                "expires_at": expires_at or None,
                "days_left": days_left,
                "expired": bool(expires_at) and days_left == 0,
                "create_url": TOKEN_CREATE_URL,
                "request_url": ACCESS_REQUEST_URL,
            },
            "repositories": repositories,
            "addons": [dict(addon) for addon in OFFICIAL_ADDONS],
            "restart_required": bool(hass.data.get(DATA_RESTART_REQUIRED, False)),
            "apps": apps,
        }

    async def _append_app(
        apps: list[dict[str, Any]],
        connection: dict[str, Any],
        config_entry: ConfigEntry | None,
        *,
        official: bool,
    ) -> None:
        repository = str(connection.get(CONF_REPOSITORY) or "")
        token = _token_for(config_entry, connection)
        domain = str(connection.get("domain") or "") or None
        installed = await _installed_version(hass, domain)
        latest = installed
        release_url = None
        error = None
        if token:
            try:
                release = await JoulinaAppStore(hass, repository, token).latest_release()
                latest = release.version
                release_url = release.release_url
            except UpdateError as err:
                error = str(err)
        else:
            error = "Voeg eerst een GitHub-toegangssleutel toe"

        latest_version = AwesomeVersion(normalize_version(latest))
        installed_version = AwesomeVersion(normalize_version(installed))
        apps.append(
            {
                "id": connection.get("id") or repository,
                "name": connection.get("name") or _app_name(repository),
                "description": connection.get(
                    "description",
                    "App uit een private custom Joulina-repository.",
                ),
                "repository": repository,
                "official": official,
                "dependencies": list(connection.get("dependencies", [])),
                "installed": installed != "0.0.0",
                "installed_version": installed,
                "latest_version": latest,
                "update_available": latest_version > installed_version,
                "release_url": release_url,
                "launch_path": connection.get("launch_path"),
                "token_configured": bool(token),
                "connected": bool(token) and error is None,
                "error": error,
            }
        )

    async def _save_token(call: ServiceCall) -> dict[str, Any]:
        entry = _store_entry(hass)
        if call.data.get("clear_token") and entry is None:
            return {"success": True, "token_configured": False, "expires_at": None}
        if entry is None:
            entry = await _ensure_entry()
        data = dict(entry.data)
        if call.data.get("clear_token"):
            data.pop(CONF_TOKEN, None)
            data.pop(CONF_TOKEN_EXPIRES_AT, None)
        else:
            token = call.data.get(CONF_TOKEN, "").strip()
            expires_at = call.data.get(CONF_TOKEN_EXPIRES_AT, "").strip()
            if not token:
                raise HomeAssistantError("Enter a GitHub access key")
            if expires_at:
                try:
                    date.fromisoformat(expires_at)
                except ValueError as err:
                    raise HomeAssistantError("Use YYYY-MM-DD for the expiry date") from err
            data[CONF_TOKEN] = token
            if expires_at:
                data[CONF_TOKEN_EXPIRES_AT] = expires_at
            else:
                data.pop(CONF_TOKEN_EXPIRES_AT, None)
        hass.config_entries.async_update_entry(entry, data=data)
        return {
            "success": True,
            "token_configured": bool(data.get(CONF_TOKEN)),
            "expires_at": data.get(CONF_TOKEN_EXPIRES_AT),
        }

    async def _save_connection(call: ServiceCall) -> dict[str, Any]:
        repository = call.data[CONF_REPOSITORY].strip().strip("/")
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) is None:
            raise HomeAssistantError("Use the owner/repository format")
        entry = await _ensure_entry()
        repositories = _custom_repositories(entry)
        existing = next(
            (item for item in repositories if item.get(CONF_REPOSITORY) == repository),
            None,
        )
        connection = dict(existing or {CONF_REPOSITORY: repository})
        token = call.data.get(CONF_TOKEN, "").strip()
        if call.data.get("clear_token"):
            connection.pop(CONF_TOKEN, None)
        elif token:
            connection[CONF_TOKEN] = token
        if existing:
            repositories = [
                connection if item.get(CONF_REPOSITORY) == repository else item
                for item in repositories
            ]
        else:
            repositories.append(connection)
        data = {**entry.data, CONF_REPOSITORIES: repositories}
        hass.config_entries.async_update_entry(entry, data=data)
        return {"success": True, "repository": repository}

    async def _remove_connection(call: ServiceCall) -> dict[str, Any]:
        repository = call.data[CONF_REPOSITORY].strip().strip("/")
        entry = _store_entry(hass)
        if entry is None:
            return {"success": True, "repository": repository}
        repositories = [
            item
            for item in _custom_repositories(entry)
            if item.get(CONF_REPOSITORY) != repository
        ]
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_REPOSITORIES: repositories}
        )
        return {"success": True, "repository": repository}

    async def _install_app(call: ServiceCall) -> dict[str, Any]:
        repository = call.data[CONF_REPOSITORY].strip().strip("/")
        entry = _store_entry(hass)
        connection = next(
            (
                dict(app)
                for app in OFFICIAL_APPS
                if app[CONF_REPOSITORY] == repository
            ),
            None,
        )
        if connection is None:
            connection = next(
                (
                    item
                    for item in _custom_repositories(entry)
                    if item.get(CONF_REPOSITORY) == repository
                ),
                None,
            )
        if connection is None:
            raise HomeAssistantError("Repository is not in the Joulina catalog")
        token = _token_for(entry, connection)
        if not token:
            raise HomeAssistantError("Add the GitHub access key in Settings first")

        try:
            release = await JoulinaAppStore(hass, repository, token).latest_release()
            result = await JoulinaAppStore(hass, repository, token).install(release)
        except UpdateError as err:
            raise HomeAssistantError(str(err)) from err

        repositories = _custom_repositories(entry)
        for item in repositories:
            if item.get(CONF_REPOSITORY) == repository:
                item.update(
                    {
                        "id": result.domain,
                        "name": result.name,
                        "domain": result.domain,
                        "launch_path": result.launch_path,
                    }
                )
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_REPOSITORIES: repositories}
        )
        hass.data[DATA_RESTART_REQUIRED] = True
        return {
            "success": True,
            "version": result.version,
            "domain": result.domain,
            "backup": str(result.backup_path) if result.backup_path else None,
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
            "save_access_key",
            _save_token,
            schema=vol.Schema(
                {
                    vol.Optional(CONF_TOKEN, default=""): str,
                    vol.Optional(CONF_TOKEN_EXPIRES_AT, default=""): str,
                    vol.Optional("clear_token", default=False): bool,
                }
            ),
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
            "remove_connection",
            _remove_connection,
            schema=vol.Schema({vol.Required(CONF_REPOSITORY): str}),
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "install_app",
            _install_app,
            schema=vol.Schema({vol.Required(CONF_REPOSITORY): str}),
            supports_response=SupportsResponse.ONLY,
        )
