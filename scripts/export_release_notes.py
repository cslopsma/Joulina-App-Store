"""Export one CHANGELOG.md section for a GitHub release."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "CHANGELOG.md"


def release_notes(version: str) -> str:
    """Return the changelog section matching a release version."""
    normalized = version.strip().removeprefix("v")
    text = CHANGELOG.read_text(encoding="utf-8")
    sections = list(re.finditer(r"^##\s+(.+?)\s*$", text, flags=re.MULTILINE))
    for index, match in enumerate(sections):
        heading = match.group(1).strip().removeprefix("v")
        if heading != normalized:
            continue
        end = sections[index + 1].start() if index + 1 < len(sections) else len(text)
        return text[match.end():end].strip() + "\n"
    raise ValueError(f"No changelog section found for version {version}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="Release version, for example 1.7.62 or v1.7.62")
    parser.add_argument("--output", type=Path, help="Write notes to this file instead of stdout")
    args = parser.parse_args()
    notes = release_notes(args.version)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(notes, encoding="utf-8")
    else:
        print(notes, end="")


if __name__ == "__main__":
    main()
