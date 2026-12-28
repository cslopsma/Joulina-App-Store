"""Authenticated loading and validation of the private Joulina app catalog."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import time
from typing import TYPE_CHECKING, Any

from aiohttp import ClientTimeout
from homeassistant.helpers.aiohttp_client import async_get_clientsession

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

CATALOG_REPOSITORY = "cslopsma/Joulina-Catalog"
CATALOG_PATH = "catalog.json"
CATALOG_CACHE_SECONDS = 60
REPOSITORY_PATTERN = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
ID_PATTERN = re.compile(r"[a-z][a-z0-9_]+")


class CatalogError(ValueError):
    """The private Joulina catalog cannot be loaded safely."""


def validate_catalog(data: Any) -> tuple[str, list[dict[str, Any]]]:
    """Validate and normalize the authenticated catalog payload."""
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise CatalogError("Unsupported Joulina catalog schema")
    version = str(data.get("catalog_version") or "").strip()
    if not version:
        raise CatalogError("Catalog version is missing")
    raw_apps = data.get("apps")
    if not isinstance(raw_apps, list):
        raise CatalogError("Catalog apps must be an array")

    apps: list[dict[str, Any]] = []
    app_ids: set[str] = set()
    repositories: set[str] = set()
    for raw in raw_apps:
        if not isinstance(raw, dict):
            raise CatalogError("Catalog app must be an object")
        app = dict(raw)
        app_id = str(app.get("id") or "").strip()
        repository = str(app.get("repository") or "").strip().strip("/")
        kind = str(app.get("kind") or "home_assistant_app").strip()
        category = str(app.get("category") or ("addon" if kind == "addon" else "app")).strip()
        default_runtime = {
            "home_assistant_app": "home_assistant",
            "addon": "joulina_addon",
            "browser_extension": "browser_extension",
        }.get(kind, kind)
        runtime = str(app.get("runtime") or default_runtime).strip()
        if not ID_PATTERN.fullmatch(app_id) or app_id in app_ids:
            raise CatalogError("Catalog app IDs must be unique lowercase identifiers")
        if not REPOSITORY_PATTERN.fullmatch(repository) or repository in repositories:
            raise CatalogError("Catalog repositories must be unique owner/repository names")
        if kind not in {"home_assistant_app", "addon", "browser_extension"}:
            raise CatalogError(f"Unsupported app kind for {app_id}")
        if category not in {"app", "addon"}:
            raise CatalogError(f"Unsupported app category for {app_id}")
        if runtime not in {
            "home_assistant",
            "home_assistant_addon",
            "joulina_core",
            "joulina_addon",
            "browser_extension",
        }:
            raise CatalogError(f"Unsupported app runtime for {app_id}")
        name = str(app.get("name") or "").strip()
        if not name:
            raise CatalogError(f"Catalog app {app_id} has no name")
        contract = app.get("joulina") or {}
        if not isinstance(contract, dict):
            raise CatalogError(f"Catalog contract for {app_id} must be an object")
        for field in ("install_url", "release_url"):
            value = app.get(field)
            if value is not None and not str(value).startswith("https://"):
                raise CatalogError(f"Catalog {field} for {app_id} must use HTTPS")
        dependencies = app.get("dependencies", [])
        if not isinstance(dependencies, list) or any(
            not isinstance(item, str) for item in dependencies
        ):
            raise CatalogError(f"Catalog dependencies for {app_id} must be strings")
        app["id"] = app_id
        app["repository"] = repository
        app["kind"] = kind
        app["category"] = category
        app["runtime"] = runtime
        app["name"] = name
        app["dependencies"] = dependencies
        app["joulina"] = contract
        apps.append(app)
        app_ids.add(app_id)
        repositories.add(repository)
    return version, apps


def decode_catalog_response(data: Any) -> dict[str, Any]:
    """Decode a GitHub Contents API response for the catalog file."""
    if not isinstance(data, dict) or data.get("type") != "file":
        raise CatalogError("GitHub catalog response is not a file")
    encoded = str(data.get("content") or "").replace("\n", "")
    if data.get("encoding") != "base64" or not encoded:
        raise CatalogError("GitHub catalog response is not base64 content")
    try:
        payload = base64.b64decode(encoded, validate=True).decode("utf-8-sig")
        decoded = json.loads(payload)
    except (binascii.Error, UnicodeDecodeError, ValueError) as err:
        raise CatalogError("GitHub catalog content is invalid") from err
    if not isinstance(decoded, dict):
        raise CatalogError("GitHub catalog JSON must be an object")
    return decoded


async def async_load_catalog(
    hass: HomeAssistant, token: str, *, force: bool = False
) -> tuple[str, list[dict[str, Any]], str | None]:
    """Load the private catalog through GitHub using the configured access key."""
    token = token.strip()
    if not token:
        return "", [], "Voeg eerst een GitHub-toegangssleutel toe"

    token_fingerprint = hashlib.sha256(token.encode()).hexdigest()
    cache = hass.data.get("joulina_app_store_catalog")
    now = time.monotonic()
    if (
        not force
        and isinstance(cache, dict)
        and cache.get("token_fingerprint") == token_fingerprint
        and now - float(cache.get("loaded_at", 0)) < CATALOG_CACHE_SECONDS
    ):
        return str(cache.get("version") or ""), list(cache.get("apps") or []), None

    session = async_get_clientsession(hass)
    response = await session.get(
        f"https://api.github.com/repos/{CATALOG_REPOSITORY}/contents/{CATALOG_PATH}",
        params={"ref": "main"},
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        timeout=ClientTimeout(total=10),
    )
    try:
        body = await response.json(content_type=None)
    except (UnicodeDecodeError, ValueError) as err:
        raise CatalogError("GitHub catalog response is not JSON") from err
    if response.status in (401, 403, 404):
        hass.data.pop("joulina_app_store_catalog", None)
        raise CatalogError("De GitHub-toegangssleutel kan de private catalogus niet lezen")
    if response.status != 200:
        raise CatalogError(f"Private catalogus is niet beschikbaar (HTTP {response.status})")

    version, apps = validate_catalog(decode_catalog_response(body))
    result = {
        "version": version,
        "apps": apps,
        "loaded_at": now,
        "token_fingerprint": token_fingerprint,
    }
    hass.data["joulina_app_store_catalog"] = result
    return version, apps, None
