"""Compare the opt-in runner with each existing operation and receipt grammar."""

from collections import Counter
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from workbench import contract, distribution, distribution_run, index, isolate, model, observations


INIT = """from importlib.metadata import version
__version__=version(__name__)
def label(text): return text.lower()
"""
FIXED = INIT.replace("lower()", "upper()")
CALL = "loom.label('Ab')"
DISPLAY = f"str({CALL}).splitlines()"
STAGE = "loom-0+unknown.dist-info/METADATA"
CONTENT = b"Metadata-Version: 2.1\nName: loom\nVersion: 0+unknown\n\n"
BACKEND = os.getenv("STILLBROKEN_TEST_BOX")


def scan(text):
    raw = {"loom/__init__.py": text.encode()}
    stats = Counter()
    layout = index._plan("project", {path: len(data) for path, data in raw.items()}, stats)
    return index._snapshot("project", layout, raw, stats)


def ok(value):
    return {"status": "ok", "value": value}


def run(before, after, spec, expected=None, **opts):
    return distribution_run.run(before, after, spec, expected, distribution="loom", **opts)


class DistributionRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.orig = scan(INIT)
        cls.base = distribution.prepare(cls.orig, "loom").snapshot
        cls.target = distribution.prepare(scan(FIXED), "loom").snapshot
        cls.catalog = contract.Catalog(cls.base)
        cls.spec = observations.parse_call(CALL, cls.catalog)
        cls.display = observations.parse_call(DISPLAY, cls.catalog)

    def test_stages_and_receipts_match_each_checked_grammar(self):
        for call, old, new in (
            (CALL, "ab", "AB"),
            (DISPLAY, ["ab"], ["AB"]),
            ("loom.label(loom.label('Ab'))", "ab", "AB"),
            ("loom.label('Ab') in ('AB', 'CB')", False, True),
            ("type(loom.label('Ab')).__name__", "str", "str"),
            ("loom.label('Ab') is not None", True, True),
        ):
            spec = observations.parse_call(call, self.catalog)
            results = [ok(old), ok(new)] * 2 + [
                ok(None) if old == new else {"status": "exception", "exception": "AssertionError"},
                ok(None),
            ]
            with self.subTest(call=call):
                with patch.object(isolate, "run", side_effect=results) as reference:
                    prior = observations.run(self.base, self.target, spec, ok(new))
                progress = []
                with patch.object(distribution_run, "_probe", side_effect=results) as adapted:
                    answer = run(
                        self.base,
                        self.target,
                        spec,
                        ok(new),
                        progress=lambda *args: progress.append(args),
                    )
                self.assertEqual(
                    [c.args for c in adapted.call_args_list], [c.args for c in reference.call_args_list]
                )
                self.assertEqual(answer["receipt"], prior["receipt"])
                self.assertEqual(answer["test"], prior["test"])
                self.assertEqual(answer["probes"], 6)
                self.assertEqual(progress[-1], ("Evidence collected", 6, 6))
                self.assertEqual(
                    observations.inspect_receipt(answer["receipt"], self.base, self.target),
                    (spec, ok(new)),
                )
                with self.assertRaises(ValueError):
                    observations.inspect_receipt(answer["receipt"], self.orig, self.target)

    def test_rejects_unprepared_mixed_or_mismatched_source_before_launch(self):
        invalid = dict(self.display, grammar="arbitrary")
        with patch.object(distribution_run, "_probe", side_effect=AssertionError("never launch")):
            for args in (
                (self.orig, self.target, self.spec),
                (self.base, self.orig, self.spec),
                (self.base, None, invalid),
                (self.base, None, self.display, ok("wrong type")),
            ):
                with self.assertRaises(ValueError):
                    run(*args)
            with self.assertRaises(ValueError):
                distribution_run.run(self.base, None, self.spec, distribution="other")

    def test_no_call_or_generated_test_for_unavailable_comparison(self):
        missing = distribution.prepare(scan(INIT.replace("label", "other")), "loom").snapshot
        for spec, value in ((self.spec, "ab"), (self.display, ["ab"])):
            with patch.object(distribution_run, "_probe", return_value=ok(value)) as worker:
                response = run(self.base, missing, spec, ok(value))
            self.assertEqual(worker.call_count, 2)
            self.assertEqual(response["verdict"], "inconclusive")
            self.assertFalse(response["target"]["stable"])
            self.assertIsNone(response["test"])
            observations.inspect_receipt(response["receipt"], self.base, missing)

    def test_bad_display_or_unstable_observation_stays_inconclusive(self):
        for results in (
            [ok("oops")] * 2,
            [ok(["x"]), ok(["y"])],
            [ok(["x"]), ok(["x"]), {"status": "error", "detail": "unavailable"}],
        ):
            with patch.object(distribution_run, "_probe", side_effect=results):
                answer = run(self.base, None, self.display, ok(["x"]))
            self.assertEqual(answer["verdict"], "inconclusive")
            self.assertEqual(answer["probes"], len(results))
            self.assertFalse((answer.get("test") or {}).get("verified"))
            observations.inspect_receipt(answer["receipt"], self.base, None)

    def test_cancellation_stops_before_during_or_after_a_probe(self):
        with patch.object(distribution_run, "_probe", side_effect=AssertionError("cancelled")):
            with self.assertRaises(model.Cancelled):
                run(self.base, None, self.spec, cancel=lambda: True)
        with patch.object(distribution_run, "_probe", return_value={"status": "cancelled"}) as worker:
            with self.assertRaises(model.Cancelled):
                run(self.base, None, self.spec)
            worker.assert_called_once()
        with patch.object(distribution_run, "_probe", return_value=ok("ab")) as worker:
            stream = iter((False, False, True))
            with self.assertRaises(model.Cancelled):
                run(self.base, None, self.spec, cancel=lambda: next(stream))
            worker.assert_called_once()

    def probe(self, *, name="loom", files=None, backend="macos", timeout=6, cancel=None):
        return distribution_run._probe(
            self.base.files if files is None else files,
            self.spec,
            distribution=name,
            backend=backend,
            cancel=cancel,
            timeout=timeout,
        )

    def test_only_one_extra_read_only_file_in_a_fresh_payload(self):
        seen = []

        def inspect_stage(command, root, stop):
            self.assertIsNone(stop())
            self.assertEqual(command, ("trusted",))
            seen.append(root)
            staged = {
                path.relative_to(root).as_posix(): path.read_bytes()
                for path in root.rglob("*")
                if path.is_file()
            }
            self.assertEqual(staged, {**self.base.files, STAGE: CONTENT})
            self.assertEqual(stat.S_IMODE((root / STAGE).stat().st_mode), 0o444)
            self.assertEqual((root.parent / "request.json").read_bytes(), isolate.worker.encode(self.spec))
            return ok("ab")

        with (
            patch.object(isolate, "_command", return_value=("trusted",)),
            patch.object(isolate, "_stage", wraps=isolate._stage) as stage,
            patch.object(isolate, "_execute", side_effect=inspect_stage),
        ):
            for backend in ("macos", "docker", "podman"):
                self.assertEqual(self.probe(backend=backend)["status"], "ok")
                self.assertFalse(seen[-1].exists())
            self.assertEqual(stage.call_count, 3)
            self.assertEqual(len(set(seen)), 3)

    def test_stage_rejects_existing_directories_and_unapproved_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("..", "loom/dist", "loom\nX: test", "loom-abc.unit", None):
                with self.assertRaises(ValueError):
                    distribution_run._write_metadata(root, name, False)
            self.assertEqual(list(root.iterdir()), [])
            location = root / STAGE
            location.parent.mkdir()
            location.write_bytes(b"original")
            with self.assertRaises(FileExistsError):
                distribution_run._write_metadata(root, "loom", False)
            self.assertEqual(location.read_bytes(), b"original")

    def test_deadlines_limits_cancellation_and_invalid_input_fail_before_launch(self):
        with patch.object(isolate, "_execute", side_effect=AssertionError("do not execute")):
            for request in (
                dict(timeout=-1),
                dict(timeout=61),
                dict(timeout=True),
                dict(backend="direct"),
                dict(name="other"),
                dict(files={**self.base.files, STAGE: CONTENT}),
            ):
                self.assertEqual(self.probe(**request)["status"], "error")
            self.assertEqual(self.probe(cancel=lambda: True)["status"], "cancelled")
            with patch.object(distribution_run.time, "monotonic", side_effect=[0, 7, 7]):
                self.assertEqual(self.probe()["status"], "timeout")
            for field, cap in (
                ("MAX_FILES", len(self.base.files)),
                ("MAX_BYTES", self.base.info()["bytes"]),
            ):
                with patch.object(isolate, field, cap):
                    self.assertEqual(self.probe()["status"], "error")
            with patch.object(isolate, "_command", return_value=None):
                self.assertEqual(self.probe()["status"], "unavailable")
            with (
                patch.object(isolate, "_command", return_value=("trusted",)),
                patch.object(distribution_run, "_write_metadata", side_effect=PermissionError()),
            ):
                self.assertEqual(self.probe()["status"], "unavailable")

    @unittest.skipUnless(BACKEND in ("macos", "docker", "podman"), "Choose an isolated worker")
    def test_real_import_and_replay_leave_the_strict_check_unchanged(self):
        strict = observations.run(self.orig, None, self.spec, ok("AB"), backend=BACKEND)
        self.assertEqual(strict["verdict"], "inconclusive")
        for spec, value in ((self.spec, "AB"), (self.display, ["AB"])):
            result = run(self.base, self.target, spec, ok(value), backend=BACKEND)
            self.assertEqual(result["verdict"], "changed_to_expected")
            self.assertEqual(result["probes"], 6)
            test = result["test"]
            self.assertTrue(test["verified"])
            self.assertEqual([test["replays"][k]["result"] for k in ("base", "target")], ["fail", "pass"])
            self.assertEqual(
                test["source"], observations.describe(spec, self.catalog, ok(value))[2]["source"]
            )
            observations.inspect_receipt(result["receipt"], self.base, self.target)
        again = observations.run(self.orig, None, self.spec, ok("AB"), backend=BACKEND)
        self.assertEqual(strict["receipt"], again["receipt"])
