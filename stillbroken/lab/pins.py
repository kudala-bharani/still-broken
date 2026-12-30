"""Extra historical artifacts for example replay. The original recipe lock is unchanged."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from ..runner import _pins as base

HISTORICAL = json.loads(Path(__file__).with_name("historical.lock.json").read_text(encoding="utf-8"))
EXPANSION = json.loads(Path(__file__).with_name("expansion.lock.json").read_text(encoding="utf-8"))
CALENDAR = json.loads(Path(__file__).with_name("calendar.lock.json").read_text(encoding="utf-8"))
ARCHIVE = json.loads(Path(__file__).with_name("markdown-archive.lock.json").read_text(encoding="utf-8"))
# These releases call the old mapping API of importlib.metadata.entry_points.
# It is present on 3.11 but absent on newer supported Python versions.
_LEGACY_MD = frozenset({"3.2.2", "3.3", "3.3.1", "3.3.3", "3.3.4"})
EXTRA = {k: dict(v) for k, v in HISTORICAL.items()}
for _name, _pins in (*EXPANSION.items(), *CALENDAR.items(), *ARCHIVE.items()):
    if _pins.keys() & EXTRA.setdefault(_name, {}).keys():
        raise ValueError("An additional wheel would replace a historical release.")
    EXTRA[_name].update(_pins)


def _version(tag):
    # Only stable releases and a numeric .postN are present in these locks.
    base, _, post = tag.partition(".post")
    return tuple(map(int, base.split("."))), int(post) if post else -1


def _merged() -> dict[str, dict]:
    combined = {name: dict(versions) for name, versions in base.PINS.items()}
    for name, additions in EXTRA.items():
        current = combined.setdefault(name, {})
        if current.keys() & additions.keys():
            raise ValueError("An example wheel would replace an existing release.")
        current.update(additions)
        combined[name] = {key: current[key] for key in sorted(current, key=_version)}
    return combined


PINS = _merged()
_LEGACY_CLICK = ">=2.7, !=3.0.*, !=3.1.*, !=3.2.*, !=3.3.*, !=3.4.*"
_OLD_PARSER = (("ply", "3.11"), ("decorator", "5.2.1"), ("six", "1.17.0"))
# The wheel metadata is authoritative, including when the PyPI JSON omits Requires-Dist.
_OTHERS = {
    ("jsonpath-ng", "1.4.3"): _OLD_PARSER,
    ("jsonpath-ng", "1.5.3"): _OLD_PARSER,
    ("jsonpath-ng", "1.6.0"): (("ply", "3.11"),),
    ("pydash", "7.0.7"): (("typing-extensions", "4.15.0"),),
}


def dependencies(package: str, version: str) -> tuple[tuple[str, str], ...]:
    if version not in PINS.get(package, {}):
        raise ValueError("Unknown pinned release.")
    if package == "python-dateutil":
        return (
            *((("six", "1.17.0"),) if version != "4.0.0" else ()),
            *((("tzdata", "2026.6"),) if version in {"3.0.0", "4.0.0"} else ()),
        )
    if version in EXTRA.get(package, {}):
        return _OTHERS.get((package, version), ())
    return base.dependencies(package, version)


def _compatible(package: str, version: str, requirement: str | None) -> bool:
    if package == "python-dateutil" and requirement in {
        ">=2.7, !=3.0.*, !=3.1.*, !=3.2.*",
        "!=3.0.*,!=3.1.*,!=3.2.*,>=2.7",
    }:
        return sys.version_info[:2] >= (3, 3)
    if package == "click" and version == "7.0" and requirement == _LEGACY_CLICK.removesuffix(", !=3.4.*"):
        return sys.version_info[:2] >= (3, 4)
    if package == "click" and version == "7.1.2" and requirement == _LEGACY_CLICK:
        return sys.version_info[:2] >= (3, 5)
    if package == "click" and sys.platform == "win32":
        # The historical 8.x wheels declare colorama on Windows. No fallback to host packages.
        return False
    if package == "markdown" and version in _LEGACY_MD:
        return sys.version_info[:2] == (3, 11) and base._compatible(requirement)
    return base._compatible(requirement)


def release_info(package: str, *, include_archive: bool = False) -> list[dict]:
    existing = (
        {}
        if package in {"markdown", "python-dateutil"}
        else {row["version"]: row for row in base.release_info(package)}
    )
    rows = []
    for version, pin in PINS[package].items():
        if version in existing:
            rows.append(existing[version])
            continue
        archived = version in ARCHIVE.get(package, {})
        if archived and not include_archive:
            continue
        requirement = pin["requires_python"]
        rows.append(
            {
                "version": version,
                "requires_python": requirement,
                "compatible": _compatible(package, version, requirement),
                "yanked": pin["yanked"],
                "yanked_reason": pin["yanked_reason"],
                "published_at": pin["published_at"],
                "url": f"https://pypi.org/project/{package}/{version}/",
                "sha256": pin["sha256"],
                **({"archive": True, "python_311_only": version in _LEGACY_MD} if archived else {}),
            }
        )
    return rows
