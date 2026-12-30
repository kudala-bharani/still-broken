"""Observed behavior, a running test, and correctness have separate evidence."""

from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import contract, examples, experiment, index, model, regression
from workbench.evidence import parse_call

SPEC = {"module": "shiftlog", "function": "elapsed_minutes", "args": ["23:45", "00:15"], "kwargs": {}}
WANT = {"status": "ok", "value": 30}
FAIL = {"status": "exception", "exception": "AssertionError"}
SUCCESS = {"status": "ok", "value": None}
BEFORE = {"status": "ok", "value": -1410}


class ExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before, cls.after = (index.scan(examples.FIXTURES / s) for s in ("before", "after"))

    def pair(self, records, expected=WANT):
        with patch("workbench.experiment.isolate.run", side_effect=records) as measure:
            result = experiment.run(self.before, self.after, SPEC, expected)
        return result, measure

    def test_repeated_measurements_and_exact_artifact_verification(self):
        r, m = self.pair([BEFORE, WANT] * 2 + [FAIL, SUCCESS])
        self.assertEqual(r["verdict"], "changed_to_expected")
        self.assertEqual(r["probes"], 6)
        self.assertEqual(r["base"]["attempts"], [BEFORE, BEFORE])
        self.assertEqual(r["target"]["attempts"], [WANT, WANT])
        self.assertEqual(r["test"]["replays"]["base"]["result"], "fail")
        self.assertEqual(r["test"]["replays"]["target"]["result"], "pass")
        for name in (4, 5):
            files, invocation = m.call_args_list[name].args
            self.assertEqual(files[r["test"]["filename"]], r["test"]["source"].encode())
            self.assertEqual(invocation["method"], "test_reported_behavior")
        self.assertNotIn(r["test"]["filename"], self.before.files)
        receipt = r["receipt"]
        self.assertNotIn("source", receipt)
        self.assertEqual(experiment.inspect_receipt(receipt, self.before, self.after), (SPEC, WANT))
        forged = deepcopy(receipt)
        forged["spec"]["args"][0] = "23:00"
        for bad, a, b in (
            (forged, self.before, self.after),
            (receipt, self.after, self.before),
            (receipt, self.before, None),
        ):
            with self.assertRaises(ValueError):
                experiment.inspect_receipt(bad, a, b)

    def test_no_change_alone_proves_an_expectation(self):
        result, measure = self.pair([BEFORE, WANT] * 2, None)
        self.assertEqual(result["verdict"], "different")
        self.assertIsNone(result["base"]["matches"])
        self.assertEqual(measure.call_count, 4)
        self.assertIsNone(result["test"])
        for records, code in [
            ([WANT, BEFORE] * 2 + [SUCCESS, FAIL], "changed_away"),
            ([BEFORE] * 4 + [FAIL, FAIL], "missed"),
            ([WANT] * 4 + [SUCCESS, SUCCESS], "matched"),
            ([BEFORE, dict(WANT, value=29)] * 2 + [FAIL, FAIL], "different"),
            ([BEFORE, WANT] * 2 + [SUCCESS, SUCCESS], "inconclusive"),
        ]:
            with self.subTest(code=code):
                self.assertEqual(self.pair(records)[0]["verdict"], code)

    def test_error_is_not_evidence(self):
        for bad in [
            dict(WANT, value=30.0),
            {"status": "timeout"},
            {"status": "error", "detail": "Package import failed."},
            {"status": "unavailable"},
            {"status": "exception", "exception": "ValueError"},
        ]:
            r, m = self.pair([BEFORE, WANT, BEFORE, bad])
            self.assertEqual(r["verdict"], "inconclusive")
            self.assertIsNone(r["test"])
            self.assertEqual(m.call_count, 4)

    def test_runtime_failure_instead_of_assertion(self):
        r, _ = self.pair(
            [BEFORE, WANT] * 2 + [{"status": "exception", "exception": "RuntimeError"}, SUCCESS]
        )
        self.assertEqual(r["verdict"], "inconclusive")
        self.assertFalse(r["test"]["verified"])

    def test_cancellation_blocks_new_workers(self):
        with patch("workbench.isolate.run") as call, self.assertRaises(model.Cancelled):
            experiment.run(self.before, self.after, SPEC, WANT, cancel=lambda: True)
        call.assert_not_called()

    def test_types_and_insertion_order_are_visible(self):
        for a, b in ((1, True), (0, 0.0), (-0.0, 0.0), ({"x": 1, "y": 2}, {"y": 2, "x": 1}), ([1], [True])):
            self.assertFalse(contract.matches(dict(WANT, value=a), dict(WANT, value=b)))

    def test_validation_precedes_rendering(self):
        for changes in (
            {"module": "os"},
            {"function": "__dict__"},
            {"observe": "attr:__class__"},
            {"method": "bad()"},
            {"kwargs": {"a.b": True}},
            {"unknown": None},
        ):
            with self.assertRaises(ValueError):
                regression.render({**SPEC, **changes}, WANT)
        for value in [
            {"status": "timeout"},
            {"status": "exception", "exception": "X()"},
            {"status": "ok", "value": {"$kind": "bytes", "hex": "xy"}},
        ]:
            with self.assertRaises(ValueError):
                regression.render(SPEC, value)

    def test_public_literals_are_quoted(self):
        import ast

        message = "')\n    raise RuntimeError()\n#"
        record = regression.artifact(dict(SPEC, args=[message, message]), dict(WANT, value=message))
        tree = ast.parse(record["source"])
        self.assertFalse(any(isinstance(n, ast.Raise) for n in ast.walk(tree)))
        self.assertEqual(sum(isinstance(n, ast.Constant) and n.value == message for n in ast.walk(tree)), 3)

    def test_binding_equivalence_preserves_input_types(self):
        c = contract.Catalog(self.before)
        keyword = parse_call("shiftlog.clock.elapsed_minutes(end='00:15', start='23:45')", c)
        self.assertEqual(c.operation(SPEC), c.operation(keyword))
        self.assertNotEqual(c.operation(dict(SPEC, args=[1, 2])), c.operation(dict(SPEC, args=[True, 2])))


@unittest.skipUnless(
    os.environ.get("STILLBROKEN_TEST_BOX"), "Set STILLBROKEN_TEST_BOX for actual isolation."
)
class LiveExperimentTests(unittest.TestCase):
    def test_real_export_runs_and_lazy_exception_is_observed(self):
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path / "portable.py").write_text(
                "def step(n):\n    if n<0: raise ValueError('limit')\n    yield n\n"
                "def literally(v): return v\n"
            )
            base = index.scan(path)
        catalog = contract.Catalog(base)
        for call, expect in [
            ("list(portable.step(-1))", {"status": "exception", "exception": "ValueError"}),
            ("list(portable.step(9))", dict(WANT, value=[9])),
            (
                "portable.literally((1, True, b'abc'))",
                dict(
                    WANT, value={"$kind": "tuple", "items": [1, True, {"$kind": "bytes", "hex": "616263"}]}
                ),
            ),
            ("portable.literally({'a': [1, False]})", dict(WANT, value={"a": [1, False]})),
        ]:
            with self.subTest(call=call):
                result = experiment.run(base, None, parse_call(call, catalog), expect, backend=backend)
                self.assertEqual(result["verdict"], "matched", result["base"]["detail"])
                self.assertTrue(result["test"]["verified"])
                self.assertEqual(result["test"]["replays"]["base"]["result"], "pass")
                json.dumps(result, allow_nan=False)

    def test_real_red_and_green(self):
        before, after = [index.scan(examples.FIXTURES / s) for s in ("before", "after")]
        result = experiment.run(before, after, SPEC, WANT, backend=os.environ["STILLBROKEN_TEST_BOX"])
        self.assertEqual(result["verdict"], "changed_to_expected")
        self.assertTrue(result["test"]["verified"])
