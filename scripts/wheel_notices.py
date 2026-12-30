#!/usr/bin/env python3
"""Collect third-party notices from the reviewed, hash-verified wheels offline."""

from __future__ import annotations

import argparse
import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stillbroken" / "runner"))
from _pins import PINS, verified, wheel_dir  # noqa: E402


def _embedded(name: str, text: str) -> str:
    """Collect source notices that don't appear in a dist-info license file."""
    if name == "click/parser.py":
        start = text.index("Click uses parts of optparse")
        return text[start : text.index('"""', start)].strip()
    if name == "jsonpath_ng/bin/jsonpath.py":
        start = text.index("# Copyright")
        return text[start : text.index("\n\n", start)].strip()
    if name in (
        "ply/cpp.py",
        "ply/lex.py",
        "ply/yacc.py",
        "jsonpath_ng/_ply/lex.py",
        "jsonpath_ng/_ply/yacc.py",
    ):
        # PLY 3.11 puts the BSD notice directly in lex.py and yacc.py.
        start = text.index("# Author:") if name == "ply/cpp.py" else text.index("# Copyright")
        return text[start : text.index("# ---------", start)].strip()
    if "copyright" in text.lower():
        raise ValueError(f"Review the newly discovered notice in {name}.")
    return ""


def collect() -> str:
    groups: dict[str, dict[str, set[str]]] = {}
    inventory = []
    for package, versions in PINS.items():
        for version, pin in versions.items():
            content = verified(wheel_dir() / pin["filename"], pin)
            inventory.append(f"{pin['filename']}\n  https://pypi.org/project/{package}/{version}/")
            notices = 0
            with zipfile.ZipFile(io.BytesIO(content)) as wheel:
                for name in sorted(wheel.namelist()):
                    filename = Path(name).name.upper().split(".")[0]
                    if filename in {"LICENSE", "LICENCE", "COPYING", "NOTICE", "COPYRIGHT"}:
                        notice = wheel.read(name).decode("utf-8")
                    elif name.endswith((".py", ".pyi")):
                        notice = _embedded(name, wheel.read(name).decode("utf-8"))
                    else:
                        continue
                    if notice:
                        groups.setdefault(notice, {}).setdefault(package, set()).add(version)
                        notices += 1
            if not notices:
                raise ValueError(f"Review missing notices for {pin['filename']}.")

    sections = [
        "Python wheel notices\n====================",
        "These third-party terms and attribution notices apply to the listed Python\n"
        "artifacts, distributed without modification. Each artifact retains its\n"
        "original files. Identical notice text is reproduced once below.",
        "\n".join(inventory),
    ]
    for body, packages in groups.items():
        lines = ["-" * 72]
        for name, selected in packages.items():
            lines.append(name + "  " + ", ".join(v for v in PINS[name] if v in selected))
        sections.append("\n".join(lines) + "\n\n" + body.rstrip("\n"))
    return "\n\n".join(sections) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path, metavar="FILE", help="Compare a packaged notices file.")
    args = parser.parse_args()
    data = collect().encode("utf-8")
    if args.check:
        if args.check.read_bytes() != data:
            print("Packaged notices differ from verified wheels.", file=sys.stderr)
            return 1
        print("Packaged notices match the pinned wheels.")
    else:
        sys.stdout.buffer.write(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
