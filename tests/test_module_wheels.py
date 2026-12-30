"""Only synthetic wheel archives. All optional execution uses isolated workers."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

from tests.test_dependency_wheels import PREFIX, SOURCES, SPEC, snapshot, wheel
from workbench import checkout_support, dependency_wheels as wheels, isolate, regression


ENTRY = PREFIX + "entry_points.txt"
AUTHORS = PREFIX + "AUTHORS"
MAIN = "mintfactor/__main__.py"
SCRIPT = "mint_factor-1.2.data/scripts/mint_factor"
CONSOLE = b"[console_scripts]\nmint = mintfactor.__main__:main\n"
LAUNCHER = b"def main(): raise AssertionError('never invoke a launcher')\n"
CREDITS = b"Author credits\nRen\xe9\n"
COMMAND = b"#!python\nfrom mint_factor import run\nrun()\n"
MODULE = {"mint_factor.py": b"def run(): return 7\n"}
PACKAGE = {**SOURCES, ENTRY: CONSOLE, MAIN: LAUNCHER, AUTHORS: CREDITS}
ENV = b"#!/usr/bin/env python\n" + LAUNCHER
README = "mintfactor/README"
DOCUMENTS = {
    README: "A résumé of the API\n".encode(),
    "mintfactor/LICENSE": b"Example license text\r\n",
    "mintfactor/CHANGES": b"Release history\n\tFirst release\n",
}
DOCUMENTED = {**PACKAGE, **DOCUMENTS, MAIN: ENV}


class ModuleWheels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = snapshot()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def reject(self, sources, **options):
        path = wheel(self.root, sources, **options)
        with self.assertRaises(ValueError) as caught:
            wheels.read([path], modules_only=True)
        message = str(caught.exception)
        self.assertTrue(0 < len(message) <= 160 and message.isprintable())
        self.assertNotIn(str(self.root), message)
        self.assertNotIn("private_marker", message)

    def test_legacy_command_package_must_be_a_passive_reexport(self):
        init = "mintfactor/scripts/__init__.py"
        alias = "mintfactor/scripts/mintfactor.py"
        body = b'"""Old command.\n"""\n# Backward compatible\n__all__ = ["triple"]\nfrom mintfactor._math import triple\n'
        data = {
            **SOURCES,
            ENTRY: b"[console_scripts]\nmint=mintfactor._math:triple\n",
            init: b"",
            alias: body,
        }
        path = wheel(self.root, data)
        with self.assertRaises(ValueError):
            wheels.read([path])
        accepted = wheels.read([path], modules_only=True)
        self.assertEqual(accepted.info()[0]["omissions"]["legacy_command"], 2)
        self.assertEqual(accepted.info()[0]["omitted"], 3)
        self.assertEqual(
            set(wheels.prepare(self.base, accepted).files), set(self.base.files) | set(SOURCES)
        )

        # Both files stay in RECORD, nowhere in the staged snapshot.
        def tamper(members):
            members[alias] += b"\n"

        self.reject(data, change=tamper)
        self.reject(data, mode=stat.S_IFREG | 0o755)
        for drop in (init, alias, ENTRY, "mintfactor/__init__.py", "mintfactor/_math.py"):
            with self.subTest(drop=drop):
                self.reject({k: v for k, v in data.items() if k != drop})
        for changes in (
            {init: b"\n"},
            {alias: body + b"main()\n"},
            {alias: b"from elsewhere import triple\n"},
            {alias: b"from mintfactor._math import other\n"},
            {alias: b"from mintfactor._math import *\n"},
            {alias: b"from mintfactor._math import triple as short\n"},
            {alias: b"from mintfactor._math import triple, triple\n"},
            {alias: b"from mintfactor._math import triple; main()\n"},
            {alias: b"#!python\n" + body},
            {alias: body.replace(b'"triple"', b'"extra"')},
            {alias: body.replace(b"Old", b"Old\x00")},
            {alias: b"#" * 4097 + b"\n" + body},
            {"mintfactor/scripts/extra.py": b""},
            {"mintfactor/Scripts.py": b""},
            {"mintfactor/scripts.pyi": b""},
            {"second/__init__.py": b""},
        ):
            with self.subTest(name=next(iter(changes))):
                self.reject({**data, **changes})

    def test_strict_mode_preserves_identity_and_fields_even_for_clean_wheels(self):
        path = wheel(self.root)
        default = wheels.read([path])
        explicit = wheels.read([path], modules_only=False)
        opted = wheels.read([path], modules_only=True)
        self.assertFalse(default.modules_only)
        self.assertTrue(opted.modules_only)
        self.assertEqual(default.info(), explicit.info())
        self.assertEqual(set(default.info()[0]), {"filename", "sha256", "files", "bytes"})
        self.assertEqual(opted.info()[0]["omitted"], 0)
        self.assertNotIn("documentation", opted.info()[0]["omissions"])
        self.assertTrue(opted.info()[0]["modules_only"])
        expected = hashlib.sha256(b"still-broken/dependency-wheels/v1\0")
        expected.update(bytes.fromhex(self.base.digest))
        expected.update(path.name.encode() + b"\0")
        expected.update(hashlib.sha256(path.read_bytes()).digest())
        ordinary = wheels.prepare(self.base, default)
        alt = wheels.prepare(self.base, opted)
        self.assertEqual(ordinary.digest, expected.hexdigest())
        self.assertNotEqual(ordinary.digest, alt.digest)
        self.assertEqual(ordinary.files, alt.files)
        self.assertEqual(ordinary.digest, wheels.prepare(self.base, explicit).digest)
        self.assertIs(wheels.prepare(self.base, wheels.read([], modules_only=True)), self.base)
        for value in (None, "yes", "false", 0, 1, [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                wheels.read([path], modules_only=value)
        with self.assertRaises(TypeError):
            wheels.read([path], True)
        with self.assertRaises(ValueError):
            wheels.prepare(self.base, replace(opted, modules_only=False))

    def test_verify_without_extracting_parsing_importing_or_staging_launchers(self):
        path = wheel(self.root, PACKAGE)
        with self.assertRaises(ValueError):
            wheels.read([path])
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        with (
            patch.object(zipfile.ZipFile, "extract", side_effect=AssertionError),
            patch.object(zipfile.ZipFile, "extractall", side_effect=AssertionError),
            patch("ast.parse", side_effect=AssertionError),
            patch("importlib.import_module", side_effect=AssertionError),
            patch.object(isolate, "run", side_effect=AssertionError),
        ):
            bundle = wheels.read([path], modules_only=True)
            path.unlink()
            trial = wheels.prepare(self.base, bundle)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(trial.files, {**self.base.files, **SOURCES})
        self.assertEqual(trial.symbols, self.base.symbols)
        self.assertEqual(trial.search("triple"), self.base.search("triple"))
        self.assertEqual(isolate._source_files(trial.files, SPEC["module"]), trial.files)
        self.assertNotIn("mintfactor", sys.modules)
        row = bundle.info()[0]
        self.assertEqual(row["sha256"], sha)
        self.assertEqual((row["files"], row["bytes"]), (2, sum(map(len, SOURCES.values()))))
        self.assertEqual(row["omitted"], 3)
        self.assertEqual(row["omissions"], dict(entry_points=1, authors=1, package_main=1, script=0))
        public = json.dumps(row) + repr(bundle)
        for forbidden in (str(self.root), ENTRY, AUTHORS, MAIN, "never invoke", "Author credits"):
            self.assertNotIn(forbidden, public)
        row["omissions"].clear()
        self.assertEqual(bundle.info()[0]["omissions"]["authors"], 1)

    def test_single_command_metadata_or_python_script_can_be_omitted_independently(self):
        sources = {**SOURCES, ENTRY: b"[console_scripts]\r\nmint=mintfactor._math:triple\r\n\r\n"}
        for archive, expected, kind in (
            (sources, SOURCES, "entry_points"),
            ({**SOURCES, MAIN: LAUNCHER}, SOURCES, "package_main"),
            ({**SOURCES, MAIN: ENV}, SOURCES, "package_main"),
            ({**SOURCES, README: DOCUMENTS[README]}, SOURCES, "documentation"),
            ({**SOURCES, AUTHORS: CREDITS}, SOURCES, "authors"),
            ({**MODULE, SCRIPT: COMMAND}, MODULE, "script"),
        ):
            with self.subTest(kind=kind):
                path = wheel(self.root, archive)
                with self.assertRaises(ValueError):
                    wheels.read([path])
                bundle = wheels.read([path], modules_only=True)
                self.assertEqual(wheels.prepare(self.base, bundle).files, {**self.base.files, **expected})
                self.assertEqual(bundle.info()[0]["omissions"][kind], 1)
                self.assertEqual(bundle.info()[0]["omitted"], 1)

    def test_documentation_and_env_launchers_are_verified_but_never_included(self):
        path = wheel(self.root, DOCUMENTED)
        with self.assertRaises(ValueError):
            wheels.read([path], modules_only=False)
        with (
            patch.object(zipfile.ZipFile, "extract", side_effect=AssertionError),
            patch.object(zipfile.ZipFile, "extractall", side_effect=AssertionError),
            patch("ast.parse", side_effect=AssertionError),
            patch("importlib.import_module", side_effect=AssertionError),
            patch.object(isolate, "run", side_effect=AssertionError),
        ):
            bundle = wheels.read([path], modules_only=True)
            trial = wheels.prepare(self.base, bundle)
        self.assertEqual(trial.files, {**self.base.files, **SOURCES})
        self.assertEqual(trial.symbols, self.base.symbols)
        self.assertEqual(bundle._wheels[0].files, SOURCES)
        row = bundle.info()[0]
        self.assertEqual(row["omitted"], 6)
        self.assertEqual(
            row["omissions"], dict(entry_points=1, authors=1, package_main=1, script=0, documentation=3)
        )
        self.assertEqual(row["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(row["bytes"], sum(map(len, SOURCES.values())))
        visible = json.dumps(row, ensure_ascii=False) + repr(bundle)
        for marker in (*DOCUMENTS, str(self.root), "résumé", "/usr/bin/env", "never invoke"):
            self.assertNotIn(marker, visible)
        wheel(self.root, {**DOCUMENTED, README: b"Another explanation\n"})
        revised = wheels.prepare(self.base, wheels.read([path], modules_only=True))
        self.assertEqual(trial.files, revised.files)
        self.assertNotEqual(trial.digest, revised.digest)

    def test_only_exact_env_python_package_launchers_are_recognized(self):
        for line_end in (b"\n", b"\r\n"):
            main = b"#!/usr/bin/env python" + line_end + LAUNCHER
            path = wheel(self.root, {MAIN: main, **SOURCES})
            bundle = wheels.read([path], modules_only=True)
            self.assertEqual(bundle._wheels[0].files, SOURCES)
            self.assertEqual(bundle.info()[0]["omissions"]["package_main"], 1)
        for header in (
            b"#!/usr/bin/env python3",
            b"#!/usr/bin/env python -S",
            b"#!/usr/bin/env -S python",
            b"#!/usr/bin/env  python",
            b"#!/usr/bin/env\tpython",
            b"#!/usr/bin/env python ",
            b"#!/usr/local/bin/env python",
            b"#!/usr/bin/python",
            b"#!/usr/bin/env sh",
            b"\xef\xbb\xbf#!/usr/bin/env python",
            b" #!/usr/bin/env python",
            b"#!/usr/bin/env python\r\r",
        ):
            with self.subTest(header=header):
                self.reject({**SOURCES, MAIN: header + b"\n" + LAUNCHER})
        self.reject({**PACKAGE, MAIN: b"#!/usr/bin/env python\n\t "})
        self.reject({**PACKAGE, MAIN: b"#!/usr/bin/env python\r" + LAUNCHER})
        self.reject({**PACKAGE, MAIN: b"#!/usr/bin/env python\n# coding: latin-1\n" + LAUNCHER})
        self.reject({**MODULE, SCRIPT: ENV})
        self.reject({**SOURCES, "mintfactor/sub/__main__.py": ENV})
        self.reject({"mintfactor/_math.py": b"", MAIN: ENV})

    def test_documentation_requires_one_unambiguous_package_root(self):
        for path in (
            "LICENSE",
            "README",
            "mintfactor/readme",
            "mintfactor/License",
            "mintfactor/Changes",
            "mintfactor/README.md",
            "mintfactor/README.txt",
            "mintfactor/LICENSE.rst",
            "mintfactor/OTHER",
            "mintfactor/README.pdf",
            "mintfactor/doc/README",
            "mintfactor/sub/CHANGES",
            "other/LICENSE",
            "MintFactor/README",
            PREFIX + "README",
            PREFIX + "CHANGES",
        ):
            with self.subTest(path=path):
                self.reject({**SOURCES, path: b"Some documentation\n"})
        self.reject({**DOCUMENTS, "mintfactor.py": b""})
        self.reject({**DOCUMENTS, "mintfactor/_math.py": b""})
        self.reject({**DOCUMENTED, "second/__init__.py": b""})
        self.reject({**DOCUMENTED, "mintfactor/readme.py": b""})
        self.reject({**DOCUMENTED, "mintfactor/README/nested.py": b""})
        self.reject({**DOCUMENTED, "mintfactor/readme/more.pyi": b""})
        self.reject(DOCUMENTED, extra=(README, DOCUMENTS[README]))
        self.reject(DOCUMENTED, extra=(README.lower(), DOCUMENTS[README]))
        for permission in (0o755, 0o4644, 0o2644, 0o1644):
            self.reject(DOCUMENTED, mode=stat.S_IFREG | permission)
        # Ordinary dist-info licenses keep their old validation and count.
        path = wheel(self.root, {**SOURCES, PREFIX + "LICENSE": b"License\n"})
        self.assertTrue(wheels.read([path]))
        self.assertEqual(wheels.read([path], modules_only=True).info()[0]["omitted"], 0)

    def test_documentation_is_bounded_printable_utf8_only(self):
        for body in (
            b"",
            b" \t\r\n ",
            b"1234",
            b"R\xe9sum\xe9",
            b"\xef\xbb\xbfREADME",
            b"\xff\xfecredits",
            b"\t#!/bin/sh\necho private_marker",
            ENV,
            b"%PDF-1.7\nDocument",
            b"%!PS-Adobe-3.0\nDocument",
            b"GIF89aMore",
            b"{\\rtf1 Example}",
            "Heading\u202eend".encode(),
            "é".encode() * 8193,
        ):
            with self.subTest(body=body[:32]):
                self.reject({**SOURCES, README: body})
        body = "é".encode() * 8192
        archive = wheel(self.root, {README: body, **SOURCES})
        self.assertEqual(wheels.read([archive], modules_only=True).info()[0]["omitted"], 1)

    def test_every_omission_remains_in_the_checked_record(self):
        for name, source, replacement in (
            (AUTHORS, PACKAGE, b"Author credits\nRen\xe8\n"),
            (MAIN, PACKAGE, LAUNCHER.replace(b"never", b"NEVER")),
            (ENTRY, PACKAGE, CONSOLE.replace(b"mint =", b"Mint =")),
            (SCRIPT, {**MODULE, SCRIPT: COMMAND}, COMMAND.replace(b"run()", b"RUN()")),
            (MAIN, DOCUMENTED, ENV.replace(b"never", b"NEVER")),
            *((name, DOCUMENTED, content + b"updated") for name, content in DOCUMENTS.items()),
        ):
            with self.subTest(name=name):

                def tamper(members):
                    members[name] = replacement

                with self.assertRaisesRegex(ValueError, "RECORD"):
                    wheels.read([wheel(self.root, source, change=tamper)], modules_only=True)

                def omit_row(members):
                    record = PREFIX + "RECORD"
                    members[record] = b"".join(
                        line
                        for line in members[record].splitlines(keepends=True)
                        if not line.startswith(name.encode() + b",")
                    )

                with self.assertRaisesRegex(ValueError, "RECORD"):
                    wheels.read([wheel(self.root, source, change=omit_row)], modules_only=True)

    def test_a_truncated_launcher_cannot_hide_bytes_past_the_recorded_size(self):
        def extend(members):
            members[MAIN] += b"x" * 65_536

        path = wheel(self.root, {MAIN: LAUNCHER, **SOURCES}, change=extend)
        raw = bytearray(path.read_bytes())
        directory = raw.index(b"PK\x01\x02")
        for offset in (14, directory + 16):
            raw[offset : offset + 4] = zlib.crc32(LAUNCHER).to_bytes(4, "little")
            raw[offset + 8 : offset + 12] = len(LAUNCHER).to_bytes(4, "little")
        path.write_bytes(raw)
        with self.assertRaises(ValueError):
            wheels.read([path], modules_only=True)

    def test_only_an_ordinary_file_may_be_ignored(self):
        for omitted, payload in (
            (MAIN, LAUNCHER),
            (ENTRY, CONSOLE),
            (AUTHORS, CREDITS),
            (SCRIPT, COMMAND),
            (README, DOCUMENTS[README]),
        ):
            # Keep RECORD valid. Only the entry type of the first, otherwise
            # admissible omitted file is different.
            source = MODULE if omitted == SCRIPT else PACKAGE
            path = wheel(self.root, {omitted: payload, **source})
            self.assertTrue(wheels.read([path], modules_only=True))
            original = path.read_bytes()
            directory = original.index(b"PK\x01\x02")
            for kind in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFDIR):
                altered = bytearray(original)
                altered[directory + 38 : directory + 42] = ((kind | 0o644) << 16).to_bytes(4, "little")
                path.write_bytes(altered)
                with self.subTest(name=omitted, kind=kind), self.assertRaises(ValueError):
                    wheels.read([path], modules_only=True)

    def test_changing_only_nonstaged_bytes_changes_the_execution_digest(self):
        path = wheel(self.root, PACKAGE)
        before = wheels.read([path], modules_only=True)
        wheel(self.root, {**PACKAGE, MAIN: LAUNCHER + b"# new launcher\n"})
        after = wheels.read([path], modules_only=True)
        a = wheels.prepare(self.base, before)
        b = wheels.prepare(self.base, after)
        self.assertEqual(a.files, b.files)
        self.assertNotEqual(a.digest, b.digest)
        self.assertNotEqual(before.info()[0]["sha256"], after.info()[0]["sha256"])
        second = wheel(self.root, {"second.py": b""}, dist="second")
        left = wheels.read([path, second], modules_only=True)
        right = wheels.read([second, path], modules_only=True)
        self.assertEqual(left.info(), right.info())
        self.assertEqual(wheels.prepare(self.base, left).digest, wheels.prepare(self.base, right).digest)
        self.assertEqual([entry["omitted"] for entry in left.info()], [3, 0])

    def test_entry_points_are_one_bounded_console_record_for_an_existing_module(self):
        for body in (
            b"",
            b"garbage",
            CONSOLE + b"[other]\np = mintfactor:main\n",
            CONSOLE + b"mint = mintfactor:main\n",
            CONSOLE + CONSOLE,
            CONSOLE.replace(b"console_scripts", b"gui_scripts"),
            CONSOLE.replace(b"mintfactor.__main__", b"unknown.module"),
            CONSOLE.replace(b"mint =", b"../path ="),
            CONSOLE.replace(b"main\n", b"main[extras]\n"),
            CONSOLE.replace(b"main\n", b"main; print(0)\n"),
            CONSOLE.replace(b"main\n", b"main\xff\n"),
            b"[console_scripts]\nmint =" + b" " * 4096 + b"mintfactor:main",
        ):
            with self.subTest(body=body[:70]):
                self.reject({**PACKAGE, ENTRY: body})
        self.reject({**SOURCES, ENTRY: CONSOLE})

    def test_only_exact_package_launchers_with_matching_parents(self):
        for path in (
            "__main__.py",
            "mintfactor/deeper/__main__.py",
            "mintfactor/__MAIN__.py",
            "other/__main__.py",
            "MintFactor/__main__.py",
            "mintfactor/sitecustomize.py",
            "mintfactor/usercustomize.py",
            "mintfactor/__main__.pyc",
            "mintfactor/start.pth",
            "mintfactor/native.so",
            "mintfactor/testdata.txt",
            "mintfactor/../other.py",
            PREFIX + "licenses/entry_points.txt",
            PREFIX + "Entry_Points.txt",
            PREFIX + "other/AUTHORS",
            PREFIX + "EXTRA",
            PREFIX + "metadata.bin",
        ):
            with self.subTest(path=path):
                self.reject({**SOURCES, path: LAUNCHER})
        self.reject({**PACKAGE, "mintfactor/__main__/child.py": b""})
        self.reject({**PACKAGE, "other/__init__.py": b"", "other/__main__.py": LAUNCHER})
        self.reject({**PACKAGE, "mintfactor.py": b""})
        self.reject({"mintfactor/_math.py": b"", MAIN: LAUNCHER})
        self.reject({**PACKAGE, "test_regression_xyz.py": b""})
        self.reject({**PACKAGE, "mintfactor/data.bin": b"binary"})

    def test_script_cannot_change_scheme_interpreter_or_target(self):
        for path in (
            "other-1.2.data/scripts/mint_factor",
            "mint_factor-2.0.data/scripts/mint_factor",
            "mint_factor-1.2.data/purelib/mint_factor",
            SCRIPT + ".py",
            SCRIPT + ".exe",
            SCRIPT + "/next",
            SCRIPT.replace("scripts/", "scripts/dir/"),
            SCRIPT.replace("scripts/", "scripts/../"),
            SCRIPT.replace("scripts/mint_factor", "scripts/other"),
        ):
            with self.subTest(path=path):
                self.reject({**MODULE, path: COMMAND})
        for data in (
            b"",
            b"#!python\n",
            b"#!/bin/sh\necho x",
            b"#!python -c\n0",
            b"#!python\n# coding: latin-1\n0",
        ):
            with self.subTest(data=data):
                self.reject({**MODULE, SCRIPT: data})
        self.reject({**SOURCES, SCRIPT: COMMAND})
        self.reject(
            {**MODULE, SCRIPT: COMMAND, ENTRY: b"[console_scripts]\nmint_factor = mint_factor:run\n"}
        )

    def test_no_relaxation_for_controls_binary_content_secrets_or_encoded_sources(self):
        for name, source, valid, limit in (
            (MAIN, SOURCES, LAUNCHER, 16 * 1024),
            (AUTHORS, SOURCES, CREDITS, 16 * 1024),
            (SCRIPT, MODULE, COMMAND, 8192),
            (README, SOURCES, DOCUMENTS[README], 16 * 1024),
        ):
            for suffix in (
                b"\x00",
                b"\x7fELF",
                b"\x01",
                b"\xc2\x85",
                b'\npassword = "private_marker"\n',
                b"x" * limit,
            ):
                with self.subTest(name=name, suffix=suffix[:40]):
                    self.reject({**source, name: valid + suffix})
        for name in (
            PREFIX + "licenses/AUTHORS",
            PREFIX + "AUTHORS.txt",
            PREFIX + "LICENSE",
            "mintfactor/extra.py",
        ):
            self.reject({**PACKAGE, name: CREDITS})
        self.reject({**PACKAGE, MAIN: b"# coding: latin-1\n"})
        self.reject({**PACKAGE, MAIN: b"#!/bin/sh\nexit 0\n"})
        self.reject({**PACKAGE, MAIN: b"\xef\xbb\xbf#!/bin/sh\nexit 0\n"})
        self.reject({**PACKAGE, MAIN: b"#!python\n"})
        self.reject({**PACKAGE, AUTHORS: b"\xff\xfecredits"})

    def test_omitted_entries_still_pay_all_archive_budgets_and_collisions(self):
        path = wheel(self.root, DOCUMENTED)
        with zipfile.ZipFile(path) as z:
            limit = sum(item.file_size for item in z.infolist()) - 1
            count = len(z.infolist()) - 1
        for key, cap in (
            ("MAX_MEMBERS", count),
            ("MAX_EXPANDED_BYTES", limit),
            ("MAX_ARCHIVE_BYTES", path.stat().st_size - 1),
        ):
            with patch.object(wheels, key, cap), self.assertRaises(ValueError):
                wheels.read([path], modules_only=True)
        self.reject(PACKAGE, extra=(MAIN, LAUNCHER))
        self.reject(PACKAGE, extra=(MAIN.upper(), LAUNCHER))
        self.reject(PACKAGE, mode=stat.S_IFLNK | 0o777)
        self.reject(PACKAGE, mode=stat.S_IFIFO | 0o644)
        self.reject(PACKAGE, compression=zipfile.ZIP_BZIP2)
        self.reject(PACKAGE, change=lambda members: members.pop(PREFIX + "WHEEL"))
        path = wheel(self.root, PACKAGE)
        second = wheel(self.root, {"MINTFACTOR/other.py": b""}, dist="secondary")
        with self.assertRaises(ValueError):
            wheels.read([path, second], modules_only=True)
        with self.assertRaises(ValueError):
            wheels.prepare(
                snapshot({"src/mintfactor/helper.py": ""}), wheels.read([path], modules_only=True)
            )

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated worker"
    )
    def test_sandbox_receives_only_the_same_importable_modules_and_test(self):
        bundle = wheels.read([wheel(self.root, DOCUMENTED)], modules_only=True)
        layer = checkout_support.prepare(self.base, version_files=True)
        trial = wheels.prepare(layer.snapshot, bundle)
        self.assertEqual(trial.files, {**layer.snapshot.files, **SOURCES})
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        self.assertEqual(isolate.run(trial.files, SPEC, backend=backend).get("value"), 21)
        test = regression.artifact(SPEC, {"status": "ok", "value": 21})
        staged, request = regression.trial(trial.files, test)
        self.assertEqual(set(staged) - set(trial.files), {test["filename"]})
        self.assertEqual(isolate.run(staged, request, backend=backend)["status"], "ok")
