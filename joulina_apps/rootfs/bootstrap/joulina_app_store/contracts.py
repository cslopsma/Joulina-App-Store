"""Capability contracts and dependency resolution for Joulina apps."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from awesomeversion import AwesomeVersion


class ContractError(ValueError):
    """A Joulina capability contract is invalid or unsatisfied."""


@dataclass(frozen=True)
class CapabilityRequirement:
    """One capability required by an app."""

    capability: str
    version: str = "*"
    optional: bool = False
    permissions: tuple[str, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class CapabilityProvider:
    """A capability exposed by an installed or catalog app."""

    app_id: str
    capability: str
    version: str
    permissions: tuple[str, ...] = ()
    services: tuple[str, ...] = ()
    events: tuple[str, ...] = ()


@dataclass(frozen=True)
class RuntimeModule:
    """A Python runtime module owned by a Joulina app and supervised by Core."""

    module_id: str
    version: str
    owner: str
    entrypoint: str
    requirements: str | None = None
    autostart: bool = True
    idle_stop_seconds: int = 0


@dataclass(frozen=True)
class AppContract:
    """Joulina communication contract declared by one app."""

    app_id: str
    version: str
    repository: str = ""
    domain: str = ""
    provides: tuple[CapabilityProvider, ...] = ()
    requires: tuple[CapabilityRequirement, ...] = ()
    modules: tuple[RuntimeModule, ...] = ()


@dataclass
class Resolution:
    """Resolved dependency order and unresolved contract details."""

    order: list[str] = field(default_factory=list)
    providers: dict[str, CapabilityProvider] = field(default_factory=dict)
    missing_optional: list[CapabilityRequirement] = field(default_factory=list)
    blocked_permissions: list[dict[str, Any]] = field(default_factory=list)


def _text(value: Any, name: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ContractError(f"{name} is required")
    return result


def _strings(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple, set)):
        raise ContractError("contract lists must contain an array")
    return tuple(sorted({str(item).strip() for item in value if str(item).strip()}))


def _validated_services(value: Any) -> tuple[str, ...]:
    services = _strings(value)
    if any(re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", item) is None for item in services):
        raise ContractError("service endpoints must use domain.service format")
    return services


def _validated_events(value: Any) -> tuple[str, ...]:
    events = _strings(value)
    if any(re.fullmatch(r"[a-z0-9_\.]+", item) is None for item in events):
        raise ContractError(
            "event names may contain lowercase letters, digits, dots and underscores"
        )
    return events


def parse_app_contract(app_id: str, data: dict[str, Any]) -> AppContract:
    """Parse one app catalog or manifest contract with stable validation."""
    if not isinstance(data, dict):
        raise ContractError("Joulina contract must be an object")

    provides: list[CapabilityProvider] = []
    for raw in data.get("provides", []):
        if not isinstance(raw, dict):
            raise ContractError("provided capability must be an object")
        provider_version = _text(raw.get("version", "1.0.0"), "provider version")
        AwesomeVersion(provider_version)
        provides.append(
            CapabilityProvider(
                app_id=app_id,
                capability=_text(raw.get("capability") or raw.get("id"), "capability"),
                version=provider_version,
                permissions=_strings(raw.get("permissions")),
                services=_validated_services(raw.get("services")),
                events=_validated_events(raw.get("events")),
            )
        )

    requires: list[CapabilityRequirement] = []
    for raw in data.get("requires", []):
        if not isinstance(raw, dict):
            raise ContractError("required capability must be an object")
        requires.append(
            CapabilityRequirement(
                capability=_text(raw.get("capability") or raw.get("id"), "capability"),
                version=str(raw.get("version") or "*"),
                optional=bool(raw.get("optional", False)),
                permissions=_strings(raw.get("permissions")),
                reason=str(raw.get("reason") or "").strip()[:300],
            )
        )

    modules: list[RuntimeModule] = []
    for raw in data.get("modules", []):
        if not isinstance(raw, dict):
            raise ContractError("runtime module must be an object")
        module_id = _text(raw.get("id"), "module id")
        if re.fullmatch(r"[a-z0-9_]+", module_id) is None:
            raise ContractError("module id must be lowercase letters, digits, or underscores")
        entrypoint = _text(raw.get("entrypoint"), "module entrypoint")
        unsafe_entrypoint = re.fullmatch(
            r"[A-Za-z0-9_./-]+\.py", entrypoint
        ) is None
        if unsafe_entrypoint or ".." in entrypoint.split("/"):
            raise ContractError("module entrypoint must be a safe relative Python path")
        requirements = raw.get("requirements")
        if requirements is not None:
            requirements = _text(requirements, "module requirements")
            unsafe_requirements = re.fullmatch(
                r"[A-Za-z0-9_./-]+\.txt", requirements
            ) is None
            if unsafe_requirements or ".." in requirements.split("/"):
                raise ContractError("module requirements must name a safe local .txt file")
        module_version = _text(raw.get("version", data.get("version", "0.0.0")), "module version")
        AwesomeVersion(module_version)
        modules.append(
            RuntimeModule(
                module_id=module_id,
                version=module_version,
                owner=app_id,
                entrypoint=entrypoint,
                requirements=str(requirements) if requirements else None,
                autostart=bool(raw.get("autostart", True)),
                idle_stop_seconds=max(0, int(raw.get("idle_stop_seconds", 0))),
            )
        )

    if len({provider.capability for provider in provides}) != len(provides):
        raise ContractError(f"{app_id} declares a capability more than once")
    if len({requirement.capability for requirement in requires}) != len(requires):
        raise ContractError(f"{app_id} requires a capability more than once")
    if len({module.module_id for module in modules}) != len(modules):
        raise ContractError(f"{app_id} declares a runtime module more than once")

    return AppContract(
        app_id=app_id,
        version=str(data.get("version") or "0.0.0"),
        repository=str(data.get("repository") or ""),
        domain=str(data.get("domain") or ""),
        provides=tuple(provides),
        requires=tuple(requires),
        modules=tuple(modules),
    )


def contracts_from_catalog(apps: list[dict[str, Any]]) -> dict[str, AppContract]:
    """Build contracts from Store catalog records, ignoring apps without a contract."""
    result: dict[str, AppContract] = {}
    for app in apps:
        app_id = str(app.get("id") or app.get("domain") or app.get("repository") or "")
        raw = app.get("joulina") or {}
        if not app_id or not isinstance(raw, dict) or not raw:
            continue
        contract_data = dict(raw)
        contract_data.setdefault("version", app.get("latest_version") or app.get("version"))
        contract_data.setdefault("repository", app.get("repository"))
        contract_data.setdefault("domain", app.get("domain"))
        result[app_id] = parse_app_contract(app_id, contract_data)
    return result


def contract_from_manifest(manifest: dict[str, Any]) -> AppContract | None:
    """Read an optional Joulina communication contract from an app manifest."""
    raw = manifest.get("joulina")
    if not isinstance(raw, dict):
        return None
    app_id = _text(manifest.get("domain"), "manifest domain")
    return parse_app_contract(
        app_id,
        {
            **raw,
            "version": manifest.get("version", "0.0.0"),
            "domain": app_id,
        },
    )


def contract_as_dict(contract: AppContract) -> dict[str, Any]:
    """Serialize a parsed contract for safe frontend responses."""
    return {
        "id": contract.app_id,
        "version": contract.version,
        "domain": contract.domain,
        "repository": contract.repository,
        "provides": [
            {
                "capability": provider.capability,
                "version": provider.version,
                "permissions": list(provider.permissions),
                "services": list(provider.services),
                "events": list(provider.events),
            }
            for provider in contract.provides
        ],
        "modules": [
            {
                "id": module.module_id,
                "version": module.version,
                "owner": module.owner,
                "entrypoint": module.entrypoint,
                "requirements": module.requirements,
                "autostart": module.autostart,
                "idle_stop_seconds": module.idle_stop_seconds,
            }
            for module in contract.modules
        ],
        "requires": [
            {
                "capability": requirement.capability,
                "version": requirement.version,
                "optional": requirement.optional,
                "permissions": list(requirement.permissions),
                "reason": requirement.reason,
            }
            for requirement in contract.requires
        ],
    }


def _version_satisfies(version: str, requirement: str) -> bool:
    """Evaluate exact, comparison, caret, and tilde compatibility ranges."""
    actual = AwesomeVersion(version)
    expression = (requirement or "*").strip()
    if expression in {"*", "any"}:
        return True

    clauses = expression.replace(",", " ").split()
    if len(clauses) > 1:
        return all(_version_satisfies(version, clause) for clause in clauses)

    if expression.endswith(".x") or expression.endswith(".*"):
        prefix = expression.rsplit(".", 1)[0]
        return str(actual).startswith(f"{prefix}.") or str(actual) == prefix

    if expression.startswith("^"):
        base = AwesomeVersion(expression[1:])
        parts = str(base).split(".")
        if int(parts[0]) > 0:
            ceiling = AwesomeVersion(f"{int(parts[0]) + 1}.0.0")
        elif len(parts) > 1 and int(parts[1]) > 0:
            ceiling = AwesomeVersion(f"0.{int(parts[1]) + 1}.0")
        else:
            ceiling = AwesomeVersion("0.0.1")
            if len(parts) > 2:
                ceiling = AwesomeVersion(f"0.0.{int(parts[2]) + 1}")
        return actual >= base and actual < ceiling

    if expression.startswith("~"):
        base = AwesomeVersion(expression[1:])
        parts = str(base).split(".")
        ceiling = (
            AwesomeVersion(f"{int(parts[0]) + 1}.0.0")
            if len(parts) == 1
            else AwesomeVersion(f"{parts[0]}.{int(parts[1]) + 1}.0")
        )
        return actual >= base and actual < ceiling

    for operator in (">=", "<=", ">", "<", "==", "="):
        if expression.startswith(operator):
            expected = AwesomeVersion(expression[len(operator) :].strip())
            return {
                ">=": actual >= expected,
                "<=": actual <= expected,
                ">": actual > expected,
                "<": actual < expected,
                "==": actual == expected,
                "=": actual == expected,
            }[operator]
    return actual == AwesomeVersion(expression)


def resolve_dependencies(
    root_app_id: str,
    contracts: dict[str, AppContract],
    *,
    installed: set[str] | None = None,
    grants: set[str] | None = None,
) -> Resolution:
    """Resolve contracts into an install order without opaque fixed app coupling."""
    installed = installed or set()
    grants = grants or set()
    providers: dict[str, list[CapabilityProvider]] = {}
    for contract in contracts.values():
        for provider in contract.provides:
            providers.setdefault(provider.capability, []).append(provider)

    resolution = Resolution()
    visiting: list[str] = []
    visited: set[str] = set()

    def visit(app_id: str) -> None:
        if app_id in visited:
            return
        if app_id in visiting:
            cycle = " -> ".join([*visiting[visiting.index(app_id) :], app_id])
            raise ContractError(f"Circular Joulina dependency: {cycle}")
        contract = contracts.get(app_id)
        if contract is None:
            raise ContractError(f"Unknown Joulina app {app_id}")

        visiting.append(app_id)
        for requirement in contract.requires:
            matches = providers.get(requirement.capability, [])
            compatible = [
                provider
                for provider in matches
                if _version_satisfies(provider.version, requirement.version)
            ]
            if not compatible:
                if requirement.optional:
                    resolution.missing_optional.append(requirement)
                    continue
                raise ContractError(
                    f"No provider for {requirement.capability} {requirement.version}"
                )
            if len(compatible) > 1:
                names = ", ".join(sorted(provider.app_id for provider in compatible))
                raise ContractError(
                    f"Multiple providers for {requirement.capability}: {names}"
                )

            provider = compatible[0]
            resolution.providers[requirement.capability] = provider
            requested = set(requirement.permissions or provider.permissions)
            blocked_details = []
            if not requirement.optional:
                for permission in sorted(requested):
                    grant = ":".join(
                        (app_id, provider.app_id, requirement.capability, permission)
                    )
                    if grant not in grants and permission not in grants:
                        blocked_details.append({"permission": permission, "grant": grant})
            if blocked_details:
                resolution.blocked_permissions.append(
                    {
                        "app_id": app_id,
                        "provider_id": provider.app_id,
                        "capability": requirement.capability,
                        "permissions": [item["permission"] for item in blocked_details],
                        "grants": [item["grant"] for item in blocked_details],
                    }
                )
            if not requirement.optional or provider.app_id in installed:
                visit(provider.app_id)

        visiting.pop()
        visited.add(app_id)
        if app_id not in installed and app_id not in resolution.order:
            resolution.order.append(app_id)

    visit(root_app_id)
    return resolution
