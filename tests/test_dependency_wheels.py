"""All wheels, metadata and checkout sources here are invented locally."""

from __future__ import annotations

import base64
from dataclasses import FrozenInstanceError
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile
import zlib

from workbench import checkout_support, dependency_wheels as wheels, index, isolate, regression


SOURCES = {
    "mintfactor/__init__.py": b"from ._math import triple\n",
    "mintfactor/_math.py": b"def triple(n): return n * 3\n",
}
API = "from mintfactor import triple\ndef scale(n): return triple(n)\n"
PREFIX = "mint_factor-1.2.dist-info/"
SPEC = {"module": "units.api", "function": "scale", "args": [7], "kwargs": {}}


def wheel(
    folder,
    sources=None,
    *,
    dist="mint_factor",
    tag="py3-none-any",
    change=None,
    comment=b"",
    extra=None,
    compression=zipfile.ZIP_DEFLATED,
    mode=stat.S_IFREG | 0o644,
):
    prefix = f"{dist}-1.2.dist-info/"
    path = folder / f"{dist}-1.2-{tag}.whl"
    tags = ["py2-none-any", "py3-none-any"] if tag == "py2.py3-none-any" else [tag]
    members = {
        **(SOURCES if sources is None else sources),
        prefix + "WHEEL": (
            "Wheel-Version: 1.0\nRoot-Is-Purelib: true\n" + "".join(f"Tag: {item}\n" for item in tags)
        ).encode(),
        prefix + "METADATA": (
            f"Metadata-Version: 2.4\nName: {dist.replace('_', '-')}\nVersion: 1.2\n"
            "Requires-Python: >=3.8,!=3.9.*,<4\n\nAn invented package.\n"
        ).encode(),
    }
    record = prefix + "RECORD"
    rows = []
    for name, data in members.items():
        checksum = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
        rows.append(f"{name},sha256={checksum},{len(data)}\n")
    members[record] = ("".join(rows) + record + ",,\n").encode()
    if change:
        change(members)
    with zipfile.ZipFile(path, "w") as archive:
        archive.comment = comment
        for name, data in members.items():
            entry = zipfile.ZipInfo(name)
            entry.external_attr = mode << 16
            archive.writestr(entry, data, compress_type=compression)
        if extra:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr(*extra)
    return path


def snapshot(extra=None):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        files = {
            "src/units/__init__.py": 'from ._version import __version__\n__all__ = ["__version__"]\n',
            "src/units/api.py": API,
            "tests/test_units.py": "def test_scale(): pass\n",
            **(extra or {}),
        }
        for name, body in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        return index.scan(root)


class DependencyWheelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = snapshot()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def reject(self, *paths):
        with self.assertRaises(ValueError) as caught:
            wheels.read(paths)
        message = str(caught.exception)
        self.assertTrue(message.isprintable() and 1 <= len(message) <= 160)
        self.assertNotIn(str(self.root), message)
        self.assertNotIn("private_marker", message)

    def test_opt_in_only_and_no_repeated_injection(self):
        empty = wheels.read(())
        self.assertFalse(empty)
        self.assertEqual(empty.info(), [])
        self.assertIs(wheels.prepare(self.original, empty), self.original)
        for invalid in (None, "", "wheel.whl", self.root, [None]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                wheels.read(invalid)
        bundle = wheels.read([wheel(self.root)])
        self.assertTrue(bundle)
        applied = wheels.prepare(self.original, bundle)
        self.assertIs(wheels.prepare(applied, empty), applied)
        with self.assertRaises(ValueError):
            wheels.prepare(applied, bundle)

    def test_sources_are_frozen_once_and_invisible_to_retrieval(self):
        archive = wheel(
            self.root,
            {
                **SOURCES,
                "mintfactor/py.typed": b"",
                "mintfactor/_math.pyi": b"",
                PREFIX + "licenses/LICENSE.txt": b"Example\n",
                PREFIX + "pbr.json": b"{}",
                PREFIX + "metadata.json": b"{}",
                PREFIX + "DESCRIPTION.rst": b"Invented dependency\n",
            },
        )
        checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
        with (
            patch.object(zipfile.ZipFile, "extractall", side_effect=AssertionError),
            patch.object(zipfile.ZipFile, "extract", side_effect=AssertionError),
        ):
            bundle = wheels.read([str(archive)])
        self.assertEqual(list(self.root.iterdir()), [archive])
        archive.unlink()
        snap = self.original
        previous = snap.info()
        assisted = wheels.prepare(snap, bundle)
        self.assertEqual(snap.info(), previous)
        self.assertEqual(assisted.files, {**snap.files, **SOURCES})
        self.assertEqual(assisted.source("src/units/api.py", 1, 4), API)
        self.assertEqual(assisted.source("mintfactor/_math.py", 1, 4), "")
        self.assertEqual(assisted.symbols, snap.symbols)
        self.assertEqual(assisted.search("triple"), snap.search("triple"))
        self.assertEqual(assisted.info()["original_digest"], snap.digest)
        self.assertEqual(assisted.info()["files"], previous["files"] + 2)
        count = sum(map(len, SOURCES.values()))
        self.assertEqual(assisted.info()["bytes"], previous["bytes"] + count)
        self.assertEqual(assisted.info()["dependency_wheels"], 1)
        self.assertNotIn("mintfactor", sys.modules)
        self.assertNotIn(str(self.root), repr(bundle) + json.dumps(bundle.info()))
        bundle.info()[0].clear()
        self.assertEqual(
            bundle.info(), [{"filename": archive.name, "sha256": checksum, "files": 2, "bytes": count}]
        )
        with self.assertRaises(TypeError):
            assisted.files["anything.py"] = b""
        with self.assertRaises(FrozenInstanceError):
            bundle._wheels = ()
        with self.assertRaises(TypeError):
            bundle._wheels[0].files["anything.py"] = b""

    def test_digest_binds_archive_bytes_and_checkout_in_canonical_order(self):
        second = wheel(
            self.root, {"alpha.py": b"raise AssertionError\n"}, dist="alpha", tag="py2.py3-none-any"
        )
        first = wheel(self.root)
        bundle = wheels.read([first, second])
        self.assertEqual([info["filename"] for info in bundle.info()], [second.name, first.name])
        snap = self.original
        assisted = wheels.prepare(snap, bundle)
        self.assertNotEqual(assisted.digest, snap.digest)
        self.assertEqual(assisted.digest, wheels.prepare(snap, wheels.read([second, first])).digest)
        self.assertNotEqual(
            assisted.digest, wheels.prepare(snapshot({"other.py": "# edit\n"}), bundle).digest
        )
        wheel(self.root, comment=b"same Python, different archive")
        repacked = wheels.prepare(snap, wheels.read([first, second]))
        self.assertEqual(repacked.files, assisted.files)
        self.assertNotEqual(repacked.digest, assisted.digest)
        self.assertEqual(wheels.prepare(snap, bundle).digest, assisted.digest)

    def test_version_file_support_and_regression_harness_compose(self):
        support = checkout_support.prepare(self.original, version_files=True)
        self.assertTrue(support.caveated)
        bundle = wheels.read([wheel(self.root)])
        assisted = wheels.prepare(support.snapshot, bundle)
        self.assertNotEqual(assisted.digest, support.snapshot.digest)
        self.assertNotEqual(assisted.digest, wheels.prepare(self.original, bundle).digest)
        self.assertEqual(assisted.info()["original_digest"], self.original.digest)
        self.assertEqual(assisted.info()["compatibility_version_file"], "units/_version.py")
        test = regression.artifact(SPEC, {"status": "ok", "value": 21})
        files, spec = regression.trial(assisted.files, test)
        self.assertEqual(isolate._source_files(files, spec["module"]), files)

    def test_rejects_local_links_aliases_non_files_and_oversize_input(self):
        path = wheel(self.root)
        self.reject(path, path)
        self.reject(self.root / "private_marker-1-py3-none-any.whl")
        folder = self.root / "folder-1-py3-none-any.whl"
        folder.mkdir()
        self.reject(folder)
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        self.reject(alias / path.name)
        link = folder / path.name
        link.symlink_to(path)
        self.reject(link)
        link.unlink()
        os.link(path, link)
        self.reject(link)
        link.unlink()
        with path.open("ab") as stream:
            stream.truncate(wheels.MAX_ARCHIVE_BYTES + 1)
        self.reject(path)

    def test_invalid_archive_containers_and_member_types(self):
        path = wheel(self.root, compression=zipfile.ZIP_STORED)
        body = path.read_bytes()
        for damaged in (
            b"",
            b"private_marker",
            body[:-10],
            body + b"trailing",
            body + body,
            body[:8] + b"\x08" + body[9:],  # Local compression disagrees with directory.
            body[:22] + b"\x01" + body[23:],  # Local length disagrees with directory.
            body.replace(b"triple", b"broken", 1),
            body.replace(b"_math.py", b"_mat\x00.py"),
        ):
            path.write_bytes(damaged)
            self.reject(path)
        self.reject(wheel(self.root, compression=zipfile.ZIP_BZIP2))
        self.reject(wheel(self.root, mode=stat.S_IFLNK | 0o777))
        self.reject(wheel(self.root, mode=stat.S_IFIFO | 0o644))
        self.reject(wheel(self.root, extra=("mintfactor/_math.py", b"")))
        self.reject(wheel(self.root, extra=("MintFactor/", b"")))
        self.reject(wheel(self.root, {}))

    def test_short_size_and_checksum_cannot_hide_extra_expanded_bytes(self):
        name = "mintfactor/__init__.py"

        def append_after_record(members):
            members[name] += b"x" * 65_536

        path = wheel(self.root, change=append_after_record)
        raw = bytearray(path.read_bytes())
        # Give both copies of the first ZIP header the size and checksum
        # of the valid prefix, which is also what RECORD describes.
        directory = raw.index(b"PK\x01\x02")
        for offset in (14, directory + 16):
            raw[offset : offset + 4] = zlib.crc32(SOURCES[name]).to_bytes(4, "little")
            raw[offset + 8 : offset + 12] = len(SOURCES[name]).to_bytes(4, "little")
        path.write_bytes(raw)
        self.reject(path)

    def test_rejects_unsafe_paths_scripts_binaries_and_source_encodings(self):
        for name in (
            "/private_marker.py",
            "../private_marker.py",
            "pkg/../../bad.py",
            "pkg/./leaf.py",
            "pkg//leaf.py",
            "pkg\\leaf.py",
            "C:/pkg.py",
            "pkg/.hidden.py",
            "pkg/class.py",
            "pkg/__pycache__/leaf.py",
            "tools/run.py",
            "pkg/__main__.py",
            "setup.py",
            "mint_factor-1.2.data/scripts/start.py",
            "pkg/hook.pth",
            "hook.PTH",
            "plugin.pyd",
            "pkg/native.so",
            "pkg/stale.pyc",
            "pkg/unknown.dat",
            PREFIX + "entry_points.txt",
            PREFIX + "licenses/secret.dll",
            "αlpha.py",
            "foo-bar.py",
        ):
            with self.subTest(name=name):
                self.reject(wheel(self.root, {**SOURCES, name: b""}))
        for data in (
            b"\xff\n",
            b"\x00",
            b"\x7fELF",
            b"# coding: latin-1\n",
            b'password = "private_marker"\n',
        ):
            with self.subTest(data=data):
                self.reject(wheel(self.root, {"bad.py": data}))

    def test_rejects_ambiguous_providers_and_reserved_imports(self):
        for name in (
            "Json.py",
            "SYS/leaf.py",
            "sitecustomize.py",
            "usercustomize.py",
            "probe_worker.py",
            "workbench/fake.py",
            "test_regression_abcdef.py",
            "__init__.py",
            "mintfactor.py",
            "MintFactor/other.py",
            "mintfactor/_Math.py",
            "mintfactor/_math/__init__.py",
            "mintfactor/_math/leaf.py",
        ):
            with self.subTest(name=name):
                self.reject(wheel(self.root, {**SOURCES, name: b""}))
        path = wheel(self.root)
        self.reject(path, wheel(self.root, {"different.py": b""}, dist="Mint.Factor"))
        self.reject(path, wheel(self.root, {"MINTFACTOR/leaf.py": b""}, dist="other"))
        namespace = snapshot({"src/solar/stats.py": "def statistic(): pass\n", "src/elsewhere.py": ""})
        for name in (
            "units.py",
            "Units/other.py",
            "solar/__init__.py",
            "solar/other.py",
            "Elsewhere/sub.py",
        ):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "conflicts"):
                wheels.prepare(namespace, wheels.read([wheel(self.root, {name: b""})]))

    def test_required_metadata_and_tags(self):
        for tag in ("py2-none-any", "cp312-none-any", "py3-abi3-any", "py3-none-linux_x86_64"):
            with self.subTest(tag=tag):
                self.reject(wheel(self.root, tag=tag))
        for part in ("METADATA", "RECORD", "WHEEL"):
            self.reject(wheel(self.root, change=lambda members: members.pop(PREFIX + part)))
        for part, old, new in (
            ("WHEEL", b"1.0", b"2.0"),
            ("WHEEL", b"true", b"false"),
            ("WHEEL", b"py3-none-any", b"py2-none-any"),
            ("WHEEL", b"Tag:", b"Root-Is-Purelib: true\nTag:"),
            ("METADATA", b"mint-factor", b"other"),
            ("METADATA", b"1.2", b"1.3"),
            ("METADATA", b">=3.8", b">=4.1"),
            ("METADATA", b">=3.8", b"!=3.*"),
            ("METADATA", b">=3.8", b"~=3"),
            ("METADATA", b">=3.8", b"invalid"),
        ):

            def change(members):
                members[PREFIX + part] = members[PREFIX + part].replace(old, new)

            with self.subTest(part=part, new=new), self.assertRaisesRegex(ValueError, "METADATA|version"):
                wheels.read([wheel(self.root, change=change)])

    def test_record_requires_one_verified_inventory(self):
        def tamper(members):
            members["mintfactor/_math.py"] = b"def triple(n): return n * 8\n"

        self.reject(wheel(self.root, change=tamper))
        for edit in (
            lambda row: row.replace(b"sha256=", b"md5="),
            lambda row: b"",
            lambda row: row + row,
            lambda row: row.rsplit(b",", 1)[0] + b",0\n",
            lambda row: row.replace(b"mintfactor", b"private_marker"),
        ):

            def change(members):
                name = PREFIX + "RECORD"
                rows = members[name].splitlines(keepends=True)
                members[name] = edit(rows[0]) + b"".join(rows[1:])

            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, "RECORD"):
                wheels.read([wheel(self.root, change=change)])

    def test_limits_apply_to_archives_the_combined_index_and_worker_with_harness(self):
        self.reject(wheel(self.root, {"huge.py": b"x" * (index.MAX_FILE_BYTES + 1)}))
        first = wheel(self.root)
        second = wheel(self.root, {"other.py": b""}, dist="other")
        self.reject(*([first] * (wheels.MAX_WHEELS + 1)))
        with patch.object(wheels, "MAX_MEMBERS", 8):
            self.reject(first, second)
        with zipfile.ZipFile(first) as archive:
            expanded = sum(item.file_size for item in archive.infolist())
        with patch.object(wheels, "MAX_EXPANDED_BYTES", expanded):
            self.reject(first, second)
        bundle = wheels.read([first])
        snap = self.original
        staged = wheels.prepare(snap, bundle)
        info = staged.info()
        for module, key, limit in (
            (index, "MAX_FILES", info["files"]),
            (index, "MAX_BYTES", info["bytes"]),
            (isolate, "MAX_FILES", info["files"]),
            (isolate, "MAX_BYTES", info["bytes"] + 12),
            (isolate, "MAX_FILE_BYTES", 1),
        ):
            with (
                self.subTest(module=module, key=key),
                patch.object(module, key, limit),
                self.assertRaises(ValueError),
            ):
                wheels.prepare(snap, bundle)

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Requires the isolated probe"
    )
    def test_invented_dependency_is_visible_only_in_the_isolated_run(self):
        snap = snapshot({"src/units/_version.py": '__version__ = "1"\n'})
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        self.assertEqual(
            isolate.run(snap.files, SPEC, backend=backend).get("detail"), "Package import failed."
        )
        assisted = wheels.prepare(snap, wheels.read([wheel(self.root)]))
        self.assertEqual(isolate.run(assisted.files, SPEC, backend=backend).get("value"), 21)
        test = regression.artifact(SPEC, {"status": "ok", "value": 21})
        self.assertEqual(
            isolate.run(*regression.trial(assisted.files, test), backend=backend)["status"], "ok"
        )
        self.assertNotIn("mintfactor", sys.modules)
