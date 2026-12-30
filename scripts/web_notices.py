#!/usr/bin/env python3
"""Collect browser runtime notices offline after installing web/pnpm-lock.yaml."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import NamedTuple

WEB = Path(__file__).resolve().parents[1] / "web"
MODULES = WEB / "node_modules"
RUNTIME = {
    "react": "MIT",
    "react-dom": "MIT",
    "scheduler": "MIT",
    "lucide-react": "ISC",
    "@fontsource-variable/geist": "OFL-1.1",
    "@fontsource-variable/geist-mono": "OFL-1.1",
}


class Font(NamedTuple):
    version: str
    copyright: str
    digest: str


# The WOFF2 name tables (IDs 0 and 5) were inspected for these exact files.
# Pin the bytes so a changed font requires a fresh review, without requiring a
# Brotli decoder or FontTools on the machine assembling a release.
FONTS = {
    "geist": Font(
        "1.800",
        "Copyright 2024 The Geist Project Authors (https://github.com/vercel/geist-font)",
        "19f9c92546aa300c312235e3125af1b81394d8db9a4bc4a425cd5b641d2d54e1",
    ),
    "geist-mono": Font(
        "1.701",
        "Copyright 2024 The Geist Project Authors (https://github.com/vercel/geist-font.git)",
        "684ad5b531f81d43c1e8c7038262d5db7cdc1f68006e04d6c7769efa8d33c8cc",
    ),
}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def package(name: str, parent: Path, license_id: str, lock: set[str]) -> tuple[Path, str]:
    # pnpm links a dependency beside its importer in the virtual store. Also
    # support nested or hoisted installations without inspecting other projects.
    candidates = [MODULES / name]
    if parent != WEB:
        candidates[:0] = [parent / "node_modules" / name, parent.parent / name]
    path = next((p.resolve() for p in candidates if (p / "package.json").is_file()), None)
    if path is None:
        raise ValueError(f"Install the locked web dependencies first. Missing {name}.")
    info = json.loads(read(path / "package.json"))
    spec = f"{name}@{info['version']}"
    if info["name"] != name or info.get("license") != license_id or spec not in lock:
        raise ValueError(f"Review the installed package and license for {spec}.")
    if name in RUNTIME:
        expected = {"scheduler"} if name == "react-dom" else set()
        if (
            set(info.get("dependencies", {})) != expected
            or info.get("optionalDependencies")
            or set(info.get("peerDependencies", {})) - RUNTIME.keys()
        ):
            raise ValueError(f"Review changed runtime dependencies of {spec}.")
    return path, spec


def font_notice(path: Path, spec: str, css: str) -> tuple[str, str]:
    slug = path.name
    font = FONTS[slug]
    filename = f"{slug}-latin-wght-normal.woff2"
    content = (path / "files" / filename).read_bytes()
    if (
        f"@fontsource-variable/{slug}/files/{filename}" not in css
        or hashlib.sha256(content).hexdigest() != font.digest
    ):
        raise ValueError(f"Review the embedded copyright and version of {filename}.")
    meta = json.loads(read(path / "metadata.json"))
    header, _, terms = read(path / "LICENSE").partition("\n\n")
    # Fontsource puts a second attribution for an unshipped italic TTF on the
    # same line. Keep the upright file's exact copyright and the entire OFL.
    copyright, _, italic = header.partition(f" {meta['family'].replace(' ', '')}-Italic[wght].ttf: ")
    if (
        header != meta["license"]["attribution"]
        or copyright != italic
        or copyright != font.copyright
        or "SIL OPEN FONT LICENSE Version 1.1" not in terms
    ):
        raise ValueError(f"Review changed font attribution for {spec}.")
    return f"{meta['family']} {font.version}  ({spec})\n{filename}\n{copyright}", terms


def verify_build() -> None:
    """When a compiled app is present, compare its actual fonts to the reviewed inputs."""
    dist = WEB / "dist"
    if not dist.exists():
        return
    fonts = [p for p in dist.rglob("*") if p.suffix.lower() in {".woff2", ".woff", ".ttf", ".otf", ".eot"}]
    emitted = sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in fonts)
    if emitted != sorted(font.digest for font in FONTS.values()):
        raise ValueError(
            "The built app's fonts differ from the reviewed web fonts. Rebuild or review them."
        )


def collect() -> str:
    direct = json.loads(read(WEB / "package.json"))["dependencies"]
    if set(direct) != RUNTIME.keys() - {"scheduler"}:
        raise ValueError("Review changed production dependencies in web/package.json.")
    # Only the package keys in the lockfile's packages block are needed here.
    packages = read(WEB / "pnpm-lock.yaml").split("\npackages:\n")[-1].split("\nsnapshots:")[0]
    lock = {
        line[2:-1].strip("'\"")
        for line in packages.splitlines()
        if line.startswith("  ") and not line.startswith("   ") and line.endswith(":")
    }
    groups: dict[str, list[str]] = {}
    installed = {}
    css = read(WEB / "src" / "style.css")
    for name, license_id in RUNTIME.items():
        parent = installed["react-dom"] if name == "scheduler" else WEB
        path, label = package(name, parent, license_id, lock)
        installed[name] = path
        if license_id == "OFL-1.1":
            label, body = font_notice(path, label, css)
        else:
            body = read(path / "LICENSE")
            if "Copyright" not in body or "Permission" not in body:
                raise ValueError(f"Missing license terms for {name}.")
            if name == "react-dom":
                client = read(path / "cjs" / "react-dom-client.production.js")
                label += "\n" + next(line.strip() for line in client.splitlines() if "Modernizr " in line)
        groups.setdefault(body, []).append(label)
    verify_build()

    # Generated JavaScript includes module preload and CommonJS helpers. Keep
    # the core licenses and Rolldown's Rollup/esbuild notices, excluding tools
    # used only by the build process (e.g. its WebAssembly fallback).
    vite, vite_label = package("vite", WEB, "MIT", lock)
    core = read(vite / "LICENSE.md").split("\n# Licenses of bundled dependencies")[0]
    groups[core[core.index("MIT License") :]] = [f"{vite_label}  (module preload helpers)"]
    rolldown, label = package("rolldown", vite, "MIT", lock)
    credits = read(rolldown / "THIRD-PARTY-LICENSE").split("\n---\n")
    if len(credits) < 3 or "rollup/rollup" not in credits[0] or "Evan Wallace" not in credits[1]:
        raise ValueError("Review the runtime notices bundled with Rolldown.")
    groups[read(rolldown / "LICENSE")] = [f"{label}  (module runtime helper)"]
    groups[credits[0].strip("\n")] = ["Rollup notice supplied with Rolldown"]
    groups[credits[1].strip("\n")] = ["esbuild notice supplied with Rolldown"]

    sections = [
        "Browser app notices\n===================",
        "These notices cover the browser libraries, icons, runtime helpers and fonts\n"
        "used by Still Broken. Identical license text appears once for each group.",
    ]
    for body, labels in groups.items():
        sections.append("-" * 72 + "\n" + "\n\n".join(labels) + "\n\n" + body.rstrip("\n"))
    return "\n\n".join(sections) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", type=Path, metavar="FILE", help="Compare a packaged notices file.")
    action.add_argument(
        "-o", "--output", type=Path, metavar="FILE", help="Write to FILE instead of stdout."
    )
    args = parser.parse_args()
    try:
        data = collect().encode("utf-8")
        if args.check:
            if args.check.read_bytes() != data:
                print("Packaged notices differ from the web dependencies.", file=sys.stderr)
                return 1
            print("Packaged notices match the web dependencies.")
        elif args.output:
            args.output.write_bytes(data)
        else:
            sys.stdout.buffer.write(data)
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        parser.error(str(exc) or "Review missing package notices.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
