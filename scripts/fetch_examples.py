#!/usr/bin/env python3
"""Fetch only the historical wheels for example replay, after scripts/fetch_wheels.py."""

from __future__ import annotations

import argparse
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.fetch_wheels import fetch  # noqa: E402
from scripts.wheel_notices import _embedded  # noqa: E402
from stillbroken.lab.pins import EXTRA  # noqa: E402
from stillbroken.runner._pins import verified, wheel_dir  # noqa: E402


def notices() -> str:
    """Reference unchanged notices in the original inventory and collect any new terms."""
    shared = (ROOT / "docs/wheel-notices.txt").read_text(encoding="utf-8")
    legacy = (ROOT / "docs/legacy-click-notices.txt").read_bytes()
    if sha256(legacy).hexdigest() != "b26ce46e135f83eb416471e3d0e1b690855bc9cf94cf4e34ad53124aac3ca5ad":
        raise ValueError("Older Click license notices changed.")
    inventory = []
    groups = {}
    sections = [
        "Historical example wheels\n=========================",
        "These unmodified files accompany the local example runner. The Click,\n"
        "jsonpath-ng and pydash wheels share their notices with the same packages\n"
        "in wheel-notices.txt, including the optparse, jsonpath and PLY notices.\n"
        "jsonpath-ng 1.4.3 declares Apache 2.0 in its wheel metadata. See the\n"
        "Apache License in wheel-notices.txt. The Click 3.3 through 6.7 notices\n"
        "are in legacy-click-notices.txt. Additional notices follow below.",
    ]
    for package, versions in EXTRA.items():
        for version, pin in versions.items():
            inventory.append(f"{pin['filename']}\n  https://pypi.org/project/{package}/{version}/")
            blob = verified(wheel_dir() / pin["filename"], pin)
            with zipfile.ZipFile(io.BytesIO(blob)) as wheel:
                for name in sorted(wheel.namelist()):
                    filename = Path(name).name.upper().split(".")[0]
                    if filename in {
                        "LICENSE",
                        "LICENCE",
                        "COPYING",
                        "NOTICE",
                        "COPYRIGHT",
                        "LICENSE_APACHE",
                    }:
                        text = wheel.read(name).decode("utf-8").rstrip("\n")
                    elif name == "decorator.py":
                        # Its bytecode clause differs from the license in dist-info.
                        source = wheel.read(name).decode("utf-8")
                        text = source[source.index("# Copyright") : source.index("# DAMAGE.") + 9]
                    elif name == "six.py":
                        # Duplicates the dist-info notice in a comment header.
                        continue
                    elif name.endswith((".py", ".pyi")):
                        source = wheel.read(name).decode("utf-8")
                        if name == "markdown/serializers.py":
                            text = source.split("\n\n", 1)[0]
                            if "OF THIS SOFTWARE." not in text or "Fredrik Lundh" not in text:
                                raise ValueError("Review the ElementTree notice.")
                        elif (
                            package == "markdown"
                            or package == "click"
                            and version in {"3.3", "4.1", "5.1", "6.2", "6.6", "6.7", "7.0"}
                        ):
                            text = "\n".join(
                                line.strip().removeprefix("# ").strip()
                                for line in source.splitlines()
                                if "copyright" in line.lower()
                            )
                        else:
                            text = _embedded(name, source)
                    else:
                        continue
                    if text and text not in shared:
                        groups.setdefault(text, {}).setdefault(package, set()).add(version)
    sections.append("\n".join(inventory))
    for text, packages in groups.items():
        lines = ["-" * 72]
        for package, versions in packages.items():
            lines.append(package + "  " + ", ".join(v for v in EXTRA[package] if v in versions))
        sections.append("\n".join(lines) + "\n\n" + text)
    return "\n\n".join(sections) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--verify-only", action="store_true", help="Check local wheels and notices offline.")
    modes.add_argument(
        "--notices", action="store_true", help="Print the notices from local wheels offline."
    )
    args = parser.parse_args()
    try:
        if args.notices:
            sys.stdout.buffer.write(notices().encode("utf-8"))
            return 0
        pins = [pin for versions in EXTRA.values() for pin in versions.values()]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for status in pool.map(lambda pin: fetch(pin, args.verify_only), pins):
                print(status)
        if (ROOT / "docs/example-notices.txt").read_bytes() != notices().encode("utf-8"):
            raise ValueError("Historical wheel notices changed.")
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Checked {len(pins)} historical artifacts and their notices.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
