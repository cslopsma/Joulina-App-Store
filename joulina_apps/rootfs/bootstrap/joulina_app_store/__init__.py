"""Public bootstrap Store for private Joulina products."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import shutil
import time
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from aiohttp import WSMsgType, web
from awesomeversion import AwesomeVersion
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.components.panel_custom import async_register_panel
from homeassistant.core import ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service import async_register_admin_service

from .const import (
    ACCESS_REQUEST_URL,
    CONF_CAPABILITY_GRANTS,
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
from .contracts import (
    ContractError,
    Resolution,
    contract_as_dict,
    contracts_from_catalog,
    resolve_dependencies,
)
from .store import JoulinaAppStore, UpdateError, clear_install_progress, normalize_version

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

PANEL_PATH = "joulina-app-store"
DATA_RESTART_REQUIRED = f"{DOMAIN}_restart_required"
DATA_BROWSER_SESSIONS = f"{DOMAIN}_browser_sessions"
BROWSER_RUNTIME_BASE = "http://78524d8a-joulina-apps.local.hass.io:8099"
BROWSER_SESSION_TTL = 60 * 60


class JoulinaBrowserProxy(HomeAssistantView):
    """Bridge an app-owned browser module behind a short-lived admin session."""

    url = "/joulina_app_store/browser/{path:.*}"
    name = "joulina_app_store:browser"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        """Keep the Home Assistant owner for session validation."""
        self.hass = hass

    def _touch_session(self, token: str) -> dict[str, str] | None:
        sessions = self.hass.data.setdefault(DATA_BROWSER_SESSIONS, {})
        now = time.time()
        expired = [
            key
            for key, data in sessions.items()
            if data.get("expires_at", 0) < now
        ]
        for key in expired:
            sessions.pop(key, None)
        browser_session = sessions.get(token)
        if not isinstance(browser_session, dict):
            return None
        browser_session["expires_at"] = now + BROWSER_SESSION_TTL
        return browser_session

    async def get(self, request: web.Request, path: str) -> web.StreamResponse:
        """Start a cookie session once, then proxy noVNC assets and WebSocket."""
        if path == "start":
            token = str(request.query.get("token") or "")
            if self._touch_session(token) is None:
                raise web.HTTPForbidden()
            response = web.HTTPFound("/joulina_app_store/browser/")
            response.set_cookie(
                "joulina_browser_session",
                token,
                max_age=BROWSER_SESSION_TTL,
                httponly=True,
                secure=request.scheme == "https",
                samesite="Strict",
                path="/joulina_app_store/browser/",
            )
            return response
        token = str(request.cookies.get("joulina_browser_session") or "")
        browser_session = self._touch_session(token)
        if browser_session is None:
            raise web.HTTPUnauthorized()
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return await self._websocket(request, path, browser_session)
        query = dict(request.query)
        query.setdefault("owner", browser_session["owner"])
        query.setdefault("module", browser_session["module"])
        session = async_get_clientsession(self.hass)
        target = f"{BROWSER_RUNTIME_BASE}/{path}"
        async with session.get(target, params=query) as response:
            headers = {}
            for header in ("Content-Type", "Cache-Control", "Content-Disposition"):
                if value := response.headers.get(header):
                    headers[header] = value
            return web.Response(
                body=await response.read(),
                status=response.status,
                headers=headers,
            )

    async def _websocket(
        self,
        request: web.Request,
        path: str,
        browser_session: dict[str, str],
    ) -> web.StreamResponse:
        """Relay one authenticated browser-to-noVNC WebSocket."""
        client = web.WebSocketResponse()
        await client.prepare(request)
        session = async_get_clientsession(self.hass)
        protocols = request.headers.getall("Sec-WebSocket-Protocol", [])
        target = BROWSER_RUNTIME_BASE.replace("http://", "ws://", 1)
        query = dict(request.query)
        query.setdefault("owner", browser_session["owner"])
        query.setdefault("module", browser_session["module"])
        async with session.ws_connect(
            f"{target}/{path}", params=query, protocols=protocols
        ) as upstream:
            async def to_upstream() -> None:
                async for message in client:
                    if message.type == WSMsgType.BINARY:
                        await upstream.send_bytes(message.data)
                    elif message.type == WSMsgType.TEXT:
                        await upstream.send_str(message.data)
                    elif message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                        break

            async def from_upstream() -> None:
                async for message in upstream:
                    if message.type == WSMsgType.BINARY:
                        await client.send_bytes(message.data)
                    elif message.type == WSMsgType.TEXT:
                        await client.send_str(message.data)
                    elif message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                        break

            tasks = [asyncio.create_task(to_upstream()), asyncio.create_task(from_upstream())]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        await client.close()
        return client


def _frontend_cache_key(component_dir: Path) -> str:
    """Hash the panel content so Store frontend updates cannot reuse stale JS."""
    digest = hashlib.sha256(VERSION.encode())
    digest.update((component_dir / "www" / "app.js").read_bytes())
    return digest.hexdigest()[:12]


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Register the App Store panel and static frontend."""
    component_dir = Path(__file__).parent
    cache_key = await hass.async_add_executor_job(_frontend_cache_key, component_dir)
    hass.http.register_view(JoulinaBrowserProxy(hass))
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
    await _auto_configure_installed_apps(hass)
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


def _auto_configurable_domains_sync(hass: HomeAssistant) -> list[str]:
    """Find installed Joulina apps that explicitly allow zero-input activation."""
    root = Path(hass.config.path("custom_components"))
    domains = []
    if not root.is_dir():
        return domains
    for manifest_path in root.glob("joulina_*/manifest.json"):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        contract = manifest.get("joulina")
        if (
            manifest.get("config_flow") is True
            and isinstance(contract, dict)
            and contract.get("auto_config") is True
            and manifest_path.parent.name == manifest.get("domain")
        ):
            domains.append(str(manifest["domain"]))
    return sorted(domains)


async def _auto_configure_domain(hass: HomeAssistant, domain: str) -> bool:
    """Create one zero-input config entry and report whether activation completed."""
    if hass.config_entries.async_entries(domain):
        return True
    flow = await hass.config_entries.flow.async_init(
        domain, context={"source": "user"}
    )
    if flow.get("type") == "create_entry":
        return True
    if flow.get("type") == "form" and flow.get("flow_id"):
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {}
        )
        return result.get("type") == "create_entry"
    return False


async def _auto_configure_installed_apps(hass: HomeAssistant) -> None:
    """Create config entries for safe installed apps that require no user input."""
    domains = await hass.async_add_executor_job(
        _auto_configurable_domains_sync, hass
    )
    for domain in domains:
        try:
            await _auto_configure_domain(hass, domain)
        except Exception:  # noqa: BLE001 - one optional app must not block the Store
            continue


def _installed_contract_sync(
    hass: HomeAssistant, domain: str | None
) -> dict[str, Any] | None:
    """Read the installed app's optional Joulina communication contract."""
    if not domain:
        return None
    manifest_path = Path(hass.config.path("custom_components", domain, "manifest.json"))
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    contract = manifest.get("joulina")
    return dict(contract) if isinstance(contract, dict) and contract else None


def _normalize_contract(contract: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize optional empty fields before comparing app and catalog contracts."""
    normalized = json.loads(json.dumps(contract or {}))
    for key in ("provides", "requires", "modules"):
        if normalized.get(key) == []:
            normalized.pop(key)
    for key in ("provides", "modules"):
        for item in normalized.get(key, []):
            if isinstance(item, dict):
                for optional in ("permissions", "services", "events"):
                    if item.get(optional) == []:
                        item.pop(optional)
    return normalized


def _contracts_match(installed: dict[str, Any] | None, expected: dict[str, Any]) -> bool:
    """Compare contracts by JSON semantics, ignoring tuple/list container differences."""
    try:
        return _normalize_contract(installed) == _normalize_contract(expected)
    except (TypeError, ValueError):
        return False


def _uninstall_component_sync(hass: HomeAssistant, domain: str) -> str | None:
    """Back up and remove one installed Joulina component for later restoration."""
    if re.fullmatch(r"joulina_[a-z0-9_]+", domain) is None or domain == DOMAIN:
        raise HomeAssistantError("Invalid Joulina app domain")
    component = Path(hass.config.path("custom_components", domain))
    if not component.is_dir():
        raise HomeAssistantError(f"Joulina app {domain} is not installed")
    manifest_path = component / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as err:
        raise HomeAssistantError("Installed app manifest is invalid") from err
    if manifest.get("domain") != domain:
        raise HomeAssistantError("Installed app manifest does not match its domain")

    from homeassistant.util.dt import utcnow

    backups_dir = Path(hass.config.path("backups", domain))
    backups_dir.mkdir(parents=True, exist_ok=True)
    version = str(manifest.get("version") or "unknown")
    backup_dir = backups_dir / f"uninstalled-{version}-{utcnow().strftime('%Y%m%d-%H%M%S-%f')}"
    shutil.copytree(component, backup_dir)
    try:
        shutil.rmtree(component)
    except Exception as err:
        shutil.rmtree(component, ignore_errors=True)
        shutil.copytree(backup_dir, component)
        raise HomeAssistantError("Uninstall failed; the app was restored") from err
    return str(backup_dir)


def _core_modules_sync(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Read the latest Core module supervisor status without blocking the event loop."""
    status_path = Path(hass.config.path(".joulina_core", "modules.json"))
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    modules = status.get("modules")
    if not isinstance(modules, list):
        return []
    return [dict(module) for module in modules if isinstance(module, dict)]


def _available_backups_sync(hass: HomeAssistant, domain: str | None) -> list[str]:
    """List validated backup versions for one installed Joulina app."""
    if not domain or re.fullmatch(r"joulina_[a-z0-9_]+", domain) is None:
        return []
    root = Path(hass.config.path("backups", domain))
    if not root.is_dir():
        return []
    return sorted(
        path.name
        for path in root.iterdir()
        if path.is_dir()
        and not path.name.startswith("rollback-")
        and (path / "manifest.json").is_file()
    )


def _rollback_sync(hass: HomeAssistant, domain: str) -> str:
    """Restore the newest compatible backup and retain the current app as safety backup."""
    if re.fullmatch(r"joulina_[a-z0-9_]+", domain) is None:
        raise HomeAssistantError("Invalid Joulina app domain")
    backups = _available_backups_sync(hass, domain)
    if not backups:
        raise HomeAssistantError(f"No rollback backup exists for {domain}")
    backup = Path(hass.config.path("backups", domain, backups[-1]))
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8-sig"))
    if manifest.get("domain") != domain:
        raise HomeAssistantError("Rollback manifest does not match the app")

    component = Path(hass.config.path("custom_components", domain))
    safety = Path(hass.config.path("backups", domain, f"rollback-{backups[-1]}"))
    shutil.rmtree(safety, ignore_errors=True)
    if component.exists():
        shutil.copytree(component, safety)
    try:
        shutil.rmtree(component, ignore_errors=True)
        shutil.copytree(backup, component)
    except Exception as err:
        shutil.rmtree(component, ignore_errors=True)
        if safety.exists():
            shutil.copytree(safety, component)
        raise HomeAssistantError("Rollback failed; current component restored") from err
    return str(manifest.get("version") or backups[-1])


def _catalog_connections(entry: ConfigEntry | None) -> list[dict[str, Any]]:
    """Return official and custom Joulina app definitions."""
    return [*(dict(app) for app in OFFICIAL_APPS), *_custom_repositories(entry)]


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

    async def _get_install_progress(call: ServiceCall) -> dict[str, Any]:
        repository = str(call.data[CONF_REPOSITORY] or "").strip()
        progress = hass.data.get("joulina_app_store_install_progress", {})
        result = dict(progress.get(repository) or {})
        if result.get("phase") in ("complete", "error") and not result.get("running"):
            clear_install_progress(hass, repository)
        return {"progress": result}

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

        configured_grants = (
            entry.data.get(CONF_CAPABILITY_GRANTS, []) if entry else []
        )
        grants = {str(item) for item in configured_grants}
        core_modules = await hass.async_add_executor_job(_core_modules_sync, hass)
        for app in apps:
            runtime_modules = {
                module.get("key"): module
                for module in core_modules
                if module.get("owner") == app.get("id")
            }
            declared_modules = list((app.get("joulina") or {}).get("modules", []))
            app["modules"] = [
                runtime_modules.get(
                    f"{app.get('id')}.{declared.get('id')}",
                    {
                        "key": f"{app.get('id')}.{declared.get('id')}",
                        "owner": app.get("id"),
                        "id": declared.get("id"),
                        "version": declared.get("version"),
                        "state": "pending" if app.get("runtime_loaded") else "restart_required",
                        "pid": None,
                        "error": None,
                    },
                )
                for declared in declared_modules
                if isinstance(declared, dict) and declared.get("id")
            ]
        installed = {
            str(app["id"])
            for app in apps
            if app["installed"]
            and (not app["joulina"] or app["installed_contract_compatible"])
        }
        contracts = contracts_from_catalog(apps)
        capability_registry: dict[str, dict[str, Any]] = {}
        for app_id, contract in contracts.items():
            for provider in contract.provides:
                registry_entry = capability_registry.setdefault(
                    provider.capability,
                    {
                        "capability": provider.capability,
                        "providers": [],
                        "provider": None,
                        "app_id": None,
                        "name": None,
                        "available": False,
                        "conflict": False,
                    },
                )
                app_name = next(
                    (str(app.get("name")) for app in apps if app.get("id") == app_id),
                    app_id,
                )
                provider_entry = {
                    **contract_as_dict(contract),
                    "app_id": app_id,
                    "name": app_name,
                    "available": app_id in installed,
                    "provider": {
                        "capability": provider.capability,
                        "version": provider.version,
                        "permissions": list(provider.permissions),
                        "services": list(provider.services),
                        "events": list(provider.events),
                    },
                }
                registry_entry["providers"].append(provider_entry)
                if registry_entry["provider"] is None:
                    registry_entry["provider"] = provider_entry["provider"]
                    registry_entry["app_id"] = app_id
                    registry_entry["name"] = app_name
                registry_entry["available"] = (
                    registry_entry["available"] or provider_entry["available"]
                )
                registry_entry["conflict"] = len(registry_entry["providers"]) > 1
        for app in apps:
            if app["id"] not in contracts:
                continue
            try:
                resolution = resolve_dependencies(
                    str(app["id"]), contracts, installed=installed, grants=grants
                )
                app["dependency_order"] = resolution.order
                app["dependency_providers"] = {
                    capability: provider.app_id
                    for capability, provider in resolution.providers.items()
                }
                app["blocked_permissions"] = resolution.blocked_permissions
                app["optional_capabilities"] = [
                    item.capability for item in resolution.missing_optional
                ]
                app["dependency_error"] = None
            except ContractError as err:
                app["dependency_order"] = []
                app["dependency_providers"] = {}
                app["blocked_permissions"] = []
                app["optional_capabilities"] = []
                app["dependency_error"] = str(err)

        repositories = [
            {
                "repository": connection[CONF_REPOSITORY],
                "token_configured": bool(connection.get(CONF_TOKEN)),
                "uses_global_token": not bool(connection.get(CONF_TOKEN)),
                "name": connection.get("name") or _app_name(connection[CONF_REPOSITORY]),
            }
            for connection in custom
        ]
        runtime_restart_required = any(
            app["installed"] and not app["runtime_loaded"] for app in apps
        )
        return {
            "store_version": VERSION,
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
            "capabilities": capability_registry,
            "capability_grants": sorted(grants),
            "core_modules": core_modules,
            "install_progress": dict(
                hass.data.get("joulina_app_store_install_progress", {})
            ),
            "restart_required": bool(
                runtime_restart_required or hass.data.get(DATA_RESTART_REQUIRED, False)
            ),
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
        installed_contract = await hass.async_add_executor_job(
            _installed_contract_sync, hass, domain
        )
        expected_contract = connection.get("joulina") or {}
        installed_contract_compatible = _contracts_match(
            installed_contract, expected_contract
        )
        declared_services = [
            str(service)
            for provider in (installed_contract or {}).get("provides", [])
            if isinstance(provider, dict)
            for service in provider.get("services", [])
            if isinstance(service, str) and "." in service
        ]
        missing_services = [
            service
            for service in declared_services
            if not hass.services.has_service(*service.split(".", 1))
        ]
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
                "joulina": connection.get("joulina") or {},
                "contract": connection.get("joulina") or {},
                "installed": installed != "0.0.0",
                "installed_version": installed,
                "installed_contract": installed_contract,
                "installed_contract_compatible": installed_contract_compatible,
                "runtime_loaded": bool(domain and domain in hass.config.components),
                "contract_health": {
                    "healthy": not missing_services,
                    "missing_services": missing_services,
                },
                "backups": await hass.async_add_executor_job(
                    _available_backups_sync, hass, domain
                ),
                "latest_version": latest,
                "update_available": latest_version > installed_version,
                "release_url": release_url,
                "launch_path": connection.get("launch_path"),
                "token_configured": bool(token),
                "connected": bool(token) and error is None,
                "error": error,
            }
        )

    async def _create_browser_session(call: ServiceCall) -> dict[str, Any]:
        """Create one short-lived URL for an app-owned browser module."""
        owner = str(call.data["owner"])
        module_id = str(call.data["module"])
        if (
            re.fullmatch(r"joulina_[a-z0-9_]+", owner) is None
            or re.fullmatch(r"[a-z0-9_]+", module_id) is None
        ):
            raise HomeAssistantError("Invalid browser module identity")
        manifest_path = Path(
            hass.config.path("custom_components", owner, "manifest.json")
        )
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as err:
            raise HomeAssistantError("Browser module owner is not installed") from err
        modules = (manifest.get("joulina") or {}).get("modules") or []
        module = next(
            (item for item in modules if item.get("id") == module_id), None
        )
        if not isinstance(module, dict) or module.get("autostart", True) is not False:
            raise HomeAssistantError("Browser module is not declared as on-demand")
        token = secrets.token_urlsafe(32)
        sessions = hass.data.setdefault(DATA_BROWSER_SESSIONS, {})
        sessions[token] = {
            "owner": owner,
            "module": module_id,
            "expires_at": time.time() + 120,
        }
        return {
            "success": True,
            "url": f"/joulina_app_store/browser/start?token={token}",
        }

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

    async def _rollback_app(call: ServiceCall) -> dict[str, Any]:
        domain = str(call.data["domain"]).strip()
        version = await hass.async_add_executor_job(_rollback_sync, hass, domain)
        hass.data[DATA_RESTART_REQUIRED] = True
        return {
            "success": True,
            "domain": domain,
            "version": version,
            "restart_required": True,
        }
    async def _uninstall_app(call: ServiceCall) -> dict[str, Any]:
        """Remove one app while blocking installed consumers of its capabilities."""
        domain = str(call.data["domain"]).strip()
        entry = _store_entry(hass)
        connections = _catalog_connections(entry)
        target = next(
            (
                connection
                for connection in connections
                if str(connection.get("domain") or connection.get("id") or "") == domain
            ),
            None,
        )
        if target is None:
            raise HomeAssistantError("App is not in the Joulina catalog")
        if await _installed_version(hass, domain) == "0.0.0":
            raise HomeAssistantError(f"Joulina app {domain} is not installed")

        contracts = contracts_from_catalog(connections)
        target_contract = contracts.get(domain)
        provided = (
            {provider.capability for provider in target_contract.provides}
            if target_contract
            else set()
        )
        blockers = []
        for consumer in contracts.values():
            if consumer.app_id == domain:
                continue
            consumer_domain = str(consumer.domain or consumer.app_id)
            if await _installed_version(hass, consumer_domain) == "0.0.0":
                continue
            for requirement in consumer.requires:
                if requirement.optional or requirement.capability not in provided:
                    continue
                blockers.append(
                    f"{consumer_domain} vereist {requirement.capability}"
                )
        if blockers:
            raise HomeAssistantError(
                "De app wordt nog gebruikt: " + ", ".join(sorted(blockers))
            )

        for config_entry in hass.config_entries.async_entries(domain):
            await hass.config_entries.async_remove(config_entry.entry_id)
        backup = await hass.async_add_executor_job(
            _uninstall_component_sync, hass, domain
        )
        hass.data[DATA_RESTART_REQUIRED] = True
        return {
            "success": True,
            "domain": domain,
            "backup": backup,
            "restart_required": True,
        }
    async def _call_capability(call: ServiceCall) -> dict[str, Any]:
        """Route one approved consumer request to a versioned capability endpoint."""
        entry = _store_entry(hass)
        if entry is None:
            raise HomeAssistantError("Joulina capability access is not configured")
        consumer_id = str(call.data["consumer"])
        capability = str(call.data["capability"])
        endpoint = str(call.data["service"])
        contracts = contracts_from_catalog(_catalog_connections(entry))
        try:
            resolution = resolve_dependencies(
                consumer_id,
                contracts,
                grants=set(entry.data.get(CONF_CAPABILITY_GRANTS, [])),
            )
        except ContractError as err:
            raise HomeAssistantError(f"Capability request is not compatible: {err}") from err
        provider = resolution.providers.get(capability)
        if provider is None:
            raise HomeAssistantError(f"Consumer {consumer_id} does not require {capability}")
        if resolution.blocked_permissions:
            raise HomeAssistantError("Capability permission has not been granted")
        if endpoint not in provider.services:
            raise HomeAssistantError("Requested service is not declared by the provider")
        domain, service = endpoint.split(".", 1)
        if not hass.services.has_service(domain, service):
            raise HomeAssistantError("Capability provider service is not currently available")
        response = await hass.services.async_call(
            domain,
            service,
            dict(call.data.get("service_data") or {}),
            blocking=True,
            return_response=True,
        )
        return {
            "capability": capability,
            "api_version": provider.version,
            "provider": provider.app_id,
            "response": response,
        }

    async def _save_capability_grants(call: ServiceCall) -> dict[str, Any]:
        """Persist scoped user approval for app-to-app data access."""
        entry = await _ensure_entry()
        grants = sorted(
            {
                str(grant).strip()
                for grant in call.data.get("grants", [])
                if str(grant).strip()
            }
        )
        for grant in grants:
            if len(grant.split(":")) != 4:
                raise HomeAssistantError("Invalid scoped capability grant")
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_CAPABILITY_GRANTS: grants}
        )
        return {"success": True, "grants": grants}

    async def _install_connection(
        entry: ConfigEntry, connection: dict[str, Any]
    ) -> dict[str, Any]:
        """Install one validated connection and retain discovered contract metadata."""
        repository = str(connection.get(CONF_REPOSITORY) or "").strip().strip("/")
        token = _token_for(entry, connection)
        if not token:
            raise HomeAssistantError(
                f"Add the GitHub access key for {repository} in Joulina Apps first"
            )
        clear_install_progress(hass, repository)
        try:
            store = JoulinaAppStore(hass, repository, token)
            release = await store.latest_release()
            result = await store.install(release)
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
                        "joulina": result.contract,
                    }
                )
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_REPOSITORIES: repositories}
        )
        auto_configured = False
        if result.contract and result.contract.get("auto_config") is True:
            try:
                auto_configured = await _auto_configure_domain(hass, result.domain)
            except Exception as err:  # noqa: BLE001 - report activation without hiding install
                auto_configured = False
                if not hass.config_entries.async_entries(result.domain):
                    raise HomeAssistantError(
                        f"{result.name} was installed but could not be activated: {err}"
                    ) from err
        if (
            result.contract
            and result.contract.get("auto_config") is True
            and not auto_configured
            and not hass.config_entries.async_entries(result.domain)
        ):
            raise HomeAssistantError(
                f"{result.name} was installed but its automatic activation did not complete"
            )
        return {
            "success": True,
            "version": result.version,
            "domain": result.domain,
            "auto_configured": auto_configured,
            "backup": str(result.backup_path) if result.backup_path else None,
            "restart_required": True,
        }

    async def _install_app(call: ServiceCall) -> dict[str, Any]:
        """Resolve, authorize, and install an app with its capability providers."""
        repository = call.data[CONF_REPOSITORY].strip().strip("/")
        entry = _store_entry(hass)
        if entry is None:
            raise HomeAssistantError("Open Toegang in Joulina Apps before installing")
        connections = _catalog_connections(entry)
        connection = next(
            (
                item
                for item in connections
                if str(item.get(CONF_REPOSITORY) or "").strip().strip("/")
                == repository
            ),
            None,
        )
        if connection is None:
            raise HomeAssistantError("Repository is not in the Joulina catalog")

        root_id = str(connection.get("id") or connection.get("domain") or repository)
        contracts = contracts_from_catalog(connections)
        installed: set[str] = set()
        for candidate in connections:
            candidate_id = str(
                candidate.get("id")
                or candidate.get("domain")
                or candidate.get(CONF_REPOSITORY)
            )
            domain = str(candidate.get("domain") or "") or None
            is_installed = await _installed_version(hass, domain) != "0.0.0"
            installed_contract = await hass.async_add_executor_job(
                _installed_contract_sync, hass, domain
            )
            contract_matches = _contracts_match(
                installed_contract, candidate.get("joulina") or {}
            )
            if is_installed and (not candidate.get("joulina") or contract_matches):
                installed.add(candidate_id)

        try:
            resolution = (
                resolve_dependencies(
                    root_id,
                    contracts,
                    installed=installed,
                    grants=set(entry.data.get(CONF_CAPABILITY_GRANTS, [])),
                )
                if root_id in contracts
                else Resolution(order=[root_id])
            )
        except ContractError as err:
            raise HomeAssistantError(f"Joulina dependency check failed: {err}") from err
        if resolution.blocked_permissions:
            needed = sorted(
                {
                    grant
                    for block in resolution.blocked_permissions
                    for grant in block["grants"]
                }
            )
            raise HomeAssistantError(
                "Approve capability access in Joulina Apps -> Toegang: "
                + ", ".join(needed)
            )

        by_id = {
            str(
                item.get("id") or item.get("domain") or item.get(CONF_REPOSITORY)
            ): item
            for item in connections
        }
        results: list[dict[str, Any]] = []
        for app_id in resolution.order:
            dependency = by_id.get(app_id)
            if dependency is None:
                raise HomeAssistantError(f"No install source for dependency {app_id}")
            results.append(await _install_connection(entry, dependency))

        if root_id not in resolution.order:
            results.append(await _install_connection(entry, connection))
        hass.data[DATA_RESTART_REQUIRED] = True
        primary = results[-1]
        return {
            **primary,
            "installed_apps": [result["domain"] for result in results],
            "dependency_order": resolution.order,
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
            "create_browser_session",
            _create_browser_session,
            schema=vol.Schema(
                {
                    vol.Required("owner"): str,
                    vol.Required("module"): str,
                }
            ),
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "get_install_progress",
            _get_install_progress,
            schema=vol.Schema({vol.Required(CONF_REPOSITORY): str}),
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
        hass.services.async_register(
            DOMAIN,
            "call_capability",
            _call_capability,
            vol.Schema(
                {
                    vol.Required("consumer"): str,
                    vol.Required("capability"): str,
                    vol.Required("service"): str,
                    vol.Optional("service_data", default={}): dict,
                }
            ),
            SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "save_capability_grants",
            _save_capability_grants,
            schema=vol.Schema({vol.Required("grants"): [str]}),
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
            "uninstall_app",
            _uninstall_app,
            schema=vol.Schema({vol.Required("domain"): str}),
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "rollback_app",
            _rollback_app,
            schema=vol.Schema({vol.Required("domain"): str}),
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
