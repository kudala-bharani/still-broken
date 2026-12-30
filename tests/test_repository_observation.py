"""The compositional path has the same approval and per-attempt boundaries as basic calls."""

from __future__ import annotations

import ast
from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from workbench import checks, compose, contract, index, isolate
from workbench.model import Cancelled

BEFORE = """class Span:
    def __init__(self, text):
        if text == "bad":
            raise IndexError("setup failed")
        self.text = text

    @classmethod
    def parse(cls, text):
        return cls(text)

    @staticmethod
    def count(text):
        return len(text)

    def moved(self, step=1) -> "Span":
        return Span(self.text[step:])

    def __lt__(self, other):
        return self.text < other.text

    def __hash__(self):
        return hash(self.text)

    def __getitem__(self, index):
        return self.text[index]

def one(text):
    return text

def bad(text):
    raise ValueError("bad input")

def opt(*, key):
    return key

async def pending():
    return "value"
"""
AFTER = BEFORE.replace("return self.text[index]", "raise IndexError('empty')")
INDEX = {"status": "exception", "exception": "IndexError"}


def fixture(parent, src, subdir):
    folder = Path(parent) / subdir
    folder.mkdir()
    (folder / "spans.py").write_text(src)
    return index.scan(folder)


class Compositions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.before = fixture(tmp.name, BEFORE, "before")
        cls.after = fixture(tmp.name, AFTER, "after")
        cls.missing = fixture(tmp.name, "def unrelated(): pass", "missing")
        cls.cat = contract.Catalog(cls.before)
        cls.spec = {"expression": "spans.Span.parse('abc')[1:4]"}

    def test_does_not_execute_at_parse_or_export(self):
        cases = (
            "Span.parse('abc')[1:4]",
            "Span.count('ref')",
            "Span.parse('abc').moved()[1]",
            "spans.Span('ab').moved().text",
            "len(spans.Span('abc').text)",
            "spans.one(spans.one('s'))",
            "Span('abc') < Span('b')",
            "hash(Span('a')) == hash(Span('b'))",
            "one(10**30) == one(10**30)",
            "one(iter([1,2,3]))",
            "one(float('-inf'))",
            "one(range(3))[2]",
        )
        with patch.object(isolate, "run", side_effect=AssertionError):
            for src in cases:
                with self.subTest(src=src):
                    app = compose.parse(src, self.cat)
                    self.assertEqual(compose.validate(app.spec, self.cat), app)
                    test = app.artifact(INDEX)
                    self.assertIn("unittest", test["source"])
                    self.assertIn("inspect.signature", test["source"])
                    ast.parse(test["source"])
                    payload, request = app.stage(self.before.files)
                    self.assertEqual(request["function"], "observe")
                    ast.parse(payload[request["module"] + ".py"])
                    with self.assertRaises(ValueError):
                        app.stage(payload)
            self.assertEqual(checks.parse_call("Span.parse('abc')[1:4]", self.cat), self.spec)
            self.assertIn("function", checks.parse_call("spans.one(42)", self.cat))

    def test_rejected_text(self):
        cases = (
            "unknown()[1]",
            "one(x)[2]",
            "eval('[]')",
            "one('a'); print(1)",
            "one(open('file'))",
            "Span.moved('a',3)",
            "Span('x').missing()",
            "Span.parse(bad_extra=True)",
            "one(10**999)",
            "one(10**-1)",
            "one(range(0,9000))",
            "one(range(3,9,0))",
            "one(lambda: None)",
            "one(1+1)",
            "one(__import__('os'))",
            "one('s').__class__",
            "one('x')._data",
            "span()()",
            "one('a')[::0]",
            "pending()[0]",
            "one('s').upper()",
            "hash(one('x'))",
            "hash(one('a')) == one('b')",
            "open('stuff').read()",
            "one(2)[lambda: None]",
            "one([x for x in 'abc'])",
            "one('x') and one('z')",
            "one('x') == one('z') == one('x')",
            "opt(**{'key': 1})",
            "import spans",
            "one(literal=f'{3}')",
        )
        for expr in cases:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                compose.parse(expr, self.cat)

    def test_reject_untrusted_parser_messages(self):
        basic = ["call", "spans.one", [["input", 1]], {}]
        for raw in (
            None,
            [],
            ["view", "eval", basic],
            ["attribute", basic, "__dict__"],
            ["attribute", basic, "m\nx=2"],
            ["index", basic, []],
            ["slice", basic, [1, 2, "2)"]],
            ["call", "spans.one", [["big", "9+9"]], {}],
            ["call", "spans.one", [["input", {"$kind": "raw", "value": "5"}]], {}],
            ["call", "spans.one", [["number", "1)'"]], {}],
            ["compare", ";raise A", basic, basic],
            ["call", "spans.one;pass", [], {}],
            ["call", "spans.one", [], {"key\n": basic}],
            ["call", "spans.one", [["input", "abc" * 9000]], {}],
        ):
            with self.subTest(sample=str(raw)[:70]), self.assertRaises(ValueError):
                compose.Builder(self.cat).lower(raw)

    def test_validated_strings_remain_data(self):
        value = "o'b\\\\c\\n); raise Exception('no') #"
        program = compose.parse(f"one({value!r})[1]", self.cat)
        for src in (program.artifact(INDEX)["source"], program.stage(self.before.files)[0]):
            if isinstance(src, dict):
                src = next(v for k, v in src.items() if k.startswith("observation_"))
            body = ast.parse(src)
            self.assertIn(value, [n.value for n in ast.walk(body) if isinstance(n, ast.Constant)])
            self.assertFalse(
                any(
                    isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "Exception"
                    for n in ast.walk(body)
                )
            )

    def test_extract_assignment_and_explicit_assertion(self):
        text = "Example\n```python\nfrom spans import Span as S\ns = S.parse('abc')\nassert s[1:4] == 'bc'\n```\n```python\nprint(s[:2])\n```"
        records = compose.examples(text, self.cat)
        self.assertEqual(len(records), 2)
        got = records[-1]
        self.assertEqual(got["spec"], self.spec)
        self.assertEqual(got["line"], 5)
        self.assertEqual(got["expected"], {"status": "ok", "value": "bc"})
        self.assertEqual(got["features"], ("slice", "class"))
        self.assertNotIn("from spans", got["evidence"])

    def test_stable_replays_and_receipt_tampering(self):
        before = {"status": "ok", "value": "bc", "backend": "macos"}
        after = {**INDEX, "backend": "macos"}
        failure = {"status": "exception", "exception": "AssertionError", "backend": "macos"}
        success = {"status": "ok", "value": None, "backend": "macos"}
        with patch.object(
            isolate, "run", side_effect=[before, after, before, after, failure, success]
        ) as worker:
            result = checks.run(self.before, self.after, self.spec, INDEX)
            self.assertEqual(result["verdict"], "changed_to_expected")
            self.assertTrue(result["test"]["verified"])
            self.assertEqual(result["probes"], 6)
            self.assertEqual(
                worker.call_args.args[0][result["test"]["filename"]], result["test"]["source"].encode()
            )
        proof = result["receipt"]
        self.assertEqual(checks.inspect_receipt(proof, self.before, self.after), (self.spec, INDEX))
        for replacements in (
            {"spec": {"expression": "eval('1')"}},
            {"test_sha256": "0" * 64},
            {"schema": "junk"},
            {"snapshots": []},
            {"unexpected": 1},
        ):
            data = {k: v for k, v in deepcopy(proof).items() if k != "sha256"}
            data.update(replacements)
            data["sha256"] = contract.fingerprint(data)
            with self.assertRaises(ValueError):
                checks.inspect_receipt(data, self.before, self.after)

    def test_missing_comparison_stops_and_disagreement_is_inconclusive(self):
        with patch.object(
            isolate, "run", return_value={"status": "ok", "value": "bc", "backend": "macos"}
        ) as worker:
            item = checks.run(self.before, self.missing, self.spec, INDEX)
            self.assertEqual(worker.call_count, 2)
            self.assertEqual(item["verdict"], "inconclusive")
            self.assertIsNone(item["test"])
        with patch.object(
            isolate, "run", side_effect=[{"status": "ok", "value": 1}, {"status": "ok", "value": True}]
        ):
            self.assertEqual(checks.run(self.before, None, self.spec)["verdict"], "inconclusive")
        with self.assertRaises(Cancelled):
            checks.run(self.before, None, self.spec, cancel=lambda: True)

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_live_approved_observation_and_setup_error(self):
        opts = {"backend": os.environ["STILLBROKEN_TEST_BOX"]}
        result = checks.run(self.before, self.after, self.spec, INDEX, **opts)
        self.assertEqual(result["verdict"], "changed_to_expected")
        self.assertEqual(result["probes"], 6)
        same = checks.run(
            self.before, self.after, {"expression": "spans.Span.parse('bad')[1:4]"}, INDEX, **opts
        )
        self.assertEqual(same["verdict"], "inconclusive")
        self.assertIsNone(same["test"])
        self.assertFalse(same["base"]["stable"])
