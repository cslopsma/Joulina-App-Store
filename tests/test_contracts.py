"""Tests for Joulina capability contracts and dependency resolution."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

CONTRACTS_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "joulina_app_store"
    / "contracts.py"
)
CONTRACTS_SPEC = importlib.util.spec_from_file_location(
    "joulina_contracts_under_test", CONTRACTS_PATH
)
assert CONTRACTS_SPEC and CONTRACTS_SPEC.loader
CONTRACTS_MODULE = importlib.util.module_from_spec(CONTRACTS_SPEC)
sys.modules[CONTRACTS_SPEC.name] = CONTRACTS_MODULE
CONTRACTS_SPEC.loader.exec_module(CONTRACTS_MODULE)

ContractError = CONTRACTS_MODULE.ContractError
parse_app_contract = CONTRACTS_MODULE.parse_app_contract
resolve_dependencies = CONTRACTS_MODULE.resolve_dependencies


def test_resolver_orders_provider_before_consumer() -> None:
    tracking = parse_app_contract(
        "joulina_tracking",
        {
            "version": "1.0.0",
            "provides": [
                {
                    "capability": "presence",
                    "version": "1.0.0",
                    "permissions": ["presence.read"],
                }
            ],
        },
    )
    climate = parse_app_contract(
        "joulina_climate",
        {
            "version": "1.0.0",
            "requires": [
                {
                    "capability": "presence",
                    "version": "1.0.0",
                    "permissions": ["presence.read"],
                }
            ],
        },
    )

    result = resolve_dependencies(
        "joulina_climate",
        {tracking.app_id: tracking, climate.app_id: climate},
        grants={"presence.read"},
    )

    assert result.order == ["joulina_tracking", "joulina_climate"]
    assert result.providers["presence"].app_id == "joulina_tracking"
    assert result.blocked_permissions == []


def test_resolver_reports_blocked_privacy_permission() -> None:
    provider = parse_app_contract(
        "provider",
        {"provides": [{"capability": "occupancy", "permissions": ["area.read"]}]},
    )
    consumer = parse_app_contract(
        "consumer",
        {"requires": [{"capability": "occupancy", "permissions": ["area.read"]}]},
    )

    result = resolve_dependencies(
        "consumer", {"provider": provider, "consumer": consumer}
    )

    assert result.blocked_permissions == [
        {
            "app_id": "consumer",
            "provider_id": "provider",
            "capability": "occupancy",
            "permissions": ["area.read"],
            "grants": ["consumer:provider:occupancy:area.read"],
        }
    ]


def test_resolver_detects_provider_cycles() -> None:
    first = parse_app_contract(
        "first", {"requires": [{"capability": "second"}], "provides": [{"capability": "first"}]}
    )
    second = parse_app_contract(
        "second", {"requires": [{"capability": "first"}], "provides": [{"capability": "second"}]}
    )

    with pytest.raises(ContractError, match="Circular"):
        resolve_dependencies("first", {"first": first, "second": second})


def test_contract_rejects_invalid_service_endpoint() -> None:
    with pytest.raises(ContractError, match="domain.service"):
        parse_app_contract(
            "app",
            {
                "provides": [
                    {
                        "capability": "presence",
                        "services": ["get_presence"],
                    }
                ]
            },
        )


def test_contract_parses_runtime_module() -> None:
    contract = parse_app_contract(
        "joulina_tracking",
        {
            "version": "1.0.0",
            "modules": [
                {
                    "id": "position_engine",
                    "version": "1.2.0",
                    "entrypoint": "modules/position_engine.py",
                    "requirements": "requirements.txt",
                }
            ],
        },
    )

    assert contract.modules[0].owner == "joulina_tracking"
    assert contract.modules[0].entrypoint == "modules/position_engine.py"


def test_contract_rejects_unsafe_runtime_module_entrypoint() -> None:
    with pytest.raises(ContractError, match="safe relative Python path"):
        parse_app_contract(
            "app",
            {"modules": [{"id": "engine", "entrypoint": "../engine.py"}]},
        )


def test_contract_rejects_duplicate_runtime_module() -> None:
    with pytest.raises(ContractError, match="runtime module more than once"):
        parse_app_contract(
            "app",
            {
                "modules": [
                    {"id": "engine", "entrypoint": "engine.py"},
                    {"id": "engine", "entrypoint": "other.py"},
                ]
            },
        )


def test_contract_rejects_duplicate_provider() -> None:
    with pytest.raises(ContractError, match="more than once"):
        parse_app_contract(
            "app",
            {
                "provides": [
                    {"capability": "presence"},
                    {"capability": "presence"},
                ]
            },
        )


def test_resolver_does_not_install_available_optional_provider() -> None:
    provider = parse_app_contract(
        "provider",
        {"provides": [{"capability": "weather", "version": "1.0.0"}]},
    )
    consumer = parse_app_contract(
        "consumer",
        {
            "requires": [
                {
                    "capability": "weather",
                    "version": "1.0.0",
                    "optional": True,
                }
            ]
        },
    )

    result = resolve_dependencies(
        "consumer", {"consumer": consumer, "provider": provider}
    )

    assert result.order == ["consumer"]
    assert result.providers["weather"].app_id == "provider"


def test_resolver_allows_missing_optional_capability() -> None:
    app = parse_app_contract(
        "app",
        {"requires": [{"capability": "weather", "optional": True}]},
    )

    result = resolve_dependencies("app", {"app": app})

    assert result.order == ["app"]
    assert result.missing_optional[0].capability == "weather"


def test_resolver_does_not_block_optional_capability_permissions() -> None:
    provider = parse_app_contract(
        "provider",
        {
            "provides": [
                {
                    "capability": "browser_bridge",
                    "permissions": ["browser.session.request"],
                }
            ]
        },
    )
    consumer = parse_app_contract(
        "consumer",
        {
            "requires": [
                {
                    "capability": "browser_bridge",
                    "optional": True,
                    "permissions": ["browser.session.request"],
                }
            ]
        },
    )

    result = resolve_dependencies(
        "consumer", {"consumer": consumer, "provider": provider}
    )

    assert result.blocked_permissions == []
    assert result.order == ["consumer"]


@pytest.mark.parametrize("version", ["1.0.0", "1.4.8"])
def test_resolver_supports_compatible_major_range(version) -> None:
    provider = parse_app_contract(
        "provider", {"provides": [{"capability": "presence", "version": version}]}
    )
    consumer = parse_app_contract(
        "consumer", {"requires": [{"capability": "presence", "version": "^1.0.0"}]}
    )

    assert resolve_dependencies(
        "consumer", {"provider": provider, "consumer": consumer}
    ).order == ["provider", "consumer"]


def test_resolver_rejects_incompatible_major_range() -> None:
    provider = parse_app_contract(
        "provider", {"provides": [{"capability": "presence", "version": "2.0.0"}]}
    )
    consumer = parse_app_contract(
        "consumer", {"requires": [{"capability": "presence", "version": "^1.0.0"}]}
    )

    with pytest.raises(ContractError, match="No provider"):
        resolve_dependencies("consumer", {"provider": provider, "consumer": consumer})


@pytest.mark.parametrize("requirement", [">=1.2.0 <2.0.0", "1.4.x", "1.*"])
def test_resolver_supports_compound_and_wildcard_ranges(requirement) -> None:
    provider = parse_app_contract(
        "provider", {"provides": [{"capability": "presence", "version": "1.4.2"}]}
    )
    consumer = parse_app_contract(
        "consumer", {"requires": [{"capability": "presence", "version": requirement}]}
    )

    assert resolve_dependencies(
        "consumer", {"provider": provider, "consumer": consumer}
    ).providers["presence"].app_id == "provider"
