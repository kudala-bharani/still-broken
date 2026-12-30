"""Import setup advice uses only the frozen source and never changes the check."""

from collections import Counter
from dataclasses import replace
import os
import subprocess
import unittest
from unittest.mock import patch

from workbench import index, isolate, probe_worker, projections, recovery, service, setup_guidance


def snapshot(sources, name="project"):
    data = {path: text.encode() for path, text in sources.items()}
    skipped = Counter()
    plan = index._plan(name, {path: len(value) for path, value in data.items()}, skipped)
    return index._snapshot(name, plan, {path: data[path] for path in plan}, skipped)


def project(before, after=None):
    return service.Project(before, after, False, "project", "before", "after" if after else None)


def operation(module):
    return {"module": module, "function": "spin", "args": [], "kwargs": {}}


def failed(detail=probe_worker.IMPORT):
    return {"stable": False, "attempts": [{"status": "error", "detail": detail}] * 2}


def explain(before, after=None, module="loom.api"):
    result = {"verdict": "inconclusive", "base": failed(), "target": failed() if after else None}
    return recovery.explain(result, project(before, after), operation(module), projections)


NESTED = {
    "src/__init__.py": '"""Project source."""\n',
    "src/loom/__init__.py": "from .api import spin",
    "src/loom/api.py": "from loom.thread import color\ndef spin(): return color",
    "src/loom/thread.py": "color = 'red'",
}
VERSIONED = {
    "loom/__init__.py": "from . import settings\nfrom ._version import __version__\nfrom .api import spin",
    "loom/settings.py": "from spool_extensions import extension",
    "loom/_version.py": "from importlib import metadata\n__version__ = metadata.version('loom')",
    "loom/api.py": "def spin(): return 1",
}
DIRECT = "from importlib.metadata import version\n__version__ = version(__name__)\ndel version"


class SetupGuidance(unittest.TestCase):
    def test_pair_is_a_manual_suggestion_and_preserves_the_measurement(self):
        before = snapshot(NESTED)
        after = snapshot({**NESTED, "src/loom/thread.py": "color = 'blue'"})
        initial = (before.digest, dict(before.files), after.digest, dict(after.files))
        chosen = project(before, after)
        spec = operation("src.loom.api")
        receipt = {"sha256": "original"}
        result = {"verdict": "inconclusive", "base": failed(), "target": failed(), "receipt": receipt}
        with (
            patch.object(service.checks, "run", return_value=result) as worker,
            patch.object(isolate, "run", side_effect=AssertionError("No retry")),
            patch("pathlib.Path.read_bytes", side_effect=AssertionError("No checkout reads")),
            patch("ast.parse", side_effect=AssertionError("Keep the parser out of process")),
            patch("importlib.import_module", side_effect=AssertionError("No imports")),
        ):
            answer = service.execute(chosen, spec, None)
        worker.assert_called_once_with(before, after, operation("src.loom.api"), None)
        self.assertEqual(initial, (before.digest, dict(before.files), after.digest, dict(after.files)))
        self.assertIs(answer["receipt"], receipt)
        self.assertEqual(answer["verdict"], "inconclusive")
        guidance = answer["guidance"]
        self.assertEqual(guidance["views"], [])
        self.assertEqual(
            guidance["issues"][0]["imports"], [{"module": "loom", "path": "src/loom/api.py", "line": 1}]
        )
        (note,) = guidance["setup"]
        self.assertIn("Two local checkouts", note)
        self.assertEqual(note.count("src/loom"), 2)
        self.assertIn("loom in place of src.loom", note)

    def test_single_checkout_and_absolute_import(self):
        one = snapshot({**NESTED, "src/loom/api.py": "import loom.thread\ndef spin(): return 1"})
        (note,) = explain(one, module="src.loom.api")["setup"]
        self.assertIn("One checkout only", note)
        self.assertIn("src/loom", note)
        self.assertNotIn("second checkout", note)

    def test_do_not_guess_a_root(self):
        original = snapshot(NESTED)
        for changes in (
            {"src/__init__.py": "activate()"},
            {"extra/loom/__init__.py": ""},
            {"src/loom/api.py": "import loom.unrelated\ndef spin(): return 1"},
            {"src/loom/api.py": "import other_library\ndef spin(): return 1"},
            {"src/loom/api.py": "from .thread import color\ndef spin(): return color"},
            {
                "src/loom/api.py": "import src.helper\ndef spin(): return 1",
                "src/helper.py": "import loom",
            },
        ):
            with self.subTest(changes=changes):
                different = snapshot({**NESTED, **changes})
                for pair in ((different, None), (original, different)):
                    text = " ".join(explain(*pair, module="src.loom.api").get("setup", []))
                    self.assertNotIn("src/loom", text)
        with_top_level = snapshot({**NESTED, "loom/__init__.py": ""})
        self.assertNotIn("setup", explain(with_top_level, module="src.loom.api"))

    def test_metadata_and_dependency_are_separate_clues(self):
        before = snapshot(VERSIONED)
        for version in (
            VERSIONED["loom/_version.py"],
            "import importlib.metadata as md\n__version__ = md.version('loom')",
            "from importlib.metadata import version as v\n__version__ = v('loom')",
        ):
            after = snapshot(
                {**VERSIONED, "loom/_version.py": version, "loom/api.py": "def spin(): return 2"}
            )
            answer = explain(before, after)
            dependency, metadata = answer["setup"]
            self.assertIn("declared dependencies", dependency)
            self.assertIn("loom/_version.py", metadata)
            self.assertIn("installed distribution metadata", metadata)
            self.assertNotIn("On the target", metadata)
            for issue in answer["issues"]:
                self.assertEqual(
                    issue["imports"],
                    [{"module": "spool_extensions", "path": "loom/settings.py", "line": 1}],
                )

    def test_distribution_version_read_by_the_package_initializer(self):
        for lookup in (
            DIRECT,
            '"""Package."""\nimport sys\nimport importlib.metadata as md\n__version__ = md.version(__name__)',
            "from importlib import metadata\n__version__ = metadata.version('loom')",
        ):
            with self.subTest(lookup=lookup):
                before = snapshot(
                    {"src/loom/__init__.py": lookup, "src/loom/api.py": VERSIONED["loom/api.py"]}
                )
                with (
                    patch("ast.parse", side_effect=AssertionError("Keep source parsing isolated")),
                    patch("importlib.import_module", side_effect=AssertionError("No package imports")),
                    patch.object(isolate, "run", side_effect=AssertionError("No retries")),
                ):
                    answer = explain(before)
                self.assertEqual(answer["issues"][0]["imports"], [])
                (note,) = answer["setup"]
                self.assertIn("src/loom/__init__.py", note)
                self.assertIn("installed distribution metadata", note)
                self.assertNotIn("_version.py", note)

    def test_metadata_backport_and_literal_exports_allow_only_unambiguous_bindings(self):
        alias = "try:\n    import importlib.metadata as md\nexcept ImportError:\n    import importlib_metadata as md"
        lookup = "__version__ = md.version(__name__)"
        imports = "import importlib.metadata as md"
        for source in [
            alias,
            imports + "\n__all__ = ('parse', '__version__')",
            alias + "\n__all__ = ['spin']",
        ]:
            with self.subTest(source=source):
                self.assertTrue(setup_guidance._metadata("loom", source + "\n" + lookup))
        for source in [
            alias.replace("ImportError", "Exception"),
            alias.replace(" as md", " as fake", 1),
            alias.replace("importlib_metadata", "local_shim"),
            alias + "\nfinally:\n    md = other",
            alias + "\n    md = other",
            imports + "\n__all__ = (rebind(md),)",
            imports + "\nmd = another",
            alias + "\n__name__ = 'different'",
        ]:
            with self.subTest(source=source):
                self.assertFalse(setup_guidance._metadata("loom", source + "\n" + lookup))
        self.assertFalse(
            setup_guidance._metadata(
                "loom",
                "import importlib.metadata as __all__\n__all__ = ('name',)\n__version__ = __all__.version('loom')",
            )
        )

    def test_initializer_metadata_requires_a_clear_unconditional_lookup(self):
        for lookup in (
            DIRECT.replace("(__name__)", "('other')"),
            DIRECT.replace("(__name__)", "(distribution)"),
            DIRECT.replace("importlib", ".importlib"),
            DIRECT.replace("__version__", "version = custom\n__version__"),
            "__name__ = 'other'\n" + DIRECT,
            "from sys import platform as __name__\n" + DIRECT,
            "from sys import *\n" + DIRECT,
            "if enabled:\n    " + DIRECT.replace("\n", "\n    "),
            "try:\n    " + DIRECT.replace("\n", "\n    ") + "\nexcept ImportError: pass",
        ):
            with self.subTest(lookup=lookup):
                source = snapshot({"loom/__init__.py": lookup, "loom/api.py": VERSIONED["loom/api.py"]})
                self.assertNotIn("metadata", " ".join(explain(source).get("setup", [])))
        # The version submodule has a different __name__ from its parent.
        other = snapshot({**VERSIONED, "loom/_version.py": DIRECT})
        self.assertNotIn("metadata", " ".join(explain(other).get("setup", [])))

    def test_no_metadata_claim_for_ambiguous_code_or_wheel_only_files(self):
        lookup = VERSIONED["loom/_version.py"]
        for changes in (
            {"loom/__init__.py": "from .api import spin"},
            {"loom/__init__.py": "if maybe:\n    from ._version import __version__"},
            {"loom/_version.py": "if maybe:\n    " + lookup.replace("\n", "\n    ")},
            {"loom/_version.py": "try:\n    " + lookup.replace("\n", "\n    ") + "\nexcept: pass"},
            {"loom/_version.py": "text = " + repr(lookup)},
            {"loom/_version.py": lookup.replace("'loom'", "'other'")},
            {"loom/_version.py": lookup.replace("from importlib", "from .importlib")},
            {"loom/_version.py": lookup.replace("__version__", "metadata=another\n__version__")},
        ):
            with self.subTest(changes=changes):
                self.assertNotIn(
                    "metadata", " ".join(explain(snapshot({**VERSIONED, **changes})).get("setup", []))
                )
        missing = snapshot({key: value for key, value in VERSIONED.items() if key != "loom/_version.py"})
        overlay = replace(missing, files={**missing.files, "loom/_version.py": lookup.encode()})
        for source in (missing, overlay):
            self.assertNotIn("metadata", " ".join(explain(source).get("setup", [])))
        self.assertIn("On the target", explain(missing, snapshot(VERSIONED))["setup"][-1])

    def test_same_staged_bytes_can_have_different_test_files_and_digests(self):
        files = {
            "loom/__init__.py": "from .api import spin",
            "loom/api.py": "from . import dictionary\ndef spin(): return 1",
        }
        before = snapshot(files)
        after = snapshot({**files, "tests/test_spin.py": "assert spin() == 2"})
        self.assertNotEqual(before.digest, after.digest)
        (note,) = explain(before, after)["setup"]
        self.assertIn("identical Python files", note)
        self.assertIn("512 KiB", note)
        self.assertNotIn("skipped", note)
        large = snapshot({**files, "loom/dictionary.py": "#" * (index.MAX_FILE_BYTES + 1)})
        self.assertIn("skipped", explain(before, large)["setup"][0])
        changed = snapshot({**files, "loom/api.py": files["loom/api.py"].replace("1", "2")})
        self.assertNotIn("setup", explain(before, changed))
        self.assertNotIn("setup", explain(before))
        different_overlay = replace(after, files={**after.files, "extra.py": b""})
        self.assertNotIn("setup", explain(before, different_overlay))

    def test_size_clues_only_follow_import_failures_with_skipped_files(self):
        files = {
            "loom/__init__.py": "from .api import spin",
            "loom/api.py": "from . import dictionary\ndef spin(): return 1",
        }
        large = snapshot({**files, "loom/dictionary.py": "#" * (index.MAX_FILE_BYTES + 1)})
        notes = explain(large)["setup"]
        self.assertIn("skipped files larger than 512 KiB", notes[-1])
        self.assertIn("data-only", notes[-1])
        app = project(large, large)
        issue = dict(side="base", kind="runtime", imports=[])
        self.assertEqual(setup_guidance.notes(app, "loom.api", [issue]), [])
        raw = replace(app, support={"base": {"mode": "literal_tables"}})
        notes = setup_guidance.notes(raw, "loom.api", [issue])
        self.assertIn("changes the source", notes[0])
        self.assertEqual(setup_guidance.notes(raw, "loom.api", [dict(issue, kind="unsupported")]), [])
        blocked = [dict(issue, side=side, kind="import") for side in ("base", "target")]
        self.assertNotIn("identical", " ".join(setup_guidance.notes(raw, "loom.api", blocked)))
        rendered = replace(app, support={"base": {"mode": "rendered_tables"}})
        self.assertEqual(setup_guidance.notes(rendered, "loom.api", [issue]), [])

    def test_missing_version_export_is_a_setup_question_only(self):
        for name, statement in (
            ("version", "from loom.version import version as __version__"),
            ("version", "from .version import __version__"),
            ("_version", "from ._version import version as __version__"),
            ("_version", "from loom._version import __version__"),
        ):
            with self.subTest(statement=statement):
                before = snapshot(
                    {
                        "src/loom/__init__.py": "from __future__ import annotations\n" + statement,
                        "src/loom/api.py": VERSIONED["loom/api.py"],
                    }
                )
                decision = operation("loom.api")
                receipt = {"sha256": "initial"}
                record = {"verdict": "inconclusive", "receipt": receipt, "base": failed()}
                original = before.digest, dict(before.files)
                with (
                    patch.object(service.checks, "run", return_value=record) as run,
                    patch.object(isolate, "run", side_effect=AssertionError("No retries")),
                    patch("ast.parse", side_effect=AssertionError("No host parsing")),
                    patch("pathlib.Path.read_bytes", side_effect=AssertionError("No file reads")),
                    patch("importlib.import_module", side_effect=AssertionError("No imports")),
                ):
                    answer = service.execute(project(before), decision, None)
                run.assert_called_once_with(before, None, decision, None)
                self.assertIs(answer["receipt"], receipt)
                self.assertEqual(answer["verdict"], "inconclusive")
                self.assertEqual(original, (before.digest, dict(before.files)))
                (note,) = answer["guidance"]["setup"]
                self.assertIn(f"loom.{name}", note)
                self.assertIn(f"whether the project generates {name}.py", note)
                for unsafe in ("--", "0+unknown", "metadata", "create", "install"):
                    self.assertNotIn(unsafe, note)

    def test_version_clue_needs_a_direct_unconditional_self_export(self):
        direct = "from .version import version as __version__"
        for statement in (
            "# " + direct,
            repr(direct),
            "try:\n    " + direct + "\nexcept ImportError: pass",
            "if True:\n    " + direct,
            "def lookup():\n    " + direct,
            "from other.version import version as __version__",
            "from ..version import version as __version__",
            "from .version import get_version as __version__",
            "from .version import *",
            "from .version import version",
            "from .version import __version__ as old",
            "from .version import __version__, build",
            "from .version.helper import __version__",
            "import loom.version",
        ):
            with self.subTest(statement=statement):
                before = snapshot({"loom/__init__.py": statement, "loom/api.py": VERSIONED["loom/api.py"]})
                self.assertNotIn("generates", " ".join(explain(before).get("setup", [])))
        source = snapshot({"loom/__init__.py": "", "loom/api.py": direct + "\ndef spin(): pass"})
        self.assertNotIn("setup", explain(source))

    def test_staged_modules_and_unverified_display_text_suppress_absence_claims(self):
        for part, statement in (
            ("version", "from loom.version import version as __version__"),
            ("_version", "from ._version import __version__"),
            ("tools", "from loom.tools.path import local"),
        ):
            before = snapshot({"loom/__init__.py": statement, "loom/api.py": VERSIONED["loom/api.py"]})
            for stem in (part + ".py", part.upper() + ".py", part + "/__init__.py", part + "/other.py"):
                with self.subTest(stem=stem):
                    overlay = replace(before, files={**before.files, "loom/" + stem: b""})
                    self.assertNotIn("setup", explain(overlay))
            different = replace(before, files={**before.files, "loom/__init__.py": b""})
            self.assertNotIn("setup", explain(different))
            no_source = replace(before, _texts={"loom/api.py": VERSIONED["loom/api.py"]})
            self.assertNotIn("setup", explain(no_source))

    def test_excluded_internal_directories_are_conditional_and_scoped_to_failed_sides(self):
        source = {"loom/__init__.py": "", "loom/api.py": VERSIONED["loom/api.py"]}
        base = snapshot({**source, "loom/api.py": "from loom._vendor import tool\ndef spin(): pass"})
        target = snapshot({**source, "loom/__init__.py": "from .tools.paths import local"})
        notes = explain(base, target)["setup"]
        self.assertEqual(len(notes), 2)
        for note, module, side in zip(notes, ("loom._vendor", "loom.tools"), ("base", "target")):
            self.assertIn(module, note)
            self.assertIn(f"the {side} snapshot", note)
            self.assertIn("Check whether it lives", note)
            self.assertIn("which the index skips", note)
            self.assertNotIn("wheel", note)
        other = snapshot({**source, "loom/api.py": "import loom._vendor.tools\ndef spin(): pass"})
        (note,) = explain(base, other)["setup"]
        self.assertIn("both snapshots", note)
        self.assertIn("loom._vendor", note)
        result = {"verdict": "inconclusive", "base": failed(probe_worker.RUNTIME), "target": failed()}
        guidance = recovery.explain(result, project(base, target), operation("loom.api"), projections)
        self.assertEqual(guidance["setup"], [notes[1]])

    def test_internal_clues_ignore_attributes_unrelated_paths_and_optional_imports(self):
        for statement in (
            "from . import tools",
            "from loom import _vendor",
            "from loom.passwords import secret",
            "from loom.unlisted import tools",
            "from other.tools import local",
            "from ..tools import local",
            "if optional:\n    import loom.tools",
            "try:\n    import loom.tools\nexcept ImportError: pass",
            "def optional():\n    import loom.tools",
            "value = 'from loom.tools import local'",
            "# import loom.tools",
            "import os\n" * 256 + "import loom.tools",
            "import " + "os, " * 256 + "loom.tools",
        ):
            with self.subTest(statement=statement[:60]):
                source = snapshot(
                    {
                        "loom/__init__.py": "",
                        "loom/api.py": statement + "\ndef spin(): pass",
                        "loom/unrelated.py": "from loom._vendor import item",
                    }
                )
                text = " ".join(explain(source).get("setup", []))
                for forbidden in ("loom.tools", "_vendor", "passwords", "secret"):
                    self.assertNotIn(forbidden, text)
        nested = {
            "loom/__init__.py": "",
            "loom/thread/__init__.py": "",
            "loom/thread/api.py": "from .tools import local\ndef spin(): pass",
        }
        self.assertNotIn("setup", explain(snapshot(nested), module="loom.thread.api"))
        nested["loom/thread/api.py"] = "from ..tools import local\ndef spin(): pass"
        self.assertIn("loom.tools", explain(snapshot(nested), module="loom.thread.api")["setup"][0])

    def test_internal_clues_ignore_bad_parser_output_and_oversized_input(self):
        before = snapshot(
            {"loom/__init__.py": "import loom.tools", "loom/api.py": VERSIONED["loom/api.py"]}
        )
        issues = [{"kind": "import", "side": "base", "imports": []}]
        for output in (b"", b"0\n", b"0 /tmp/injected", b"tools", b"-1", b"99999"):
            with patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=output)
            ):
                self.assertEqual(setup_guidance.notes(project(before), "loom.api", issues), [])
        with (
            patch.object(setup_guidance, "_MAX_INPUT", 1),
            patch.object(subprocess, "run", side_effect=AssertionError),
        ):
            self.assertEqual(setup_guidance.notes(project(before), "loom.api", issues), [])

    def test_mixed_failures_do_not_imply_matching_setup_problems(self):
        before = snapshot(NESTED)
        chosen = project(before, before)
        result = {"verdict": "inconclusive", "base": failed(), "target": failed(probe_worker.UNSUPPORTED)}
        answer = recovery.explain(result, chosen, operation("src.loom.api"), projections)
        self.assertEqual([r["kind"] for r in answer["issues"]], ["import", "unsupported"])
        self.assertEqual(answer["views"], [])
        note = " ".join(answer.get("setup", []))
        self.assertNotIn("identical", note)
        self.assertNotIn("Two local checkouts", note)

    def test_bounded_parser_failure_cannot_inject_directions(self):
        before = snapshot(VERSIONED)
        chosen = project(before)
        issues = [{"kind": "import", "side": "base", "imports": []}]
        for failure in (
            OSError(),
            subprocess.TimeoutExpired("worker", 1),
            subprocess.CalledProcessError(1, []),
        ):
            with patch.object(subprocess, "run", side_effect=failure):
                self.assertEqual(setup_guidance.notes(chosen, "loom.api", issues), [])
        with patch.object(
            subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=b"yes /tmp/file")
        ):
            self.assertEqual(setup_guidance.notes(chosen, "loom.api", issues), [])
        with (
            patch.object(setup_guidance, "_MAX_INPUT", 1),
            patch.object(subprocess, "run", side_effect=AssertionError),
        ):
            self.assertEqual(setup_guidance.notes(chosen, "loom.api", issues), [])

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_reopening_both_folders_requires_a_new_check(self):
        opts = {"backend": os.environ["STILLBROKEN_TEST_BOX"]}
        edited = {**NESTED, "src/loom/thread.py": "color = 'blue'"}
        original = project(snapshot(NESTED), snapshot(edited))
        spec = operation("src.loom.api")
        expected = {"status": "ok", "value": "blue"}
        result = service.execute(original, spec, expected, **opts)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertIn("Two local checkouts", result["guidance"]["setup"][0])
        self.assertEqual(service.inspect_receipt(original, result["receipt"]), (spec, expected))

        def reopened(files):
            prefix = "src/loom/"
            return snapshot(
                {
                    path.removeprefix(prefix): data
                    for path, data in files.items()
                    if path.startswith(prefix)
                },
                name="loom",
            )

        narrowed = project(reopened(NESTED), reopened(edited))
        with self.assertRaises(ValueError):
            service.inspect_receipt(narrowed, result["receipt"])
        replay = service.execute(narrowed, operation("loom.api"), expected, **opts)
        self.assertEqual(replay["verdict"], "changed_to_expected")
        self.assertTrue(replay["test"]["verified"])
        self.assertNotEqual(result["receipt"]["sha256"], replay["receipt"]["sha256"])
