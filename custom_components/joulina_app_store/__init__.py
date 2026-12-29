"""Public bootstrap Store for private Joulina products."""

from __future__ import annotations

import base64
import importlib
import json
import logging
import re
import shutil
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from aiohttp import ClientError, ClientTimeout, web
from awesomeversion import AwesomeVersion
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.panel_custom import async_register_panel
from homeassistant.const import Platform
from homeassistant.core import ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.service import async_register_admin_service

from .catalog import CatalogError, async_load_catalog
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
    PLATFORMS,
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
from .runtime_entities import install_virtual_platforms, registry
from .storage import delete_leftovers_sync, tidy_sync, usage_sync
from .store import (
    JoulinaAppStore,
    RepositoryAccessError,
    UpdateError,
    backups_oldest_first,
    clear_install_progress,
    local_installed_apps_sync,
    normalize_version,
    replace_component,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
PANEL_PATH = "joulina-app-store"
DATA_RESTART_REQUIRED = f"{DOMAIN}_restart_required"
# In-process gateway for installed adapters. Unlike a service call, its payload never
# reaches the event bus or the recorder database.
DATA_RUNTIME_GATEWAY = f"{DOMAIN}_runtime_gateway"
MODULE_RUNTIME_BASE = "http://78524d8a-joulina-apps.local.hass.io:8099"
CORE_UI_CONTENT_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


def _set_restart_required(hass: HomeAssistant, required: bool) -> None:
    """Persist a restart request only for an action that could not complete live."""
    if required:
        hass.data[DATA_RESTART_REQUIRED] = True
    else:
        hass.data.pop(DATA_RESTART_REQUIRED, None)


def _read_bundled_core_ui_asset(path: str) -> tuple[bytes, str] | None:
    """Read a Core-owned UI asset without depending on the add-on process."""
    component_root = Path(__file__).resolve().parent
    asset_root = component_root if path.startswith("brand/") else component_root / "www"
    target = (asset_root / path).resolve()
    if asset_root.resolve() not in target.parents or not target.is_file():
        return None
    content_type = CORE_UI_CONTENT_TYPES.get(
        target.suffix, "application/octet-stream"
    )
    return target.read_bytes(), content_type


async def _call_runtime_module_request(
    hass: HomeAssistant,
    owner: str,
    module_id: str,
    operation: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Forward one generic request to a Core-owned runtime module."""
    if any(
        re.fullmatch(r"[a-z][a-z0-9_]+", value) is None
        for value in (owner, module_id, operation)
    ):
        raise HomeAssistantError("Invalid runtime module identity")
    token_path = Path(hass.config.path(".joulina_core", "gateway-token"))
    try:
        gateway_token = await hass.async_add_executor_job(token_path.read_text, "utf-8")
    except OSError as err:
        raise HomeAssistantError("Runtime module gateway is not ready") from err
    session = async_get_clientsession(hass)
    async with session.post(
        f"{MODULE_RUNTIME_BASE}/v1/modules/{owner}/{module_id}/{operation}",
        json=payload,
        headers={"X-Joulina-Gateway-Token": gateway_token.strip()},
    ) as response:
        result = await response.json(content_type=None)
        if response.status != 200 or not isinstance(result, dict):
            message = str(result.get("error") or "Runtime module request failed")
            raise HomeAssistantError(message)
        return result


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/call_module",
        vol.Required("owner"): str,
        vol.Required("module"): str,
        vol.Required("operation"): str,
        vol.Optional("payload", default={}): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def _websocket_call_module(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Call a module from its own panel, without filling the recorder database.

    Home Assistant stores every service call with its payload; this route does not.
    """
    try:
        result = await _call_runtime_module_request(
            hass, msg["owner"], msg["module"], msg["operation"], msg["payload"]
        )
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "module_error", str(err))
    except (ClientError, TimeoutError):
        connection.send_error(
            msg["id"], "not_reachable", "Joulina Core runtime is not reachable"
        )
    else:
        connection.send_result(msg["id"], result)


async def _tidy_storage(hass: HomeAssistant) -> None:
    """Clean up shared storage; a failure must never affect the action before it."""
    try:
        await hass.async_add_executor_job(tidy_sync, Path(hass.config.path()))
    except OSError as err:
        _LOGGER.warning("Joulina storage could not be tidied: %s", err)


class JoulinaRuntimePairView(HomeAssistantView):
    """Consume a one-time runtime-module pairing token from a paired plugin."""

    url = "/api/joulina_app_store/runtime/{owner}/{module_id}/pair"
    name = "api:joulina_app_store:runtime:pair"
    requires_auth = False
    cors_allowed = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def post(
        self, request: web.Request, owner: str, module_id: str
    ) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("pairing request must be an object")
            action = str(payload.get("action") or "")
            operation = {
                "heartbeat": "heartbeat_pairing",
                "plugin_sync": "plugin_sync",
            }.get(action, "consume_pairing")
            # Unknown fields pass through, so a module can extend its protocol alone.
            runtime_payload = {
                **payload,
                "token": str(payload.get("token") or ""),
                "pairing_id": str(payload.get("pairing_id") or ""),
                "origin": str(payload.get("origin") or ""),
                "extension_version": str(payload.get("extension_version") or ""),
                "correlation_id": str(payload.get("correlation_id") or ""),
                "token_hash_prefix": str(payload.get("token_hash_prefix") or "")[:12],
                "events": payload.get("events") if isinstance(payload.get("events"), list) else [],
                "download": str(payload.get("plugin_action") or "") == "download",
            }
            try:
                result = await _call_runtime_module_request(
                    self.hass, owner, module_id, operation, runtime_payload
                )
            except (ClientError, TimeoutError):
                if not runtime_payload["correlation_id"]:
                    raise
                result = await _call_runtime_module_request(
                    self.hass, owner, module_id, operation, runtime_payload
                )
        except (ClientError, TimeoutError) as err:
            return web.json_response(
                {
                    "error": "bridge_runtime_unavailable",
                    "message": "De runtimemodule is tijdelijk niet bereikbaar.",
                },
                status=503,
                headers={"Cache-Control": "no-store"},
            )
        except HomeAssistantError as err:
            message = str(err)
            invalid = "expired or invalid" in message.lower() or "pairing" in message.lower()
            return web.json_response(
                {
                    "error": "expired_or_invalid_pairing" if invalid else "bridge_runtime_unavailable",
                    "message": "De koppelcode is verlopen of ongeldig." if invalid else f"De runtimemodule is niet beschikbaar: {message}",
                },
                status=403 if invalid else 503,
                headers={"Cache-Control": "no-store"},
            )
        except ValueError:
            return web.json_response(
                {"error": "expired_or_invalid_pairing", "message": "De koppelcode is verlopen of ongeldig."},
                status=403,
                headers={"Cache-Control": "no-store"},
            )
        response = (
            result
            if operation == "plugin_sync"
            else {"paired": True, **({"pairing_id": result.get("pairing_id")} if result.get("pairing_id") else {})}
        )
        return web.json_response(response, headers={"Cache-Control": "no-store"})


class JoulinaCoreUiView(HomeAssistantView):
    """Serve Core UI locally and proxy installed app UI through the add-on."""

    url = "/joulina_app_store/core-ui/{path:.*}"
    name = "joulina_app_store:core-ui"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, path: str) -> web.StreamResponse:
        bundled = await self.hass.async_add_executor_job(
            _read_bundled_core_ui_asset, path
        )
        if bundled is not None:
            body, content_type = bundled
            return web.Response(
                body=body,
                headers={"Content-Type": content_type, "Cache-Control": "no-cache"},
            )

        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{MODULE_RUNTIME_BASE}/ui/{path}",
                timeout=ClientTimeout(total=5),
            ) as response:
                headers = {
                    key: value
                    for key in ("Content-Type", "Cache-Control")
                    if (value := response.headers.get(key))
                }
                return web.Response(
                    body=await response.read(),
                    status=response.status,
                    headers=headers,
                )
        except (ClientError, TimeoutError):
            return web.json_response(
                {"ok": False, "error": "Joulina Apps Core is not running"},
                status=503,
            )


def _installed_runtime_manifests_sync(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Read installed pure Core-runtime package manifests."""
    root = Path(hass.config.path(".joulina_core", "apps"))
    manifests = []
    for path in sorted(root.glob("joulina_*/manifest.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        contract = manifest.get("joulina") or {}
        if isinstance(contract, dict) and contract.get("runtime") in {
            "joulina_core",
            "joulina_addon",
        }:
            manifests.append(manifest)
    return manifests


async def _register_runtime_panel(
    hass: HomeAssistant, manifest: dict[str, Any]
) -> None:
    """Register one app-owned panel without loading product Python into HA."""
    contract = manifest.get("joulina") or {}
    panel = contract.get("panel") if isinstance(contract, dict) else None
    if not isinstance(panel, dict):
        return
    path = str(panel.get("path") or "").strip("/")
    component = str(panel.get("component") or "")
    asset = str(panel.get("asset") or "")
    domain = str(manifest.get("domain") or "")
    if not all((path, component, asset, domain)):
        return
    if frontend.async_panel_exists(hass, path):
        frontend.async_remove_panel(hass, path)
    await async_register_panel(
        hass,
        frontend_url_path=path,
        webcomponent_name=component,
        sidebar_title=None,
        sidebar_icon=None,
        module_url=(
            f"/joulina_app_store/core-ui/apps/{domain}/{asset}"
            f"?v={manifest.get('version') or VERSION}"
        ),
        require_admin=True,
    )


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Register the App Store panel, static frontend, and installed Core panels."""
    install_virtual_platforms(__package__, PLATFORMS)
    hass.data.pop(DATA_RESTART_REQUIRED, None)
    hass.http.register_view(JoulinaCoreUiView(hass))
    hass.http.register_view(JoulinaRuntimePairView(hass))
    await async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH,
        webcomponent_name="joulina-app-store",
        sidebar_title="Joulina Apps",
        sidebar_icon="mdi:apps",
        module_url=f"/joulina_app_store/core-ui/app.js?v={VERSION}",
        config_panel_domain=DOMAIN,
        require_admin=True,
    )
    _register_services(hass)
    websocket_api.async_register_command(hass, _websocket_call_module)

    @callback
    def tidy(_now: Any = None) -> None:
        hass.async_create_background_task(_tidy_storage(hass), "joulina_tidy_storage")

    tidy()
    async_track_time_interval(hass, tidy, timedelta(days=1), cancel_on_shutdown=True)

    async def runtime_gateway(
        owner: str, module_id: str, operation: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            return await _call_runtime_module_request(
                hass, owner, module_id, operation, payload
            )
        except (ClientError, TimeoutError) as err:
            raise HomeAssistantError("Joulina Core runtime is not reachable") from err

    hass.data[DATA_RUNTIME_GATEWAY] = runtime_gateway
    manifests = await hass.async_add_executor_job(
        _installed_runtime_manifests_sync, hass
    )
    for manifest in manifests:
        await _register_runtime_panel(hass, manifest)
    await _auto_configure_installed_apps(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the Store entry; entity platforms are loaded on first use."""
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload only runtime entity platforms that modules actually used."""
    loaded = tuple(Platform(value) for value in registry(hass).adders)
    return not loaded or await hass.config_entries.async_unload_platforms(entry, loaded)


def _installed_manifest_sync(hass: HomeAssistant, domain: str | None) -> dict[str, Any] | None:
    """Read an app manifest from Core runtime storage or legacy HA storage."""
    if not domain:
        return None
    candidates = (
        Path(hass.config.path(".joulina_core", "apps", domain, "manifest.json")),
        Path(hass.config.path("custom_components", domain, "manifest.json")),
    )
    for manifest_path in candidates:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        return manifest if isinstance(manifest, dict) else None
    return None


def _installed_version_sync(hass: HomeAssistant, domain: str | None) -> str:
    """Read an installed Joulina app version outside the event loop."""
    manifest = _installed_manifest_sync(hass, domain)
    return str(manifest.get("version") or "0.0.0") if manifest else "0.0.0"


def _local_installed_apps_sync(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Add live module status to the tested local manifest inventory."""
    return local_installed_apps_sync(hass, _core_modules_sync(hass))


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


async def _live_activate_legacy_integration(
    hass: HomeAssistant, domain: str, *, auto_configure: bool
) -> bool:
    """Load or reload one legacy integration without re-registering global views."""
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.loader import async_clear_custom_components_cache
    from homeassistant.setup import async_setup_component

    entries = list(hass.config_entries.async_entries(domain))
    component_loaded = domain in hass.config.components
    if component_loaded:
        for entry in entries:
            if (
                entry.state is ConfigEntryState.LOADED
                and not await hass.config_entries.async_unload(entry.entry_id)
            ):
                return False
        async_clear_custom_components_cache(hass)
        await hass.async_add_executor_job(
            _forget_loaded_integration_sync, hass, domain
        )
        importlib.invalidate_caches()
    else:
        async_clear_custom_components_cache(hass)
        importlib.invalidate_caches()
        if not await async_setup_component(hass, domain, {}):
            return False

    if not entries:
        if not auto_configure:
            return domain in hass.config.components
        if not await _auto_configure_domain(hass, domain):
            return False
        entries = list(hass.config_entries.async_entries(domain))

    for entry in entries:
        if entry.state is not ConfigEntryState.LOADED and not await hass.config_entries.async_setup(
            entry.entry_id
        ):
            return False
    return domain in hass.config.components and all(
        entry.state is ConfigEntryState.LOADED for entry in entries
    )


def _installed_contract_sync(
    hass: HomeAssistant, domain: str | None
) -> dict[str, Any] | None:
    """Read the installed app's optional Joulina communication contract."""
    manifest = _installed_manifest_sync(hass, domain)
    if not manifest:
        return None
    contract = manifest.get("joulina")
    return dict(contract) if isinstance(contract, dict) and contract else None


def _normalize_contract(contract: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize operational contract fields, ignoring package presentation metadata."""
    source = contract or {}
    normalized = json.loads(
        json.dumps(
            {
                key: source[key]
                for key in ("runtime", "provides", "requires", "modules")
                if key in source
            }
        )
    )
    for key in ("provides", "requires", "modules"):
        if normalized.get(key) == []:
            normalized.pop(key)
    for key, text in (("requires", "reason"), ("modules", "description")):
        for item in normalized.get(key, []):
            if isinstance(item, dict):
                item.pop(text, None)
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


def _installed_component_path_sync(hass: HomeAssistant, domain: str) -> Path:
    """Return the active Core-runtime or legacy Home Assistant app directory."""
    candidates = (
        Path(hass.config.path(".joulina_core", "apps", domain)),
        Path(hass.config.path("custom_components", domain)),
    )
    return next((path for path in candidates if path.is_dir()), candidates[-1])


def _remove_legacy_component_sync(hass: HomeAssistant, domain: str) -> None:
    """Remove files for a legacy HA adapter after Core-runtime migration."""
    component = Path(hass.config.path("custom_components", domain))
    if component.is_dir():
        backup_root = Path(hass.config.path("backups", domain, "legacy-ha-adapter"))
        shutil.rmtree(backup_root, ignore_errors=True)
        shutil.copytree(component, backup_root)
        shutil.rmtree(component)


def _forget_loaded_integration_sync(hass: HomeAssistant, domain: str) -> None:
    """Remove one live integration from Python and Home Assistant loader caches."""
    package = f"custom_components.{domain}"
    for cache, root in (
        (sys.modules, package),
        (hass.data.get("components", {}), domain),
        (hass.data.get("missing_platforms", {}), domain),
    ):
        for name in [key for key in cache if key == root or key.startswith(root + ".")]:
            del cache[name]
    importlib.invalidate_caches()


def _uninstall_component_sync(hass: HomeAssistant, domain: str) -> str | None:
    """Back up and remove one installed Joulina component for later restoration."""
    if re.fullmatch(r"joulina_[a-z0-9_]+", domain) is None or domain == DOMAIN:
        raise HomeAssistantError("Invalid Joulina app domain")
    component = _installed_component_path_sync(hass, domain)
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
    shutil.copytree(component, backup_dir, ignore=shutil.ignore_patterns("__pycache__"))
    try:
        shutil.rmtree(component)
    except Exception as err:
        shutil.rmtree(component, ignore_errors=True)
        shutil.copytree(backup_dir, component)
        raise HomeAssistantError("Uninstall failed; the app was restored") from err
    return str(backup_dir)


def _safe_log_record(value: Any) -> Any:
    """Redact secret-bearing log fields recursively while retaining diagnostics."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            normalized = str(key).lower()
            if any(
                marker in normalized
                for marker in (
                    "token",
                    "secret",
                    "password",
                    "cookie",
                    "authorization",
                    "pairing_id",
                )
            ):
                result[str(key)] = "[redacted]"
            else:
                result[str(key)] = _safe_log_record(item)
        return result
    if isinstance(value, list):
        return [_safe_log_record(item) for item in value]
    return value


def _core_modules_sync(hass: HomeAssistant) -> list[dict[str, Any]]:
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
    return backups_oldest_first(root)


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

    core_runtime = (
        isinstance(manifest.get("joulina"), dict)
        and manifest["joulina"].get("runtime") in {"joulina_core", "joulina_addon"}
    )
    component = (
        Path(hass.config.path(".joulina_core", "apps", domain))
        if core_runtime
        else Path(hass.config.path("custom_components", domain))
    )
    safety = Path(hass.config.path("backups", domain, f"rollback-{backups[-1]}"))
    shutil.rmtree(safety, ignore_errors=True)
    if component.exists():
        shutil.copytree(component, safety)
    try:
        replace_component(component, backup)
    except OSError as err:
        raise HomeAssistantError("Rollback failed; the current version is unchanged") from err
    return str(manifest.get("version") or backups[-1])


async def _official_catalog(
    hass: HomeAssistant,
    entry: ConfigEntry | None,
    *,
    force: bool = False,
) -> tuple[str, list[dict[str, Any]], str | None]:
    """Load official apps only through the configured private GitHub access key."""
    if entry is None:
        return "", [], "Voeg in Toegang een GitHub-toegangssleutel toe"
    token = _token_for(entry, {})
    if not token:
        return "", [], "De GitHub-toegangssleutel ontbreekt of is verlopen"
    try:
        return await async_load_catalog(hass, token, force=force)
    except CatalogError as err:
        return "", [], str(err)


async def _catalog_connections(
    hass: HomeAssistant,
    entry: ConfigEntry | None,
    official_apps: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return authenticated official apps and configured custom repositories."""
    official = official_apps
    if official is None:
        _, official, _ = await _official_catalog(hass, entry)
    return [*(dict(app) for app in official or []), *_custom_repositories(entry)]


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

    def _active_install_progress() -> dict[str, dict[str, Any]]:
        progress = hass.data.get("joulina_app_store_install_progress", {})
        active = {}
        for repository, record in list(progress.items()):
            if record.get("phase") in ("complete", "error") and not record.get("running"):
                clear_install_progress(hass, repository)
                continue
            if isinstance(record, dict):
                active[repository] = dict(record)
        return active

    async def _get_install_progress(call: ServiceCall) -> dict[str, Any]:
        repository = str(call.data[CONF_REPOSITORY] or "").strip()
        progress = hass.data.get("joulina_app_store_install_progress", {})
        result = dict(progress.get(repository) or {})
        if result.get("phase") in ("complete", "error") and not result.get("running"):
            clear_install_progress(hass, repository)
        return {"progress": result}

    async def _download_runtime_asset(call: ServiceCall) -> dict[str, Any]:
        owner = str(call.data["owner"] or "")
        asset_id = str(call.data["asset"] or "")
        if re.fullmatch(r"[a-z][a-z0-9_]+", owner) is None:
            raise HomeAssistantError("Invalid runtime asset owner")
        manifest = await hass.async_add_executor_job(
            _installed_manifest_sync, hass, owner
        )
        contract = manifest.get("joulina") if isinstance(manifest, dict) else None
        assets = contract.get("assets") if isinstance(contract, dict) else None
        relative = assets.get(asset_id) if isinstance(assets, dict) else None
        if not isinstance(relative, str):
            raise HomeAssistantError("Runtime asset is not declared")
        root = Path(hass.config.path(".joulina_core", "apps", owner)).resolve()
        target = (root / relative).resolve()
        if root not in target.parents or not target.is_file():
            raise HomeAssistantError("Runtime asset is unavailable")
        payload = await hass.async_add_executor_job(target.read_bytes)
        return {
            "filename": target.name,
            "data": base64.b64encode(payload).decode("ascii"),
        }

    async def _sync_runtime_entities(call: ServiceCall) -> dict[str, Any]:
        owner = str(call.data["owner"] or "")
        module_id = str(call.data["module"] or "")
        entities = list(call.data.get("entities") or [])
        if any(
            re.fullmatch(r"[a-z][a-z0-9_]+", value) is None
            for value in (owner, module_id)
        ):
            raise HomeAssistantError("Invalid runtime entity owner or module")
        runtime_registry = registry(hass)
        requested_platforms = {
            str(entity.get("platform") or "")
            for entity in entities
            if isinstance(entity, dict)
        }
        entry = _store_entry(hass)
        supported = {platform.value for platform in PLATFORMS}
        invalid = requested_platforms - supported
        if invalid:
            raise HomeAssistantError(
                "Unsupported Home Assistant entity platform: " + ", ".join(sorted(invalid))
            )
        if entry is not None:
            missing = requested_platforms - runtime_registry.adders.keys()
            if missing:
                await hass.config_entries.async_forward_entry_setups(
                    entry, tuple(Platform(value) for value in sorted(missing))
                )
        try:
            result = await runtime_registry.sync(hass, owner, module_id, entities)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        return {"success": True, **result}

    async def _get_storage(call: ServiceCall) -> dict[str, Any]:
        """Report the storage of every product, installed or not."""
        products = await hass.async_add_executor_job(
            usage_sync, Path(hass.config.path())
        )
        return {"products": products, "total": sum(item["total"] for item in products)}

    async def _delete_app_data(call: ServiceCall) -> dict[str, Any]:
        """Erase what an already removed product left behind."""
        try:
            await hass.async_add_executor_job(
                delete_leftovers_sync, Path(hass.config.path()), str(call.data["domain"])
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        return {"success": True}

    async def _get_logs(call: ServiceCall) -> dict[str, Any]:
        limit = max(20, min(500, int(call.data.get("limit") or 200)))
        logs: list[dict[str, Any]] = []
        supervisor_path = Path(hass.config.path(".joulina_core", "supervisor.log.json"))
        try:
            core_records = json.loads(
                await hass.async_add_executor_job(supervisor_path.read_text, "utf-8")
            )
        except (OSError, ValueError):
            core_records = []
        if isinstance(core_records, list):
            logs.extend(record for record in core_records if isinstance(record, dict))

        app_diagnostics_dir = Path(hass.config.path(".joulina_core", "app-diagnostics"))
        try:
            diagnostic_files = await hass.async_add_executor_job(
                lambda: list(app_diagnostics_dir.rglob("*.json"))
            )
        except OSError:
            diagnostic_files = []
        for diagnostic_path in diagnostic_files:
            try:
                records = json.loads(
                    await hass.async_add_executor_job(
                        diagnostic_path.read_text, "utf-8"
                    )
                )
                if not isinstance(records, list):
                    continue
                inferred_owner = (
                    diagnostic_path.relative_to(app_diagnostics_dir).parts[0]
                    if diagnostic_path.parent != app_diagnostics_dir
                    else diagnostic_path.stem
                )
                for record in records:
                    if not isinstance(record, dict):
                        continue
                    logs.append({
                        "owner": inferred_owner,
                        "source": f"{inferred_owner}.{diagnostic_path.stem}",
                        **record,
                    })
            except (OSError, ValueError):
                continue

        modules = await hass.async_add_executor_job(_core_modules_sync, hass)
        for module in modules:
            owner = str(module.get("owner") or "")
            module_id = str(module.get("id") or "")
            logs.append({
                "timestamp": time.time(),
                "source": f"{owner}.{module_id}",
                "owner": owner,
                "level": "error" if module.get("state") == "error" else "info",
                "event": "module_status",
                "message": str(module.get("error") or f"state={module.get('state')} pid={module.get('pid') or '-'}"),
            })
            try:
                status = await _call_runtime_module_request(
                    hass, owner, module_id, "status", {}
                )
                diagnostics = []
                if isinstance(status, dict):
                    diagnostics = status.get("logs", status.get("diagnostics", []))
                if isinstance(diagnostics, list):
                    for record in diagnostics:
                        if isinstance(record, dict):
                            logs.append({
                                **record,
                                "source": record.get("source") or f"{owner}.{module_id}",
                                "owner": record.get("owner") or owner,
                            })
            except (ClientError, HomeAssistantError, TimeoutError):
                continue
        logs.sort(key=lambda item: float(item.get("timestamp") or 0), reverse=True)
        safe_logs = _safe_log_record(logs[:limit])
        return {"logs": safe_logs, "generated_at": time.time()}

    async def _get_store(call: ServiceCall) -> dict[str, Any]:
        entry = _store_entry(hass)
        custom = _custom_repositories(entry)
        global_token_configured = bool(entry and entry.data.get(CONF_TOKEN))
        expires_at = str(entry.data.get(CONF_TOKEN_EXPIRES_AT) or "") if entry else ""
        days_left = _token_days_left(expires_at)
        if call.data.get("local_only"):
            configured_grants = (
                entry.data.get(CONF_CAPABILITY_GRANTS, []) if entry else []
            )
            repositories = [
                {
                    "repository": connection[CONF_REPOSITORY],
                    "token_configured": bool(connection.get(CONF_TOKEN)),
                    "uses_global_token": not bool(connection.get(CONF_TOKEN)),
                    "name": connection.get("name") or _app_name(connection[CONF_REPOSITORY]),
                }
                for connection in custom
            ]
            local_apps = await hass.async_add_executor_job(
                _local_installed_apps_sync, hass
            )
            return {
                "store_version": VERSION,
                "auth": {
                    "token_configured": global_token_configured,
                    "connected": global_token_configured and days_left != 0,
                    "checking": global_token_configured and days_left != 0,
                    "expires_at": expires_at or None,
                    "days_left": days_left,
                    "expired": bool(expires_at) and days_left == 0,
                    "error": None,
                    "create_url": TOKEN_CREATE_URL,
                    "request_url": ACCESS_REQUEST_URL,
                },
                "repositories": repositories,
                "addons": [dict(addon) for addon in OFFICIAL_ADDONS],
                "catalog": {
                    "version": None,
                    "private": True,
                    "loading": global_token_configured,
                    "offline": not global_token_configured,
                    "error": None,
                },
                "capabilities": {},
                "capability_grants": sorted(str(item) for item in configured_grants),
                "core_modules": await hass.async_add_executor_job(_core_modules_sync, hass),
                "install_progress": _active_install_progress(),
                "restart_required": bool(hass.data.get(DATA_RESTART_REQUIRED, False)),
                "apps": local_apps,
            }
        catalog_version, official_apps, catalog_error = await _official_catalog(
            hass, entry, force=bool(call.data.get("refresh"))
        )
        apps: list[dict[str, Any]] = []

        local_apps = await hass.async_add_executor_job(
            _local_installed_apps_sync, hass
        )
        for official in official_apps:
            connection = dict(official)
            await _append_app(apps, connection, entry, official=True)
        for connection in custom:
            await _append_app(apps, connection, entry, official=False)
        catalog_ids = {str(app.get("id")) for app in apps}
        apps.extend(
            app for app in local_apps if str(app.get("id")) not in catalog_ids
        )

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
                        "description": declared.get("description"),
                        "state": "standby" if declared.get("autostart") is False else "pending",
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
                app["required_dependencies"] = [
                    {
                        "app_id": dependency_id,
                        "name": next(
                            (
                                item["name"]
                                for item in apps
                                if item["id"] == dependency_id
                            ),
                            dependency_id,
                        ),
                    }
                    for dependency_id in resolution.order[:-1]
                ]
                app["blocked_permissions"] = resolution.blocked_permissions
                app["optional_capabilities"] = [
                    item.capability for item in resolution.missing_optional
                ]
                app["optional_dependencies"] = []
                for requirement in contracts[app["id"]].requires:
                    if not requirement.optional:
                        continue
                    provider = resolution.providers.get(requirement.capability)
                    if provider is None:
                        continue
                    provider_app = next(
                        (item for item in apps if item["id"] == provider.app_id),
                        None,
                    )
                    if provider_app is None:
                        continue
                    app["optional_dependencies"].append(
                        {
                            "app_id": provider.app_id,
                            "provider_name": provider_app["name"],
                            "capability": requirement.capability,
                            "repository": provider_app["repository"],
                            "installed": provider_app["installed"],
                            "reason": requirement.reason or None,
                        }
                    )
                app["dependency_error"] = None
            except ContractError as err:
                app["dependency_order"] = []
                app["dependency_providers"] = {}
                app["blocked_permissions"] = []
                app["optional_capabilities"] = []
                app["optional_dependencies"] = []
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
        return {
            "store_version": VERSION,
            "auth": {
                "token_configured": global_token_configured,
                "connected": global_token_configured and days_left != 0 and catalog_error is None,
                "expires_at": expires_at or None,
                "days_left": days_left,
                "expired": bool(expires_at) and days_left == 0,
                "error": catalog_error,
                "create_url": TOKEN_CREATE_URL,
                "request_url": ACCESS_REQUEST_URL,
            },
            "repositories": repositories,
            "addons": [dict(addon) for addon in OFFICIAL_ADDONS],
            "catalog": {
                "version": catalog_version or None,
                "private": True,
                "offline": bool(catalog_error),
                "error": catalog_error,
            },
            "capabilities": capability_registry,
            "capability_grants": sorted(grants),
            "core_modules": core_modules,
            "install_progress": _active_install_progress(),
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
        kind = str(connection.get("kind") or "home_assistant_app")
        category = str(connection.get("category") or ("addon" if kind == "addon" else "app"))
        runtime = str(connection.get("runtime") or kind)
        token = _token_for(config_entry, connection)
        domain = str(connection.get("domain") or "") or None
        browser_extension = runtime == "browser_extension"
        installed = "0.0.0" if browser_extension else await _installed_version(hass, domain)
        latest = str(connection.get("latest_version") or installed)
        release_url = str(connection.get("release_url") or "") or None
        release_summary = ""
        error = None
        repository_access = "missing"
        access_message = None
        if token:
            try:
                release = await JoulinaAppStore(hass, repository, token).latest_release()
                latest = release.version
                release_url = release.release_url
                release_summary = release.release_summary
                repository_access = "available"
            except RepositoryAccessError as err:
                repository_access = "denied"
                error = str(err)
                access_message = (
                    "De sleutel leest de catalogus, maar heeft geen leestoegang "
                    "tot deze repository."
                )
            except UpdateError as err:
                repository_access = "unavailable"
                error = str(err)
                access_message = "Release-informatie is tijdelijk niet beschikbaar."
        else:
            error = "Voeg eerst een GitHub-toegangssleutel toe"
            access_message = "Voeg in Toegang een GitHub-toegangssleutel toe."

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
        core_runtime = (connection.get("joulina") or {}).get("runtime") in {
            "joulina_core",
            "joulina_addon",
        } or connection.get("runtime") in {"joulina_core", "joulina_addon"}
        missing_services = (
            []
            if core_runtime
            else [
                service
                for service in declared_services
                if not hass.services.has_service(*service.split(".", 1))
            ]
        )
        apps.append(
            {
                "id": connection.get("id") or repository,
                "name": connection.get("name") or _app_name(repository),
                "description": connection.get(
                    "description",
                    "App uit een private custom Joulina-repository.",
                ),
                "repository": repository,
                "kind": kind,
                "category": category,
                "runtime": runtime,
                "official": official,
                "dependencies": list(connection.get("dependencies", [])),
                "joulina": connection.get("joulina") or {},
                "contract": connection.get("joulina") or {},
                "installed": installed != "0.0.0",
                "installed_version": installed,
                "installed_contract": installed_contract,
                "installed_contract_compatible": installed_contract_compatible,
                "runtime_loaded": bool(
                    connection.get("runtime") in {"joulina_core", "joulina_addon"}
                    or (connection.get("joulina") or {}).get("runtime")
                    in {"joulina_core", "joulina_addon"}
                    or (domain and domain in hass.config.components)
                ),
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
                "release_summary": release_summary,
                "install_url": connection.get("install_url"),
                "launch_path": connection.get("launch_path"),
                "repository_access": repository_access,
                "access_message": access_message,
                "token_configured": bool(token),
                "connected": repository_access == "available",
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

    async def _rollback_app(call: ServiceCall) -> dict[str, Any]:
        domain = str(call.data["domain"]).strip()
        version = await hass.async_add_executor_job(_rollback_sync, hass, domain)
        manifest = await hass.async_add_executor_job(
            _installed_manifest_sync, hass, domain
        )
        core_runtime = bool(
            isinstance(manifest, dict)
            and isinstance(manifest.get("joulina"), dict)
            and manifest["joulina"].get("runtime")
            in {"joulina_core", "joulina_addon"}
        )
        restart_required = False
        if not core_runtime:
            try:
                activated = await _live_activate_legacy_integration(
                    hass,
                    domain,
                    auto_configure=bool(
                        isinstance(manifest, dict)
                        and isinstance(manifest.get("joulina"), dict)
                        and manifest["joulina"].get("auto_config") is True
                    ),
                )
                restart_required = not activated
            except Exception:  # noqa: BLE001 - restart only on real live activation failure
                restart_required = True
        _set_restart_required(hass, restart_required)
        await _tidy_storage(hass)
        return {
            "success": True,
            "domain": domain,
            "version": version,
            "restart_required": restart_required,
        }
    async def _uninstall_app(call: ServiceCall) -> dict[str, Any]:
        """Remove one app while blocking installed consumers of its capabilities."""
        domain = str(call.data["domain"]).strip()
        entry = _store_entry(hass)
        connections = await _catalog_connections(hass, entry)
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

        installed_manifest = await hass.async_add_executor_job(
            _installed_manifest_sync, hass, domain
        )
        panel = (
            (installed_manifest.get("joulina") or {}).get("panel")
            if isinstance(installed_manifest, dict)
            else None
        )
        panel_path = (
            str(panel["path"]).strip("/")
            if isinstance(panel, dict) and panel.get("path")
            else str(target.get("launch_path") or "").strip("/")
        )
        if panel_path and frontend.async_panel_exists(hass, panel_path):
            frontend.async_remove_panel(hass, panel_path)
        core_runtime = bool(
            isinstance(installed_manifest, dict)
            and isinstance(installed_manifest.get("joulina"), dict)
            and installed_manifest["joulina"].get("runtime")
            in {"joulina_core", "joulina_addon"}
        )
        restart_required = False
        if not core_runtime:
            for config_entry in hass.config_entries.async_entries(domain):
                if not await hass.config_entries.async_unload(config_entry.entry_id):
                    restart_required = True
                    break
            if not restart_required:
                for config_entry in hass.config_entries.async_entries(domain):
                    await hass.config_entries.async_remove(config_entry.entry_id)
                from homeassistant.loader import async_clear_custom_components_cache

                async_clear_custom_components_cache(hass)
                await hass.async_add_executor_job(
                    _forget_loaded_integration_sync, hass, domain
                )
                if domain in hass.config.components:
                    hass.config.components.remove(domain)
                for service in list(hass.services.async_services().get(domain, {})):
                    hass.services.async_remove(domain, service)
        else:
            for config_entry in hass.config_entries.async_entries(domain):
                await hass.config_entries.async_remove(config_entry.entry_id)
        backup = await hass.async_add_executor_job(
            _uninstall_component_sync, hass, domain
        )
        _set_restart_required(hass, restart_required)
        await _tidy_storage(hass)
        return {
            "success": True,
            "domain": domain,
            "backup": backup,
            "restart_required": restart_required,
        }
    async def _call_capability(call: ServiceCall) -> dict[str, Any]:
        """Route one approved consumer request to a versioned capability endpoint."""
        consumer_id = str(call.data["consumer"])
        entry = _store_entry(hass)
        if entry is None:
            raise HomeAssistantError("Joulina capability access is not configured")
        capability = str(call.data["capability"])
        endpoint = str(call.data["service"])
        # Installed manifests describe what runs now and need no GitHub connection.
        contracts = contracts_from_catalog(
            await hass.async_add_executor_job(_local_installed_apps_sync, hass)
        )
        grants = set(entry.data.get(CONF_CAPABILITY_GRANTS, []))
        try:
            resolution = resolve_dependencies(
                consumer_id,
                contracts,
                grants=grants,
            )
        except ContractError as err:
            raise HomeAssistantError(f"Capability request is not compatible: {err}") from err
        provider = resolution.providers.get(capability)
        if provider is None:
            raise HomeAssistantError(f"Consumer {consumer_id} does not require {capability}")
        consumer_contract = contracts.get(consumer_id)
        requirement = next(
            (
                item
                for item in consumer_contract.requires
                if item.capability == capability
            ),
            None,
        ) if consumer_contract else None
        requested_permissions = (
            set(requirement.permissions or provider.permissions)
            if requirement
            else set(provider.permissions)
        )
        missing_grants = [
            permission
            for permission in requested_permissions
            if permission not in grants
            and f"{consumer_id}:{provider.app_id}:{capability}:{permission}" not in grants
        ]
        if missing_grants:
            raise HomeAssistantError("Capability permission has not been granted")
        if endpoint not in provider.services:
            raise HomeAssistantError("Requested service is not declared by the provider")
        domain, service = endpoint.split(".", 1)
        if hass.services.has_service(domain, service):
            response = await hass.services.async_call(
                domain,
                service,
                dict(call.data.get("service_data") or {}),
                blocking=True,
                context=call.context,
                return_response=True,
            )
        else:
            provider_manifest = await hass.async_add_executor_job(
                _installed_manifest_sync, hass, provider.app_id
            )
            provider_contract = (
                provider_manifest.get("joulina")
                if isinstance(provider_manifest, dict)
                else None
            )
            runtime_kind = (
                provider_contract.get("runtime")
                if isinstance(provider_contract, dict)
                else None
            )
            modules = (
                provider_contract.get("modules")
                if isinstance(provider_contract, dict)
                else None
            )
            if runtime_kind not in {"joulina_core", "joulina_addon"} or not isinstance(
                modules, list
            ) or len(modules) != 1:
                raise HomeAssistantError(
                    "Capability provider service is not currently available"
                )
            module = modules[0]
            response = await _call_runtime_module_request(
                hass,
                provider.app_id,
                str(module.get("id") or ""),
                service,
                dict(call.data.get("service_data") or {}),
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
        domain = str(connection.get("domain") or "") or None
        first_install = await _installed_version(hass, domain) == "0.0.0"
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
        activation_pending = False
        restart_required = False
        if result.core_runtime:
            for stale_entry in hass.config_entries.async_entries(result.domain):
                await hass.config_entries.async_remove(stale_entry.entry_id)
            await hass.async_add_executor_job(
                _remove_legacy_component_sync, hass, result.domain
            )
            manifest = await hass.async_add_executor_job(
                _installed_manifest_sync, hass, result.domain
            )
            if manifest:
                await _register_runtime_panel(hass, manifest)
        else:
            try:
                auto_configured = await _live_activate_legacy_integration(
                    hass,
                    result.domain,
                    auto_configure=bool(
                        result.contract and result.contract.get("auto_config") is True
                    ),
                )
                activation_pending = not auto_configured
                restart_required = not auto_configured
            except Exception:  # noqa: BLE001 - restart only on real live activation failure
                activation_pending = True
                restart_required = True
        if auto_configured and hass.services.has_service(result.domain, "reload_frontend"):
            await hass.services.async_call(
                result.domain,
                "reload_frontend",
                {},
                blocking=True,
                return_response=True,
            )
        return {
            "success": True,
            "version": result.version,
            "domain": result.domain,
            "auto_configured": auto_configured,
            "activation_pending": activation_pending,
            "core_runtime": result.core_runtime,
            "backup": str(result.backup_path) if result.backup_path else None,
            "restart_required": restart_required,
        }

    async def _call_runtime_module(call: ServiceCall) -> dict[str, Any]:
        """Forward one generic operation to an app-owned runtime module."""
        return await _call_runtime_module_request(
            hass,
            str(call.data["owner"]),
            str(call.data["module"]),
            str(call.data["operation"]),
            dict(call.data.get("payload") or {}),
        )

    async def _install_app(call: ServiceCall) -> dict[str, Any]:
        """Resolve, authorize, and install an app with its capability providers."""
        repository = call.data[CONF_REPOSITORY].strip().strip("/")
        entry = _store_entry(hass)
        if entry is None:
            raise HomeAssistantError("Open Toegang in Joulina Apps before installing")
        connections = await _catalog_connections(hass, entry)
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
        restart_required = any(result["restart_required"] for result in results)
        _set_restart_required(hass, restart_required)
        await _tidy_storage(hass)
        primary = results[-1]
        return {
            **primary,
            "restart_required": restart_required,
            "activation_pending": bool(primary.get("activation_pending")),
            "installed_apps": [result["domain"] for result in results],
            "dependency_order": resolution.order,
        }

    if not hass.services.has_service(DOMAIN, "get_logs"):
        async_register_admin_service(
            hass,
            DOMAIN,
            "get_logs",
            _get_logs,
            schema=vol.Schema({vol.Optional("limit", default=200): int}),
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "get_storage",
            _get_storage,
            schema=vol.Schema({}),
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "delete_app_data",
            _delete_app_data,
            schema=vol.Schema({vol.Required("domain"): str}),
            supports_response=SupportsResponse.OPTIONAL,
        )
    if not hass.services.has_service(DOMAIN, "get_store"):
        async_register_admin_service(
            hass,
            DOMAIN,
            "get_store",
            _get_store,
            schema=vol.Schema(
                {
                    vol.Optional("refresh", default=False): bool,
                    vol.Optional("local_only", default=False): bool,
                }
            ),
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "call_runtime_module",
            _call_runtime_module,
            schema=vol.Schema(
                {
                    vol.Required("owner"): str,
                    vol.Required("module"): str,
                    vol.Required("operation"): str,
                    vol.Optional("payload", default={}): dict,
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
            "download_runtime_asset",
            _download_runtime_asset,
            schema=vol.Schema(
                {
                    vol.Required("owner"): str,
                    vol.Required("asset"): str,
                }
            ),
            supports_response=SupportsResponse.ONLY,
        )
        async_register_admin_service(
            hass,
            DOMAIN,
            "sync_runtime_entities",
            _sync_runtime_entities,
            schema=vol.Schema(
                {
                    vol.Required("owner"): str,
                    vol.Required("module"): str,
                    vol.Required("entities", default=[]): [dict],
                }
            ),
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
