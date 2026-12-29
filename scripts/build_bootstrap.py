"""Build the Joulina Apps bootstrap release archive."""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "joulina_app_store"
OUTPUT = ROOT / "joulina-apps.zip"
CHECKSUM = ROOT / "SHA256SUMS"


def main() -> None:
    """Synchronize native Apps bootstrap and build the standalone archive."""
    if not (COMPONENT / "manifest.json").is_file():
        raise SystemExit("Joulina Apps manifest not found")
    embedded = ROOT / "joulina_apps" / "rootfs" / "bootstrap" / "joulina_app_store"
    for stale in embedded.rglob("*"):
        if stale.is_file():
            stale.unlink()
    shutil.copytree(
        COMPONENT,
        embedded,
        ignore=shutil.ignore_patterns("__pycache__"),
        dirs_exist_ok=True,
    )

    OUTPUT.unlink(missing_ok=True)
    with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(COMPONENT.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                archive.write(path, Path("joulina_app_store") / path.relative_to(COMPONENT))
        archive.writestr(
            "INSTALL.md",
            """# Joulina Apps bootstrap

Extract this ZIP below /config/custom_components so that
/config/custom_components/joulina_app_store/manifest.json exists.
Restart Home Assistant, then open Settings -> Apps and add Joulina Apps.
""",
        )

    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    CHECKSUM.write_text(f"{digest}  {OUTPUT.name}\n", encoding="ascii")
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    shutil.copyfile(OUTPUT, ROOT / f"Joulina-Apps-v{manifest['version']}.zip")
    with zipfile.ZipFile(OUTPUT) as archive:
        file_count = len(archive.namelist())
    print(f"bootstrap OK version={manifest['version']} files={file_count}")


if __name__ == "__main__":
    main()
