"""Trusted release manifest. No installation, package resolution, or network I/O."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PINS = json.loads((HERE / "wheels.lock.json").read_text(encoding="utf-8"))
REPEATS = 3
PACKAGES = ("click", "jsonpath-ng", "pydash")


def wheel_dir() -> Path:
    if path := os.environ.get("STILLBROKEN_WHEELS"):
        return Path(path).expanduser().resolve()
    return HERE.parents[1] / ".work" / "wheels"


def verified(path: Path, pin: dict) -> bytes:
    """Read exactly once. Only these bytes go into the isolated working directory."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing {pin['filename']}. Run scripts/fetch_wheels.py first.")
    with path.open("rb") as source:
        data = source.read(pin["size"] + 1)
    if len(data) != pin["size"] or hashlib.sha256(data).hexdigest() != pin["sha256"]:
        raise ValueError(f"Integrity check failed for {pin['filename']}.")
    return data


def dependencies(package: str, version: str) -> tuple[tuple[str, str], ...]:
    if package == "jsonpath-ng" and version == "1.7.0":
        return (("ply", "3.11"),)
    if package == "pydash":
        return (("typing-extensions", "4.15.0"),)
    return ()


def _compatible(requirement: str | None) -> bool:
    # All pinned wheels currently use only lower bounds. Fail closed for new syntax.
    if not requirement:
        return True
    match = re.fullmatch(r">=(\d+)\.(\d+)", requirement)
    return bool(match and sys.version_info[:2] >= tuple(map(int, match.groups())))


def release_info(package: str) -> list[dict]:
    if not isinstance(package, str) or package not in PACKAGES:
        raise ValueError("Unknown package.")
    rows = []
    for version, pin in PINS[package].items():
        req = pin["requires_python"]
        rows.append(
            {
                "version": version,
                "requires_python": req,
                "compatible": _compatible(req),
                "yanked": pin["yanked"],
                "yanked_reason": pin["yanked_reason"],
                "published_at": pin["published_at"],
                "url": f"https://pypi.org/project/{package}/{version}/",
                "sha256": pin["sha256"],
            }
        )
    return rows
