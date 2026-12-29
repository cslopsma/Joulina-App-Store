"""Security tests for the public Joulina App Store."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import pytest

COMPONENT_PATH = Path(__file__).parents[1] / "custom_components" / "joulina_app_store"
PACKAGE_NAME = "joulina_app_store_under_test"
PACKAGE_SPEC = importlib.util.spec_from_file_location(
    PACKAGE_NAME, COMPONENT_PATH / "__init__.py", submodule_search_locations=[]
)
assert PACKAGE_SPEC and PACKAGE_SPEC.loader
PACKAGE_MODULE = importlib.util.module_from_spec(PACKAGE_SPEC)
sys.modules[PACKAGE_NAME] = PACKAGE_MODULE

CONTRACTS_SPEC = importlib.util.spec_from_file_location(
    f"{PACKAGE_NAME}.contracts", COMPONENT_PATH / "contracts.py"
)
assert CONTRACTS_SPEC and CONTRACTS_SPEC.loader
CONTRACTS_MODULE = importlib.util.module_from_spec(CONTRACTS_SPEC)
sys.modules[CONTRACTS_SPEC.name] = CONTRACTS_MODULE
CONTRACTS_SPEC.loader.exec_module(CONTRACTS_MODULE)

STORE_SPEC = importlib.util.spec_from_file_location(
    f"{PACKAGE_NAME}.store", COMPONENT_PATH / "store.py"
)
assert STORE_SPEC and STORE_SPEC.loader
STORE_MODULE = importlib.util.module_from_spec(STORE_SPEC)
sys.modules[STORE_SPEC.name] = STORE_MODULE
STORE_SPEC.loader.exec_module(STORE_MODULE)
JoulinaAppStore = STORE_MODULE.JoulinaAppStore
RepositoryAccessError = STORE_MODULE.RepositoryAccessError
UpdateError = STORE_MODULE.UpdateError
archive_requires_restart = STORE_MODULE.archive_requires_restart
expected_checksum = STORE_MODULE.expected_checksum
parse_release = STORE_MODULE.parse_release
verify_archive = STORE_MODULE.verify_archive

REPOSITORY = "owner/private-repo"


def test_capability_dispatch_stays_opaque_and_reload_stays_in_install_path() -> None:
    source = (COMPONENT_PATH / "__init__.py").read_text(encoding="utf-8")
    capability_start = source.index("async def _call_capability")
    capability_body = source[
        capability_start:source.index("async def _save_capability_grants", capability_start)
    ]
    install_body = source[source.index("async def _install_connection"):source.index("async def _call_runtime_module", source.index("async def _install_connection"))]

    assert "installed_consumer" not in capability_body
    assert "_loaded_legacy_version" not in capability_body
    assert "_live_activate_legacy_integration" not in capability_body
    assert "if result.core_runtime:" in install_body
    assert "\n        else:\n            try:\n                auto_configured = await _live_activate_legacy_integration" in install_body
    assert "_live_activate_legacy_integration" in install_body


def test_core_refreshes_legacy_product_frontend_after_live_reload() -> None:
    source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "joulina_app_store"
        / "__init__.py"
    ).read_text(encoding="utf-8")

    assert 'if auto_configured and hass.services.has_service(result.domain, "reload_frontend")' in source
    assert '"reload_frontend"' in source
    assert 'return_response=True' in source


def test_store_aggregates_app_diagnostic_files() -> None:
    source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "joulina_app_store"
        / "__init__.py"
    ).read_text(encoding="utf-8")

    assert '"app-diagnostics"' in source
    assert 'app_diagnostics_dir.rglob("*.json")' in source
    assert 'inferred_owner' in source
    assert 'status.get("logs", status.get("diagnostics", []))' in source
    assert 'record.get("source") or f"{owner}.{module_id}"' in source
    assert 'record.get("owner") or owner' in source


def test_store_exposes_safe_logs_view() -> None:
    """Core exposes module/app logs without requiring product-owned UI duplication."""
    root = Path(__file__).parents[1] / "custom_components" / "joulina_app_store"
    app_js = (root / "www" / "app.js").read_text(encoding="utf-8")
    init_py = (root / "__init__.py").read_text(encoding="utf-8")

    assert 'data-view="logs"' in app_js
    assert 'renderLogs()' in app_js
    assert 'get_logs' in app_js
    assert 'copy-logs' in app_js
    assert 'export-all-logs' in app_js
    assert 'joulina-diagnostics/v1' in app_js
    assert 'filters_applied: false' in app_js
    assert 'async def _get_logs' in init_py
    assert 'call_runtime_module_request' in init_py
    assert 'import time' in init_py


def test_log_export_redacts_secret_fields() -> None:
    """Core log aggregation removes secret-bearing fields before UI export."""
    source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "joulina_app_store"
        / "__init__.py"
    ).read_text(encoding="utf-8")

    assert 'def _safe_log_record' in source
    assert '"token"' in source
    assert '"pairing_id"' in source
    assert '"authorization"' in source
    assert '"[redacted]"' in source


def test_data_permissions_have_dedicated_page_and_stable_scroll() -> None:
    app_root = Path(__file__).parents[1] / "custom_components" / "joulina_app_store" / "www"
    app_js = (app_root / "app.js").read_text(encoding="utf-8")
    shell_js = (app_root / "product-shell.js").read_text(encoding="utf-8")

    assert 'data-view="permissions"' in app_js
    assert 'renderPermissions()' in app_js
    assert 'this.view === "permissions"' in app_js
    assert '.joulina-content { width:min(1120px,100%); min-width:0; min-height:0;' in shell_js
    assert 'overflow:auto; overscroll-behavior:contain; scrollbar-gutter:stable' in shell_js
    assert '.joulina-workspace { min-width:0; min-height:0; display:grid;' in shell_js
    assert ':host { display:block; width:100%; height:100dvh; min-height:100dvh;' in shell_js
    assert '.joulina-shell { display:grid; grid-template-columns:240px minmax(0,1fr); height:100dvh; min-height:100dvh;' in shell_js
    assert '.joulina-rail { position:sticky; top:0; height:100%; min-height:0;' in shell_js
    assert 'calc(100dvh - 64px)' not in shell_js


def test_shared_shell_keeps_navigation_reachable_on_phones() -> None:
    """Every product gets its phone menu from the shell, never a hidden navigation."""
    shell_js = (
        Path(__file__).parents[1]
        / "custom_components"
        / "joulina_app_store"
        / "www"
        / "product-shell.js"
    ).read_text(encoding="utf-8")
    narrow = shell_js[shell_js.index("@media(max-width:900px)") : shell_js.index("export function joulinaProductShell")]

    assert not [
        line
        for line in narrow.splitlines()
        if ".joulina-product-nav" in line and "display:none" in line
    ]
    assert ".joulina-shell.menu-open .joulina-rail { visibility:visible;" in narrow
    assert "data-joulina-menu-open" in shell_js
    assert '"hass-toggle-menu"' in shell_js
    # Products render their page again at any time; the open menu must survive that.
    assert "if (host._joulinaMenuOpen) {" in shell_js


def test_store_exposes_action_errors_and_refresh_state() -> None:
    """Update and refresh actions cannot silently fail in the shared shell."""
    app_js = (
        Path(__file__).parents[1]
        / "custom_components"
        / "joulina_app_store"
        / "www"
        / "app.js"
    ).read_text(encoding="utf-8")

    assert "Actie niet voltooid." in app_js
    assert 'this._refreshing = true' in app_js
    assert "Catalogus controleren" in app_js
    assert "Bijgewerkt naar" in app_js


def test_catalog_request_has_bounded_timeout() -> None:
    catalog_source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "joulina_app_store"
        / "catalog.py"
    ).read_text(encoding="utf-8")

    assert "ClientTimeout(total=10)" in catalog_source


def test_local_inventory_does_not_require_catalog_or_key(tmp_path) -> None:
    """Installed apps remain visible without catalog metadata or internet."""
    core = tmp_path / "custom_components" / "joulina_app_store"
    core.mkdir(parents=True)
    (core / "manifest.json").write_text(
        json.dumps({"domain": "joulina_app_store", "version": "9.9.9"}),
        encoding="utf-8",
    )
    package = tmp_path / ".joulina_core" / "apps" / "joulina_demo"
    package.mkdir(parents=True)
    (package / "manifest.json").write_text(
        json.dumps(
            {
                "domain": "joulina_demo",
                "name": "Demo",
                "version": "1.2.3",
                "joulina": {
                    "runtime": "joulina_addon",
                    "panel": {"path": "demo", "asset": "demo.js"},
                },
            }
        ),
        encoding="utf-8",
    )

    apps = STORE_MODULE.local_installed_apps_sync(FakeHass(tmp_path))

    assert apps == [
        {
            **apps[0],
            "id": "joulina_demo",
            "name": "Demo",
            "category": "addon",
            "installed": True,
            "installed_version": "1.2.3",
            "launch_path": "/demo",
            "local_only": True,
            "repository_access": "local",
        }
    ]


def test_core_versions_are_synchronized() -> None:
    """Keep the add-on and both integration copies on one Core version."""
    root = Path(__file__).parents[1]
    component = root / "custom_components" / "joulina_app_store"
    bootstrap = root / "joulina_apps" / "rootfs" / "bootstrap" / "joulina_app_store"
    config = (root / "joulina_apps" / "config.yaml").read_text(encoding="utf-8")
    versions = {
        json.loads((component / "manifest.json").read_text(encoding="utf-8"))["version"],
        json.loads((bootstrap / "manifest.json").read_text(encoding="utf-8"))["version"],
        re.search(
            r'^VERSION = "([^"]+)"$',
            (component / "const.py").read_text(),
            re.MULTILINE,
        ).group(1),
        re.search(
            r'^VERSION = "([^"]+)"$',
            (bootstrap / "const.py").read_text(),
            re.MULTILINE,
        ).group(1),
        re.search(r'^version: "([^"]+)"$', config, re.MULTILINE).group(1),
    }
    assert len(versions) == 1

def test_archive_restart_classification_allows_hot_module_updates(tmp_path) -> None:
    """Module, frontend, and release-version updates do not reload HA adapters."""
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "manifest.json").write_text(
        '{"domain":"joulina_test","version":"1.0.0","requirements":[]}',
        encoding="utf-8",
    )
    (new / "manifest.json").write_text(
        '{"domain":"joulina_test","version":"1.1.0","requirements":[]}',
        encoding="utf-8",
    )
    (old / "const.py").write_text('VERSION = "1.0.0"\n', encoding="utf-8")
    (new / "const.py").write_text('VERSION = "1.1.0"\n', encoding="utf-8")
    (old / "joulina_modules").mkdir()
    (new / "joulina_modules").mkdir()
    (old / "joulina_modules" / "engine.py").write_text("VALUE = 1\n", encoding="utf-8")
    (new / "joulina_modules" / "engine.py").write_text("VALUE = 2\n", encoding="utf-8")
    (old / "www").mkdir()
    (new / "www").mkdir()
    (old / "www" / "app.js").write_text("const v = 1;\n", encoding="utf-8")
    (new / "www" / "app.js").write_text("const v = 2;\n", encoding="utf-8")

    assert archive_requires_restart(old, new) is False


def test_archive_restart_classification_blocks_adapter_changes(tmp_path) -> None:
    """Loaded adapter or HA dependency changes still require one restart."""
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    for root in (old, new):
        (root / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
        (root / "manifest.json").write_text(
            '{"domain":"joulina_test","version":"1.0.0","requirements":[]}',
            encoding="utf-8",
        )
    (new / "__init__.py").write_text("VALUE = 2\n", encoding="utf-8")

    assert archive_requires_restart(old, new) is True
    (new / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
    (new / "manifest.json").write_text(
        '{"domain":"joulina_test","version":"1.0.0","requirements":["demo==1.0"]}',
        encoding="utf-8",
    )
    assert archive_requires_restart(old, new) is True
    assert archive_requires_restart(tmp_path / "missing", new) is True

class FakeConfig:
    """Minimal Home Assistant config path helper."""

    def __init__(self, root) -> None:
        """Store the temporary config root."""
        self.root = root

    def path(self, *parts: str) -> str:
        """Build a path below the temporary config root."""
        return str(self.root.joinpath(*parts))


class FakeHass:
    """Minimal Home Assistant instance for local installer tests."""

    def __init__(self, config_root) -> None:
        """Attach the fake config."""
        self.config = FakeConfig(config_root)


def release(assets: list[dict] | None = None) -> dict:
    """Build representative GitHub release metadata."""
    if assets is None:
        assets = [
            {
                "name": "joulina-tracking.zip",
                "url": "https://api.github.com/repos/owner/private-repo/releases/assets/1",
            },
            {
                "name": "SHA256SUMS",
                "url": "https://api.github.com/repos/owner/private-repo/releases/assets/2",
            },
        ]
    return {
        "tag_name": "v0.3.16",
        "html_url": "https://github.com/owner/private-repo/releases/tag/v0.3.16",
        "body": "## Changes\n- Show release notes before updating.",
        "assets": assets,
    }


def archive_bytes(entries: dict[str, bytes]) -> bytes:
    """Create an in-memory component archive."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


class FakeGitHubResponse:
    """Minimal async GitHub response context manager."""

    def __init__(self, status: int, body: dict | None = None) -> None:
        self.status = status
        self.body = body or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def json(self):
        return self.body

    async def read(self):
        return self.body

    async def text(self):
        return self.body.decode() if isinstance(self.body, bytes) else str(self.body)

    @property
    def headers(self):
        length = len(self.body) if isinstance(self.body, (bytes, str)) else 0
        return {"Content-Length": str(length)}


class FakeGitHubSession:
    """Return configured responses for release and repository probes."""

    def __init__(self, release_status: int, repository_status: int) -> None:
        self.release_status = release_status
        self.repository_status = repository_status

    def get(self, url: str, **_kwargs):
        status = self.release_status if url.endswith("/releases/latest") else self.repository_status
        return FakeGitHubResponse(status)


def test_core_is_supervisor_addon_with_visible_changelog() -> None:
    root = Path(__file__).parents[1]
    config = (root / "joulina_apps" / "config.yaml").read_text(encoding="utf-8")
    changelog = (root / "joulina_apps" / "CHANGELOG.md").read_text(encoding="utf-8")
    version = re.search(r'^version:\s*["\']([^"\']+)', config, flags=re.MULTILINE)

    assert version is not None
    assert f"## {version.group(1)}" in changelog
    assert not (root / "hacs.json").exists()
    assert "Home Assistant Apps/Supervisor container add-on" in (root / "README.md").read_text(encoding="utf-8")


def test_release_changelog_exporter_uses_exact_version_section() -> None:
    spec = importlib.util.spec_from_file_location(
        "release_notes_under_test",
        Path(__file__).parents[1] / "scripts" / "export_release_notes.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    notes = module.release_notes("v1.7.61")
    assert "Forward safe pairing token hash prefixes" in notes
    assert "1.7.60" not in notes


def test_pairing_view_uses_home_assistant_cors_and_replay() -> None:
    source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "joulina_app_store"
        / "__init__.py"
    ).read_text(encoding="utf-8")
    pair_view = source[source.index("class JoulinaRuntimePairView"):source.index("class JoulinaCoreUiView")]

    assert "cors_allowed = True" in pair_view
    assert "Access-Control-Allow-Origin" not in pair_view
    assert '"plugin_sync": "plugin_sync"' in pair_view
    assert 'operation == "plugin_sync"' in pair_view
    assert "except (ClientError, TimeoutError):" in pair_view
    assert 'if not runtime_payload["correlation_id"]' in pair_view
    assert 'headers={"Cache-Control": "no-store"}' in pair_view


def test_release_changelog_is_visible_in_update_flows() -> None:
    root = Path(__file__).parents[1] / "custom_components" / "joulina_app_store"
    init_py = (root / "__init__.py").read_text(encoding="utf-8")
    app_js = (root / "www" / "app.js").read_text(encoding="utf-8")

    assert '"release_summary": release_summary' in init_py
    assert "releaseSummary: app.release_summary" in app_js
    assert "Wijzigingen in deze versie" in app_js


@pytest.mark.asyncio
async def test_download_verified_release_checks_checksum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Browser add-on downloads require a valid release checksum and ZIP."""
    payload = archive_bytes({"manifest.json": b'{"name":"Bridge"}'})
    checksums = f"{hashlib.sha256(payload).hexdigest()}  bridge.zip"
    responses = {
        "checksum": FakeGitHubResponse(200, checksums),
        "zip": FakeGitHubResponse(200, payload),
    }

    class AssetSession:
        def get(self, url: str, **_kwargs):
            return responses["checksum"] if url.endswith("/checksum") else responses["zip"]

    monkeypatch.setattr(
        "homeassistant.helpers.aiohttp_client.async_get_clientsession",
        lambda _hass: AssetSession(),
    )
    release_info = STORE_MODULE.ReleaseInfo(
        version="1.0.1",
        tag="v1.0.1",
        release_url="https://github.com/owner/private-repo/releases/tag/v1.0.1",
        zip_url="https://api.github.com/repos/owner/private-repo/releases/assets/zip",
        checksum_url="https://api.github.com/repos/owner/private-repo/releases/assets/checksum",
        asset_name="bridge.zip",
    )

    filename, downloaded = await JoulinaAppStore(
        object(), REPOSITORY, "key"
    ).download_verified_release(release_info)

    assert filename == "bridge.zip"
    assert downloaded == payload


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("repository_status", "expected_error"),
    [(404, RepositoryAccessError), (200, UpdateError)],
)
async def test_latest_release_classifies_private_repository_404(
    monkeypatch: pytest.MonkeyPatch, repository_status: int, expected_error: type[UpdateError]
) -> None:
    """A private 404 reports denied access, while an accessible repo can lack releases."""
    session = FakeGitHubSession(404, repository_status)
    monkeypatch.setattr(
        "homeassistant.helpers.aiohttp_client.async_get_clientsession",
        lambda _hass: session,
    )

    with pytest.raises(expected_error):
        await JoulinaAppStore(object(), REPOSITORY, "key").latest_release()


def test_parse_release_accepts_only_matching_github_assets() -> None:
    """A release must belong to the configured private repository."""
    parsed = parse_release(release(), REPOSITORY)
    assert parsed.version == "0.3.16"
    assert parsed.release_summary == "## Changes\n- Show release notes before updating."

    hostile = release()
    hostile["assets"][0]["url"] = (
        "https://api.github.com/repos/other/private-repo/releases/assets/1"
    )
    with pytest.raises(UpdateError, match="configured repository"):
        parse_release(hostile, REPOSITORY)


def test_parse_release_prefers_stable_repository_zip() -> None:
    """A versioned duplicate ZIP does not invalidate the stable release asset."""
    data = release(
        [
            {
                "name": "private-repo.zip",
                "url": "https://api.github.com/repos/owner/private-repo/releases/assets/1",
            },
            {
                "name": "Private-Repo-v0.3.16.zip",
                "url": "https://api.github.com/repos/owner/private-repo/releases/assets/2",
            },
            {
                "name": "SHA256SUMS",
                "url": "https://api.github.com/repos/owner/private-repo/releases/assets/3",
            },
        ]
    )

    parsed = parse_release(data, REPOSITORY)

    assert parsed.asset_name == "private-repo.zip"
    assert parsed.zip_url.endswith("/assets/1")


def test_expected_checksum_accepts_normal_sha256sum_format() -> None:
    """The checksum parser supports standard SHA-256 output."""
    digest = "a" * 64
    assert (
        expected_checksum(f"{digest}  custom-joulina-app.zip\n", "custom-joulina-app.zip")
        == digest
    )


def test_verify_archive_rejects_checksum_mismatch() -> None:
    """A changed release archive cannot be installed."""
    payload = archive_bytes({"manifest.json": b"{}", "__init__.py": b""})
    with pytest.raises(UpdateError, match="checksum mismatch"):
        verify_archive(
            payload, f"{'0' * 64}  custom-joulina-app.zip", "custom-joulina-app.zip"
        )


@pytest.mark.parametrize("runtime", ["joulina_core", "joulina_addon"])
def test_core_runtime_package_installs_without_ha_adapter(tmp_path, runtime: str) -> None:
    """Pure Core apps and add-ons have no HA package or restart requirement."""
    payload = archive_bytes(
        {
            "manifest.json": json.dumps(
                {
                    "domain": "joulina_example",
                    "name": "Example",
                    "version": "1.0.0",
                    "joulina": {
                        "runtime": runtime,
                        "modules": [
                            {
                                "id": "engine",
                                "version": "1.0.0",
                                "entrypoint": "joulina_modules/engine/main.py",
                            }
                        ],
                    },
                }
            ).encode(),
            "joulina_modules/engine/main.py": b"print('ready')\n",
        }
    )
    asset_name = "custom-joulina-app.zip"
    checksums = f"{hashlib.sha256(payload).hexdigest()}  {asset_name}"
    archive = verify_archive(payload, checksums, asset_name)
    store = JoulinaAppStore(FakeHass(tmp_path), REPOSITORY, "key")

    result = store._install_archive(archive, "1.0.0")

    assert result.domain == "joulina_example"
    assert result.core_runtime is True
    assert result.restart_required is False
    assert (
        tmp_path
        / ".joulina_core"
        / "apps"
        / "joulina_example"
        / "manifest.json"
    ).is_file()
    assert not (tmp_path / "custom_components" / "joulina_example").exists()


def test_core_contains_no_product_specific_logic() -> None:
    """Products describe themselves; naming one here would force Core updates."""
    for path in COMPONENT_PATH.rglob("*"):
        if path.suffix in {".py", ".js"}:
            source = path.read_text(encoding="utf-8").lower()
            for product in ("joulina_tracking", "joulina-tracking", "google_auth", "browser_bridge"):
                assert product not in source, f"{path.name} names {product}"


def test_products_declare_their_own_launch_path() -> None:
    launch_path = STORE_MODULE.declared_launch_path
    assert launch_path({"joulina": {"launch_path": "/demo", "panel": {"path": "x"}}}) == "/demo"
    assert launch_path({"joulina": {"panel": {"path": "demo-panel"}}}) == "/demo-panel"
    assert launch_path({"domain": "joulina_demo"}) == ""


def test_rollback_order_follows_creation_time_not_version_text(tmp_path) -> None:
    names = [
        "0.3.99-20261229-123300-000001",
        "0.3.112-20261229-161900-000001",
        "legacy-ha-adapter",
        "rollback-0.3.112-20261229-161900-000001",
    ]
    for name in names:
        (tmp_path / name).mkdir()
        (tmp_path / name / "manifest.json").write_text("{}", encoding="utf-8")

    assert STORE_MODULE.backups_oldest_first(tmp_path) == [names[2], names[0], names[1]]


def test_failed_swap_keeps_the_installed_version(tmp_path, monkeypatch) -> None:
    component = tmp_path / "joulina_demo"
    source = tmp_path / "source"
    for root, version in ((component, "old"), (source, "new")):
        root.mkdir()
        (root / "version").write_text(version, encoding="utf-8")
    rename = Path.rename

    def fail_new(self, target):
        if self.name.endswith(".new"):
            raise OSError("disk failure")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_new)
    with pytest.raises(OSError, match="disk failure"):
        STORE_MODULE.replace_component(component, source)
    assert (component / "version").read_text(encoding="utf-8") == "old"

    monkeypatch.setattr(Path, "rename", rename)
    STORE_MODULE.replace_component(component, source)
    assert (component / "version").read_text(encoding="utf-8") == "new"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["joulina_demo", "source"]


def test_verify_archive_rejects_unsafe_paths() -> None:
    """ZIP traversal paths are rejected before extraction."""
    payload = archive_bytes(
        {"manifest.json": b"{}", "__init__.py": b"", "../escape": b"x"}
    )
    digest = hashlib.sha256(payload).hexdigest()
    with pytest.raises(UpdateError, match="unsafe path"):
        verify_archive(payload, f"{digest}  custom-joulina-app.zip", "custom-joulina-app.zip")


def test_install_archive_rejects_invalid_joulina_contract(tmp_path) -> None:
    """Malformed capability metadata cannot enter the installed contract registry."""
    payload = archive_bytes(
        {
            "manifest.json": (
                b'{"domain":"joulina_test","name":"Test","version":"1.0.0",'
                b'"joulina":{"provides":[{}]}}'
            ),
            "__init__.py": b"",
        }
    )
    asset_name = "joulina-test.zip"
    checksum = f"{hashlib.sha256(payload).hexdigest()}  {asset_name}"
    store = JoulinaAppStore(FakeHass(tmp_path), REPOSITORY, "token")

    with pytest.raises(UpdateError, match="Invalid Joulina contract"):
        store._install_archive(
            verify_archive(payload, checksum, asset_name), "1.0.0"
        )


def test_install_archive_rejects_missing_core_module(tmp_path) -> None:
    """A declared Core runtime module must be present in the verified archive."""
    payload = archive_bytes(
        {
            "manifest.json": (
                b'{"domain":"joulina_test","name":"Test","version":"1.0.0",'
                b'"joulina":{"modules":[{"id":"engine",'
                b'"entrypoint":"joulina_modules/engine/main.py"}]}}'
            ),
            "__init__.py": b"",
        }
    )
    asset_name = "joulina-test.zip"
    checksum = f"{hashlib.sha256(payload).hexdigest()}  {asset_name}"
    store = JoulinaAppStore(FakeHass(tmp_path), REPOSITORY, "token")

    with pytest.raises(UpdateError, match="entrypoint is missing"):
        store._install_archive(
            verify_archive(payload, checksum, asset_name), "1.0.0"
        )


def test_install_archive_creates_deleted_component_without_backup(tmp_path) -> None:
    """A first install succeeds when the target component directory is absent."""
    payload = archive_bytes(
        {
            "manifest.json": (
                b'{"domain":"joulina_tracking","name":"Joulina-Tracking",'
                b'"version":"0.3.16","joulina":{"provides":['
                b'{"capability":"presence","version":"1.0.0",'
                b'"permissions":["presence.read"]}]}}'
            ),
            "__init__.py": b"DOMAIN = 'joulina_tracking'",
        }
    )
    asset_name = "joulina-tracking.zip"
    checksum = f"{hashlib.sha256(payload).hexdigest()}  {asset_name}"
    archive = verify_archive(payload, checksum, asset_name)
    store = JoulinaAppStore(FakeHass(tmp_path), REPOSITORY, "token")

    result = store._install_archive(archive, "0.3.16")

    component = tmp_path / "custom_components" / "joulina_tracking"
    assert result.backup_path is None
    assert result.domain == "joulina_tracking"
    assert result.name == "Joulina-Tracking"
    assert result.launch_path == "/tracking"
    assert result.contract["provides"][0]["capability"] == "presence"
    assert (component / "manifest.json").is_file()
    assert not list((tmp_path / "custom_components").glob(".joulina_install_*"))
