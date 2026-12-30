"""Expression guards, report evidence and isolated execution of the current planner."""

from collections import Counter
from copy import deepcopy
import os
import unittest
from unittest.mock import patch

from workbench import bindings, contract, index, investigator, isolate, model, predicates

SOURCE = """def encode(s):
    return s.lower()

def sequence(s):
    return [0, 1]

def check(v):
    return v
"""
PATCH = SOURCE.replace("s.lower()", "s.upper()").replace("[0, 1]", "[1, 0]")
TRUE = {"status": "ok", "value": True}
CALL = "codec.encode('Ab') in ('AB', 'Ab')"


def project(src):
    stats = Counter()
    data = src.encode()
    plan = index._plan("codec", {"codec.py": len(data)}, stats)
    return index._snapshot("codec", plan, {"codec.py": data}, stats)


class CurrentPlanner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.left = project(SOURCE)
        cls.right = project(PATCH)
        cls.missing = project("def removed(s): return s")
        cls.catalog = contract.Catalog(cls.left)
        cls.spec = predicates.parse_call(CALL, cls.catalog)

    def propose(self, src):
        return investigator.investigate(self.left, {"body": src})

    def test_bounds_and_editor_round_trip(self):
        with patch.object(isolate, "run", side_effect=AssertionError("No execution while planning")):
            for text in [
                CALL,
                "codec.check(4) not in (1, 2)",
                "codec.check(0) is not None",
                "list(reversed(codec.sequence('A'))) == codec.sequence('B')",
                "len(codec.sequence('C')) > 1",
            ]:
                with self.subTest(text=text):
                    spec = predicates.parse_call(text, self.catalog)
                    self.assertEqual(spec["grammar"], predicates.GRAMMAR)
                    name, _, test = predicates.describe(spec, self.catalog, TRUE)
                    self.assertEqual(predicates.parse_call(name, self.catalog), spec)
                    self.assertIn("unittest", test["source"])
            for text in [
                "codec.check(1) in []",
                "codec.check(1) in 'abc'",
                "codec.check(1) in [[1]]",
                "codec.check(1) in [codec.check(2)]",
                "codec.check(1) is 1",
                "codec.check(1) in more",
                "codec.check(1) in " + repr(list(range(17))),
                "codec.check(1) in (1,2) or False",
                "reversed(codec.check('x'))",
                "list(reversed(codec.unknown('x')))",
                "codec.encode('a') in (x for x in data)",
                "codec.encode('X') in (lambda: 'Y',)",
            ]:
                with self.subTest(text=text), self.assertRaises(ValueError):
                    predicates.parse_call(text, self.catalog)
            for spec in (
                {**self.spec, "extra": "x"},
                {**self.spec, "grammar": "fake"},
                {**self.spec, "expression": " " + CALL},
            ):
                with self.assertRaises(ValueError):
                    predicates.describe(spec, self.catalog)

    def test_not_and_unit_test_evidence_remain_literal(self):
        for src, expected in (
            ("assert not codec.check(False)", False),
            ("assert codec.check('example')", True),
            (
                "from unittest import TestCase\nclass Codec(TestCase):\n    def test_one(self):\n        self.assertIn(codec.encode('Ab'), ('AB', 'Ab'))",
                True,
            ),
            (
                "from unittest import TestCase\nclass Codec(TestCase):\n    def test_one(self):\n        self.assertFalse(codec.check(False))",
                False,
            ),
            (
                "from unittest import TestCase\nclass Codec(TestCase):\n    def test_one(self):\n        self.assertEqual('AB',codec.encode('Ab'))",
                "AB",
            ),
        ):
            with self.subTest(src=src):
                view = self.propose(src)
                self.assertEqual(view["usage"]["calls"], 0)
                self.assertEqual(view["plan"]["expected"], {"status": "ok", "value": expected})
                self.assertEqual(view["plan"]["basis"], src.splitlines()[-1])

    def test_explicit_marker_disambiguates_without_generation(self):
        first = "assert codec.check(1) in [1, 2]"
        second = "assert codec.check(2) in [3, 4]"
        report = "\n".join([first, second, second + " # fails"])
        result = investigator.investigate(self.left, {"body": report}, model=object())
        self.assertIn("check(2)", result["plan"]["call"])
        self.assertEqual(result["plan"]["line"], 3)
        self.assertEqual(result["usage"]["calls"], 0)
        for probe in [first + " # fails\n" + second + " # fails", first + ' # "fails"\n' + second]:
            self.assertIsNone(self.propose(probe)["plan"])

    def test_shadowing_mutations_and_log_fences(self):
        for source in [
            "from elsewhere import *\nassert codec.check(1) == 1",
            "items = ['x']\nother = items\nother.append('y')\nassert codec.check(items) == ['x', 'y']",
            "items = ['x']\nitems[0] = 'z'\nassert codec.check(items) == ['z']",
            "b = codec.check('x')\nb.fix()\nassert b == 'y'",
            "def check(x): return x\nassert check(1) in (2,3)",
            "```log\nassert codec.check('a') in ('A',)\n```",
        ]:
            with self.subTest(source=source):
                result = self.propose(source)
                for plan in [result["plan"], *result["alternatives"]]:
                    if plan:
                        self.assertIsNone(plan["expected"])
        correct = self.propose("v = ['x']\nv.append('y')\nv = ['z']\nassert codec.check(v) == ['z']")
        self.assertEqual(correct["plan"]["expected"], {"status": "ok", "value": ["z"]})
        with patch("workbench.bindings.subprocess.run", side_effect=OSError):
            self.assertEqual(bindings.inspect("foo()"), bindings.Report("", "", True))

    def test_disagreement_and_exception_labels(self):
        report = "codec.check(1)\n# Expected: SchemaError"
        self.assertEqual(
            self.propose(report)["plan"]["expected"], {"status": "exception", "exception": "SchemaError"}
        )
        for label in [
            "# Expected: low or high",
            "# Expected: :foo: or :bar:",
            "# Expected: :foo:\n# Expected: :bar:",
        ]:
            plan = self.propose("codec.check(1)\n" + label)["plan"]
            if plan:
                self.assertIsNone(plan["expected"])

    def test_cancellation_and_missing_revision(self):
        with patch.object(isolate, "run", return_value={**TRUE, "backend": "macos"}) as worker:
            with self.assertRaises(model.Cancelled):
                predicates.run(self.left, self.right, self.spec, TRUE, cancel=lambda: True)
            worker.assert_not_called()
            result = predicates.run(self.left, self.missing, self.spec, TRUE)
            self.assertEqual(result["verdict"], "inconclusive")
            self.assertEqual(worker.call_count, 2)
            self.assertIsNone(result["test"])
        with patch.object(isolate, "run", return_value={"status": "cancelled"}):
            with self.assertRaises(model.Cancelled):
                predicates.run(self.left, None, self.spec)

    def test_receipt_tamper_and_disagreement(self):
        a, b = ({"status": "ok", "value": q, "backend": "macos"} for q in (False, True))
        f = {"status": "exception", "exception": "AssertionError", "backend": "macos"}
        p = {"status": "ok", "value": None, "backend": "macos"}
        for final, verdict in [(p, "changed_to_expected"), (f, "inconclusive")]:
            with patch.object(isolate, "run", side_effect=[a, b, a, b, f, final]):
                result = predicates.run(self.left, self.right, self.spec, TRUE)
                self.assertEqual(result["verdict"], verdict)
                self.assertEqual(result["probes"], 6)
                self.assertEqual(result["test"]["verified"], final == p)
        proof = result["receipt"]
        self.assertEqual(predicates.inspect_receipt(proof, self.left, self.right), (self.spec, TRUE))
        for changes in (
            {"spec": {**self.spec, "grammar": "other"}},
            {"foo": 1},
            {"test_sha256": "a" * 64},
            {"snapshots": []},
            {"schema": "broken"},
        ):
            item = {k: v for k, v in deepcopy(proof).items() if k != "sha256"}
            item.update(changes)
            item["sha256"] = contract.fingerprint(item)
            with self.assertRaises(ValueError):
                predicates.inspect_receipt(item, self.left, self.right)

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_live_actual_unittest_failure_then_pass(self):
        for call, want in [
            (CALL, TRUE),
            ("list(reversed(codec.sequence('s')))", {"status": "ok", "value": [0, 1]}),
        ]:
            with self.subTest(call=call):
                spec = predicates.parse_call(call, self.catalog)
                result = predicates.run(
                    self.left, self.right, spec, want, backend=os.environ["STILLBROKEN_TEST_BOX"]
                )
                self.assertEqual(result["verdict"], "changed_to_expected")
                self.assertTrue(result["test"]["verified"])
                self.assertEqual(result["probes"], 6)
                self.assertEqual([s["test"] for s in result["receipt"]["snapshots"]], ["fail", "pass"])
                self.assertEqual(
                    predicates.inspect_receipt(result["receipt"], self.left, self.right), (spec, want)
                )
