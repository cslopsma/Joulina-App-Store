"""Tests for authenticated private catalog loading."""

from __future__ import annotations

import base64
import importlib.util
import json
from pathlib import Path

import pytest

CATALOG_PATH = (
    Path(__file__).parents[1] / "custom_components" / "joulina_app_store" / "catalog.py"
)
CATALOG_SPEC = importlib.util.spec_from_file_location("joulina_catalog_under_test", CATALOG_PATH)
assert CATALOG_SPEC and CATALOG_SPEC.loader
catalog = importlib.util.module_from_spec(CATALOG_SPEC)
CATALOG_SPEC.loader.exec_module(catalog)


def payload(apps: list[dict] | None = None) -> dict:
    """Build a valid catalog payload."""
    return {
        "schema_version": 1,
        "catalog_version": "1.0.0",
        "apps": apps
        or [
            {
                "id": "joulina_test",
                "name": "Test",
                "repository": "owner/private-test",
                "kind": "home_assistant_app",
                "joulina": {},
            }
        ],
    }


class FakeResponse:
    """Minimal GitHub API response."""

    def __init__(self, status: int, body: object) -> None:
        self.status = status
        self.body = body

    async def json(self, content_type=None):
        """Return the configured JSON body."""
        return self.body


class FakeSession:
    """Record authenticated GitHub catalog requests."""

    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.requests = []

    async def get(self, url: str, **kwargs):
        """Record and return the configured response."""
        self.requests.append((url, kwargs))
        return self.response


class FakeHass:
    """Minimal Home Assistant data container."""

    def __init__(self) -> None:
        self.data = {}


def github_contents(data: dict) -> dict:
    """Wrap catalog JSON like the GitHub Contents API."""
    return {
        "type": "file",
        "encoding": "base64",
        "content": base64.b64encode(json.dumps(data).encode()).decode(),
    }


def test_validate_catalog_accepts_browser_extension() -> None:
    """Browser extensions are first-class catalog apps."""
    version, apps = catalog.validate_catalog(
        payload(
            [
                {
                    "id": "joulina_helper",
                    "name": "Helper",
                    "repository": "owner/helper",
                    "kind": "browser_extension",
                    "install_url": "https://example.test/install",
                    "joulina": {},
                }
            ]
        )
    )
    assert version == "1.0.0"
    assert apps[0]["kind"] == "browser_extension"


def test_validate_catalog_separates_addon_category_from_browser_runtime() -> None:
    """A companion add-on can run in the browser without becoming a HA add-on."""
    _, apps = catalog.validate_catalog(
        payload(
            [
                {
                    "id": "joulina_bridge",
                    "name": "Bridge",
                    "repository": "owner/bridge",
                    "kind": "browser_extension",
                    "category": "addon",
                    "runtime": "browser_extension",
                    "joulina": {},
                }
            ]
        )
    )
    assert apps[0]["category"] == "addon"
    assert apps[0]["runtime"] == "browser_extension"


@pytest.mark.parametrize(
    "data",
    [
        {"schema_version": 2, "catalog_version": "1.0.0", "apps": []},
        payload([{"id": "bad-id", "name": "Bad", "repository": "owner/app"}]),
        payload(
            [
                {"id": "same", "name": "One", "repository": "owner/one"},
                {"id": "same", "name": "Two", "repository": "owner/two"},
            ]
        ),
        payload(
            [
                {
                    "id": "joulina_bad",
                    "name": "Bad URL",
                    "repository": "owner/app",
                    "install_url": "http://insecure.test",
                }
            ]
        ),
    ],
)
def test_validate_catalog_rejects_unsafe_data(data: dict) -> None:
    """Malformed or unsafe private catalog data is rejected."""
    with pytest.raises(catalog.CatalogError):
        catalog.validate_catalog(data)


@pytest.mark.asyncio
async def test_no_token_never_fetches_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    """A private catalog is not requested without Toegang credentials."""
    called = False

    def unexpected_session(_hass):
        nonlocal called
        called = True
        raise AssertionError("session must not be requested")

    monkeypatch.setattr(catalog, "async_get_clientsession", unexpected_session)
    version, apps, error = await catalog.async_load_catalog(FakeHass(), "")
    assert called is False
    assert version == ""
    assert apps == []
    assert "toegangssleutel" in error.lower()


@pytest.mark.asyncio
async def test_catalog_fetch_uses_bearer_access_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """The configured Toegang key authenticates the private Contents API request."""
    session = FakeSession(FakeResponse(200, github_contents(payload())))
    monkeypatch.setattr(catalog, "async_get_clientsession", lambda _hass: session)

    version, apps, error = await catalog.async_load_catalog(
        FakeHass(), "read-only-key"
    )

    assert error is None
    assert version == "1.0.0"
    assert [app["id"] for app in apps] == ["joulina_test"]
    assert session.requests[0][0].startswith("https://api.github.com/repos/")
    assert session.requests[0][1]["headers"]["Authorization"] == "Bearer read-only-key"
    assert "read-only-key" not in str(apps)


@pytest.mark.asyncio
async def test_catalog_rejects_unauthorized_access(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invalid or insufficient keys expose no official catalog apps."""
    session = FakeSession(FakeResponse(404, {"message": "Not Found"}))
    monkeypatch.setattr(catalog, "async_get_clientsession", lambda _hass: session)

    with pytest.raises(catalog.CatalogError, match="private catalogus niet lezen"):
        await catalog.async_load_catalog(FakeHass(), "wrong-key")
