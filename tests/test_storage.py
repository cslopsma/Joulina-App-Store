"""Core keeps shared storage bounded without touching what users made."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
from pathlib import Path

import pytest
import test_store

NAME = f"{test_store.PACKAGE_NAME}.storage"
SPEC = importlib.util.spec_from_file_location(NAME, test_store.COMPONENT_PATH / "storage.py")
storage = importlib.util.module_from_spec(SPEC)
sys.modules[NAME] = storage
SPEC.loader.exec_module(storage)


def write(path: Path, content: str = "{}") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_only_the_three_newest_backups_stay(tmp_path) -> None:
    root = tmp_path / "backups" / "joulina_demo"
    names = [f"0.3.{number}-2026122{number - 97}-120000-000001" for number in range(98, 103)]
    for name in names:
        write(root / name / "manifest.json")
    for age, name in ((20, "rollback-a"), (10, "rollback-b")):
        write(root / name / "manifest.json")
        os.utime(root / name, (time.time() - age,) * 2)
    other = write(tmp_path / "backups" / "home_assistant" / "keep.tar")

    storage.tidy_sync(tmp_path)

    assert sorted(path.name for path in root.iterdir()) == sorted([*names[-3:], "rollback-b"])
    assert other.is_file()


def test_leftovers_go_but_a_running_install_and_user_data_stay(tmp_path) -> None:
    components = tmp_path / "custom_components"
    old = write(components / ".joulina_install_1.0.0" / "manifest.json").parent
    swapped = write(tmp_path / ".joulina_core" / "apps" / ".joulina_demo.old" / "x").parent
    for path in (old, swapped):
        os.utime(path, (time.time() - 7200,) * 2)
    running = write(components / ".joulina_install_1.1.0" / "manifest.json")
    data = write(tmp_path / ".joulina_core" / "app-data" / "joulina_demo" / "plan.json")
    logs = write(
        tmp_path / ".joulina_core" / "app-diagnostics" / "joulina_demo.json",
        json.dumps([{"event": index, "text": "x" * 1000} for index in range(900)]),
    )

    storage.tidy_sync(tmp_path)

    assert not old.exists()
    assert not swapped.exists()
    assert running.is_file()
    assert data.is_file()
    kept = json.loads(logs.read_text(encoding="utf-8"))
    assert (len(kept), kept[-1]["event"]) == (500, 899)


def test_usage_includes_removed_products_and_only_those_can_be_erased(tmp_path) -> None:
    write(tmp_path / ".joulina_core" / "apps" / "joulina_here" / "manifest.json")
    write(tmp_path / ".joulina_core" / "app-data" / "joulina_here" / "plan.json", "x" * 50)
    write(tmp_path / ".joulina_core" / "app-data" / "joulina_gone" / "plan.json", "x" * 900)
    write(tmp_path / "backups" / "joulina_gone" / "uninstalled-1" / "manifest.json")
    write(tmp_path / "custom_components" / "joulina_app_store" / "manifest.json")

    gone, here = storage.usage_sync(tmp_path)
    assert (gone["domain"], gone["installed"], gone["data"], gone["backups"]) == ("joulina_gone", False, 900, 2)
    assert (here["domain"], here["installed"], here["total"]) == ("joulina_here", True, 52)

    for refused in ("joulina_here", "joulina_app_store", "../joulina_gone"):
        with pytest.raises(ValueError):
            storage.delete_leftovers_sync(tmp_path, refused)
    storage.delete_leftovers_sync(tmp_path, "joulina_gone")
    assert [item["domain"] for item in storage.usage_sync(tmp_path)] == ["joulina_here"]
