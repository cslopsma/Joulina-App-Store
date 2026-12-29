"""Shared storage housekeeping: what products leave on disk, and what may go."""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .store import backups_oldest_first

KEEP_BACKUPS = 3
KEEP_LOG_RECORDS = 500
MAX_LOG_BYTES = 512 * 1024
STALE_SECONDS = 60 * 60
PRODUCT = re.compile(r"joulina_[a-z0-9_]+")
CORE_DOMAIN = "joulina_app_store"


def _size(*paths: Path) -> int:
    """Add up files without following links; files may vanish while counting."""
    total = 0
    for root in paths:
        for path in (root, *root.rglob("*")) if root.is_dir() else (root,):
            try:
                if path.is_file() and not path.is_symlink():
                    total += path.stat().st_size
            except OSError:
                continue
    return total


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


def _surplus_backups(root: Path) -> list[Path]:
    surplus = [root / name for name in backups_oldest_first(root)[:-KEEP_BACKUPS]]
    safety = sorted(root.glob("rollback-*"), key=lambda path: path.stat().st_mtime)
    return surplus + safety[:-1]


def _stale_work(config: Path) -> list[Path]:
    """Find leftovers of an interrupted install, never those of a running one."""
    components, apps = config / "custom_components", config / ".joulina_core" / "apps"
    found = [
        *components.glob(".joulina_install_*"),
        *(path for root in (components, apps) for end in ("new", "old") for path in root.glob(f".joulina_*.{end}")),
    ]
    return [path for path in found if time.time() - path.stat().st_mtime > STALE_SECONDS]


def _trim_logs(config: Path) -> None:
    for path in (config / ".joulina_core" / "app-diagnostics").rglob("*.json"):
        if path.stat().st_size <= MAX_LOG_BYTES:
            continue
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(records, list):
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(records[-KEEP_LOG_RECORDS:]), encoding="utf-8")
            temp.replace(path)


def tidy_sync(config: Path) -> None:
    """Remove surplus copies and leftovers. Product data itself is never touched."""
    for root in (config / "backups").glob("joulina_*"):
        if root.is_dir():
            for path in _surplus_backups(root):
                _remove(path)
    for path in _stale_work(config):
        _remove(path)
    _trim_logs(config)


def _locations(config: Path, domain: str) -> dict[str, tuple[Path, ...]]:
    core = config / ".joulina_core"
    return {
        "program": (core / "apps" / domain, config / "custom_components" / domain),
        "data": (core / "app-data" / domain, config / "www" / domain),
        "backups": (config / "backups" / domain,),
        "logs": (core / "app-diagnostics" / domain, core / "app-diagnostics" / f"{domain}.json"),
    }


def usage_sync(config: Path) -> list[dict[str, Any]]:
    """Report per product how much it stores, including products no longer installed."""
    core = config / ".joulina_core"
    roots = (config / "custom_components", config / "backups", config / "www", core / "apps", core / "app-data", core / "app-diagnostics")
    domains = {
        path.name.removesuffix(".json")
        for root in roots
        if root.is_dir()
        for path in root.glob("joulina_*")
    }
    result = []
    for domain in sorted(domains):
        if PRODUCT.fullmatch(domain) is None or domain == CORE_DOMAIN:
            continue
        locations = _locations(config, domain)
        sizes = {name: _size(*paths) for name, paths in locations.items()}
        if not any(sizes.values()):
            continue
        installed = any((path / "manifest.json").is_file() for path in locations["program"])
        result.append({"domain": domain, "installed": installed, **sizes, "total": sum(sizes.values())})
    return sorted(result, key=lambda item: -item["total"])


def delete_leftovers_sync(config: Path, domain: str) -> None:
    """Erase everything a removed product left behind; refuse for an installed one."""
    if PRODUCT.fullmatch(domain) is None or domain == CORE_DOMAIN:
        raise ValueError("Invalid Joulina app domain")
    locations = _locations(config, domain)
    if any(path.exists() for path in locations.pop("program")):
        raise ValueError("Remove the app before deleting its data")
    for paths in locations.values():
        for path in paths:
            _remove(path)
