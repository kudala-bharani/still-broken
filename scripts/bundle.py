#!/usr/bin/env python3
"""Build or check the offline workbench ZIP from an explicit distribution list."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from stillbroken.runner._pins import verified, wheel_dir  # noqa: E402
from stillbroken.lab.pins import PINS  # noqa: E402

CONTENTS = ROOT / "scripts/contents.txt"
ARCHIVE = ROOT / "dist" / "Still Broken - Offline.zip"
PREFIX = "Still Broken/"
ASSET = re.compile(
    r"(?:(?:index|Benchmarks|Pilot|Repository|list-checks|cases|records|verified|assisted)-[\w-]+\.js|(?:index|Benchmarks|Pilot|Repository)-[\w-]+\.css|geist(?:-mono)?-latin-wght-normal-[\w-]+\.woff2)",
    re.ASCII,
)


def local_benchmark_copy(name: str) -> bool:
    """Keep numbered local duplicates out of the public evaluation inputs."""
    return bool(re.fullmatch(r"benchmarks/coverage[\w.-]* [0-9]+\.json", name, re.ASCII))


def source_file(name: str) -> Path:
    """Check repository-relative, canonical paths before reading any bytes."""
    key = PurePosixPath(name)
    path = ROOT / name
    if (
        not name
        or name != key.as_posix()
        or key.is_absolute()
        or ".." in key.parts
        or "\\" in name
        or ":" in name
        or any(ord(c) < 32 for c in name)
        or name.startswith(("dist/", "web/dist/assets/"))
        or local_benchmark_copy(name)
        or any(c in {"node_modules", "__pycache__"} for c in key.parts)
        or name not in {".gitignore", "web/.prettierrc.json", "workbench/box/.dockerignore"}
        and any(c.startswith(".") for c in key.parts)
        or path.resolve() != path
        or not path.is_file()
    ):
        raise ValueError(f"Missing or invalid source path {name!r}")
    return path


def files() -> dict[str, bytes]:
    """Do not include local experiments, reports, environment files or compiled Swift helpers."""
    result = {}
    paths = CONTENTS.read_text(encoding="utf-8").splitlines()
    if paths != sorted(set(paths)):
        raise ValueError("Expected a sorted, distinct source list.")
    for name in paths:
        result[name] = source_file(name).read_bytes()
    assets = ROOT / "web/dist/assets"
    if assets.resolve() != assets:
        raise ValueError("Use a local UI build.")
    for path in sorted(assets.iterdir()):
        if not ASSET.fullmatch(path.name) or path.is_symlink() or not path.is_file():
            raise ValueError(f"Unexpected UI asset {path.name!r}. Rebuild the UI first.")
        result[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    check_assets(result)
    for versions in PINS.values():
        for pin in versions.values():
            filename = pin["filename"]
            if filename != Path(filename).name or not filename.endswith(".whl") or "\\" in filename:
                raise ValueError("Unexpected wheel name.")
            result[".work/wheels/" + filename] = verified(wheel_dir() / filename, pin)
    return result


def check_assets(items: dict[str, bytes]) -> None:
    # Follow imports from the entrypoint. A leftover pair of chunks that
    # reference each other should still be rejected as unreachable.
    available = {key for key in items if key.startswith("web/dist/")}
    pending = ["web/dist/index.html", "web/dist/favicon.svg"]
    visited = set()
    pattern = re.compile(r"(?<![\w.-])" + ASSET.pattern + r"\b", re.ASCII)
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        if name not in available:
            raise ValueError(f"Missing UI asset {name!r}. Rebuild before packaging.")
        visited.add(name)
        if name.endswith((".html", ".css", ".js")):
            for ref in pattern.finditer(items[name].decode("utf-8")):
                pending.append("web/dist/assets/" + ref.group())
    if available - visited:
        raise ValueError(f"Stale UI asset {min(available - visited)!r}. Rebuild before packaging.")
    if len(visited) < 9:
        raise ValueError("The UI build is incomplete. Rebuild before packaging.")


def mode(name: str) -> int:
    executable = name.endswith((".sh", ".command")) or name.startswith("scripts/") and name.endswith(".py")
    return stat.S_IFREG | (0o755 if executable else 0o644)


def verify(path: Path, items: dict[str, bytes]) -> None:
    with ZipFile(path) as bundle:
        if bundle.namelist() != [PREFIX + name for name in sorted(items)]:
            raise ValueError("Unexpected bundle contents or order.")
        for name, data in items.items():
            info = bundle.getinfo(PREFIX + name)
            if (
                (info.external_attr >> 16) != mode(name)
                or info.file_size != len(data)
                or bundle.read(info) != data
            ):
                raise ValueError(f"Bundle entry differs from the workbench: {name}")


def build(path: Path, items: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        target = Path(tmp) / "bundle.zip"
        with ZipFile(target, "x") as bundle:
            for name, data in sorted(items.items()):
                info = ZipInfo(PREFIX + name, (2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = mode(name) << 16
                bundle.writestr(info, data, ZIP_DEFLATED, compresslevel=9)
        verify(target, items)
        target.replace(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify the existing ZIP without changing it.")
    args = parser.parse_args()
    try:
        contents = files()
        if args.check:
            verify(ARCHIVE, contents)
        else:
            build(ARCHIVE, contents)
        print(f"{ARCHIVE.name} · {len(contents)} files · {ARCHIVE.stat().st_size:,} bytes")
        print(f"SHA-256 {hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()}")
    except (OSError, ValueError, BadZipFile) as exc:
        parser.error(str(exc))
