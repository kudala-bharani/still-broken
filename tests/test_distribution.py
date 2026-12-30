"""Offline release checks that also work from a source checkout before building the UI."""

import json
import re
from pathlib import Path
from stat import S_IMODE
import tempfile
import tomllib
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from scripts import bundle


class BundleTests(TestCase):
    def test_source_list_covers_workbench(self):
        lines = bundle.CONTENTS.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines, sorted(set(lines)))
        self.assertTrue(
            {
                "README.md",
                ".gitignore",
                "scripts/contents.txt",
                "Launch Still Broken.command",
                "Open Python Project.command",
                "Run Developer Study.command",
                "Replay GitHub Case.command",
                "workbench/box/Dockerfile",
                "workbench/box/.dockerignore",
                "web/dist/index.html",
                "web/dist/favicon.svg",
                "web/pnpm-lock.yaml",
                "stillbroken/runner/wheels.lock.json",
            }.issubset(lines)
        )
        for name in lines:
            if name not in ("web/dist/index.html", "web/dist/favicon.svg"):
                self.assertTrue(bundle.source_file(name).is_file())
        for pattern in (
            "workbench/**/*.py",
            "workbench/**/*.js",
            "workbench/**/*.css",
            "workbench/**/*.html",
            "workbench/**/*.json",
            "workbench/**/*.txt",
            "benchmarks/repository/**/*.py",
            "benchmarks/repository/**/*.json",
            "benchmarks/repository/**/*.txt",
            "benchmarks/repository/**/*.md",
            "benchmarks/followup/**/*.py",
            "benchmarks/followup/**/*.json",
            "benchmarks/followup/**/*.md",
            "benchmarks/assistance/**/*.py",
            "benchmarks/assistance/**/*.json",
            "benchmarks/assistance/**/*.md",
            "benchmarks/grounding/**/*.py",
            "benchmarks/grounding/**/*.json",
            "benchmarks/grounding/**/*.md",
            "stillbroken/**/*.py",
            "stillbroken/lab/*.lock.json",
            "benchmarks/coverage*.json",
            "benchmarks/archive/coverage-*/**/*.py",
            "benchmarks/archive/coverage-*/**/*.json",
            "benchmarks/sampling/coverage-*.*",
            "benchmarks/*.py",
            "tests/test_*.py",
            "scripts/*.py",
            "native/*.swift",
            "scripts/*.sh",
            "web/src/*.*",
            "web/tour/*.*",
            "web/tests/*.mjs",
            "web/demo/*.*",
            "docs/*.md",
            "docs/*-notices.txt",
            "docs/images/*.png",
        ):
            for path in bundle.ROOT.glob(pattern):
                name = path.relative_to(bundle.ROOT).as_posix()
                if bundle.local_benchmark_copy(name):
                    # A numbered conflict copy is local work. The canonical
                    # study must still be present and covered by this check.
                    self.assertNotIn(name, lines)
                    canonical = name.rsplit(" ", 1)[0] + ".json"
                    self.assertIn(canonical, lines)
                    self.assertTrue((bundle.ROOT / canonical).is_file())
                    with self.assertRaises(ValueError):
                        bundle.source_file(name)
                elif not path.name.startswith("."):
                    self.assertIn(name, lines)

    def test_local_markdown_links_resolve_inside_the_bundle(self):
        # Check the shipped paths, including directories. A local cache could
        # otherwise make a link look usable on the development machine only.
        files = {
            (bundle.ROOT / path).resolve()
            for path in bundle.CONTENTS.read_text(encoding="utf-8").splitlines()
        }
        targets = files | {
            parent for file in files for parent in file.parents if parent.is_relative_to(bundle.ROOT)
        }
        markdown = {p: p.read_text(encoding="utf-8") for p in files if p.suffix == ".md"}
        for source, body in markdown.items():
            self.assertEqual(body.count("<details>"), body.count("</details>"), str(source))
            for match in re.finditer(r"\]\((<.+?>|[^) \n]+)(?: [^)]+)?\)", body):
                dest = match[1].strip("<>")
                url = urlsplit(dest)
                if url.scheme or url.netloc:
                    continue
                target = (source.parent / unquote(url.path)).resolve() if url.path else source
                with self.subTest(source=str(source.relative_to(bundle.ROOT)), link=dest):
                    self.assertTrue(dest and target in targets, "Destination missing from offline bundle")
                    if target in markdown and url.fragment:
                        headings = re.findall("^#+ (.+)$", markdown[target], re.MULTILINE)
                        anchors = {
                            re.sub(r"[^\w \-]", "", name).lower().replace(" ", "-") for name in headings
                        }
                        anchors.update(
                            re.findall(r'<(?:a|div) [^>]*(?:id|name)="([^"]+)"', markdown[target])
                        )
                        self.assertIn(unquote(url.fragment), anchors)

    def test_formatter_preserves_only_the_pinned_python_sources(self):
        # Formatting the model in place would invalidate a prospective study.
        root = bundle.ROOT
        config = tomllib.loads((root / "ruff.toml").read_text(encoding="utf-8"))
        self.assertTrue(config["force-exclude"])
        pins = set()
        for pattern, field in (("*-freeze.json", "files"), ("archive/v1*.json", "source_sha256")):
            for manifest in (root / "benchmarks").glob(pattern):
                sources = json.loads(manifest.read_bytes())[field]
                pins.update(name for name in sources if name.endswith(".py"))
        for manifest in (root / "benchmarks").glob("coverage-*-lock.json"):
            historical = root / "benchmarks/archive" / manifest.name.removesuffix("-lock.json")
            for name in json.loads(manifest.read_bytes())["files"]:
                if name.endswith(".py"):
                    copy = historical / name
                    pins.add(copy.relative_to(root).as_posix() if copy.is_file() else name)
        current = root / "benchmarks/repository"
        protocol = json.loads((current / "trial.lock.json").read_bytes())
        pins.update(name for name in protocol["sources"] if name.endswith(".py"))
        sample = json.loads((current / "sampling/freeze.json").read_bytes())
        pins.update(
            "benchmarks/repository/sampling/" + name for name in sample["sha256"] if name.endswith(".py")
        )
        structured = root / "benchmarks/followup/structured"
        recorded = json.loads((structured / "freeze.json").read_bytes())
        pins.update(
            "benchmarks/followup/structured/" + name
            for name in recorded["sha256"]
            if name.endswith(".py") and (structured / name).is_file()
        )
        trial = root / "benchmarks/grounding"
        for planner in (*trial.rglob("planner.json"), trial / "editor/lock.json"):
            policy = json.loads(planner.read_bytes())["policy"]
            pins.update(name for name in policy["sources"] if name.endswith(".py"))
        pins.add("workbench/frozen_wheels_f.py")
        self.assertEqual(sorted(pins), config["format"]["exclude"])

    def test_no_local_state_or_path_aliases(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            with patch.object(bundle, "ROOT", root):
                for name in (
                    ".env",
                    ".work/native/other",
                    "benchmarks/coverage-local 2.json",
                    "dist/final.txt",
                    ".git/config",
                    "web/node_modules/test.js",
                    "web/.env.local",
                    "web/dist/assets/extra.js",
                ):
                    path = root / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"local")
                    with self.assertRaises(ValueError):
                        bundle.source_file(name)
                (root / "one").write_bytes(b"safe")
                (root / "alias").symlink_to(root / "one")
                self.assertEqual(bundle.source_file("one").read_bytes(), b"safe")
                for name in ("alias", "./one", "web/../one", str(root / "one"), "", "one/"):
                    with self.assertRaises(ValueError):
                        bundle.source_file(name)

    def test_archive_rebuild_uses_lexical_order_and_preserves_executable(self):
        items = {
            "web/index.html": b"one",
            "Launch Still Broken.command": b"two",
            "scripts/build.sh": b"three",
        }
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "packed file.zip"
            bundle.build(path, items)
            first = path.read_bytes()
            bundle.build(path, dict(reversed(list(items.items()))))
            self.assertEqual(first, path.read_bytes())
            with ZipFile(path) as packed:
                self.assertEqual(packed.namelist(), [bundle.PREFIX + k for k in sorted(items)])
                for name in items:
                    info = packed.getinfo(bundle.PREFIX + name)
                    self.assertEqual(
                        S_IMODE(info.external_attr >> 16), 0o644 if name.endswith("html") else 0o755
                    )
            with self.assertRaises(ValueError):
                bundle.verify(path, {**items, "web/index.html": b"bad"})
            with self.assertRaises(ValueError):
                bundle.verify(path, {"web/index.html": b"one"})

    def test_stale_or_missing_lazy_chunks_fail_the_build(self):
        entry = "web/dist/assets/index-X.js"
        files = {
            "web/dist/index.html": b"index-X.js",
            "web/dist/favicon.svg": b"icon",
            entry: (
                b"Benchmarks-B.js Pilot-A.js Pilot-Y.css index-Z.css "
                b"geist-mono-latin-wght-normal-x.woff2 geist-latin-wght-normal-y.woff2"
            ),
        }
        for key in files[entry].decode().split():
            files["web/dist/assets/" + key] = b""
        bundle.check_assets(files)
        files["web/dist/assets/Benchmarks-B.js"] = b"import('./assisted-C.js')"
        with self.assertRaisesRegex(ValueError, "Missing UI asset.*assisted-C"):
            bundle.check_assets(files)
        files["web/dist/assets/assisted-C.js"] = b"import('./Benchmarks-B.js')"
        bundle.check_assets(files)
        with self.assertRaisesRegex(ValueError, "Stale UI asset"):
            bundle.check_assets(
                {
                    **files,
                    "web/dist/assets/index-OLD.js": b"import('./verified-old.js')",
                    "web/dist/assets/verified-old.js": b"import('./index-OLD.js')",
                }
            )
        with self.assertRaises(ValueError):
            bundle.check_assets({**files, "web/dist/assets/index-OLD.js": b"stale"})
        del files["web/dist/assets/Pilot-A.js"]
        with self.assertRaises(ValueError):
            bundle.check_assets(files)
