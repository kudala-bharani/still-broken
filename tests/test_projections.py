"""Only synthetic packages. Real worker checks require an explicit isolated backend."""

import ast
from collections import Counter
from copy import deepcopy
from dataclasses import replace
import os
import unittest
from unittest.mock import patch

from workbench import contract, index, isolate, model, predicates, projections

SOURCE = """class Record:
    def __init__(self, value):
        if value == 'constructor':
            raise ValueError
        self.value = value

    def read(self):
        if self.value == 'method':
            raise ValueError
        return self.value

    def __deepcopy__(self, memo):
        raise ValueError('copy')

def make(value) -> Record:
    if value == 'api':
        raise ValueError
    return Record(value)
"""
FIXED = SOURCE.replace("raise ValueError('copy')", "return Record(self.value)")
NAME = "type(unit.make('x')).__name__"
COPY = "type(copy.deepcopy(unit.make('x'))).__name__"
WANT = {"status": "ok", "value": "Record"}
ERROR = {"status": "exception", "exception": "ValueError"}
PASS = {"status": "ok", "value": None}
FAIL = {"status": "exception", "exception": "AssertionError"}


def project(src):
    stats = Counter()
    data = src.encode()
    plan = index._plan("unit", {"unit.py": len(data)}, stats)
    return index._snapshot("unit", plan, {"unit.py": data}, stats)


class Projections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.left = project(SOURCE)
        cls.right = project(FIXED)
        cls.catalog = contract.Catalog(cls.left)
        cls.spec = projections.parse_call(COPY, cls.catalog)

    def test_typed_editor_and_artifact(self):
        with patch.object(isolate, "run", side_effect=AssertionError("Planning must not execute")):
            for text, canonical in [
                ('type( make("x") ).__name__', NAME),
                ('type(copy.deepcopy(make("x"))).__name__', COPY),
                ("type(Record(1).read()).__name__", "type(unit.Record(1).read()).__name__"),
            ]:
                with self.subTest(text=text):
                    spec = projections.parse_call(text, self.catalog)
                    self.assertEqual(spec, {"expression": canonical, "grammar": "projection/1"})
                    name, symbol, test = projections.describe(spec, self.catalog, ERROR)
                    self.assertEqual(projections.parse_call(name, self.catalog), spec)
                    self.assertEqual(symbol["module"], "unit")
                    source = test["source"]
                    self.assertLess(
                        source.index("raise ImportError"), source.index("with self.assertRaises")
                    )
                    self.assertLess(
                        source.index("reported_value ="), source.index("with self.assertRaises")
                    )
                    self.assertEqual("import copy" in source, canonical == COPY)
                    if canonical == COPY:
                        self.assertLess(source.index("import copy"), source.index("from unit"))
                        self.assertEqual(source.count("api_1('x')"), 1)
                        self.assertIn("type(copy.deepcopy(reported_value)).__name__", source)
                    self.assertIsNone(projections.describe(spec, self.catalog)[2])

    def test_user_literals_stay_data_and_comments_disappear(self):
        value = "x')\nimport fictitious\n#"
        text = f"type(unit.make({value!r})).__name__ # ignored text"
        spec = projections.parse_call(text, self.catalog)
        call, _, test = projections.describe(spec, self.catalog, WANT)
        self.assertNotIn("ignored text", call)
        tree = ast.parse(test["source"])
        imports = [
            alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
        ]
        self.assertEqual(imports, ["inspect", "unittest"])
        self.assertIn(value, [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)])

    def test_ordinary_calls_keep_their_identities_and_runner(self):
        for call in ["unit.make('__name__')", "unit.Record(1).read()", "unit.make(1) is None"]:
            spec = predicates.parse_call(call, self.catalog)
            self.assertEqual(projections.parse_call(call, self.catalog), spec)
            self.assertEqual(
                projections.describe(spec, self.catalog), predicates.describe(spec, self.catalog)
            )
            with patch.object(isolate, "run", return_value=WANT):
                result = projections.run(self.left, None, spec)
            self.assertEqual(projections.inspect_receipt(result["receipt"], self.left, None), (spec, None))

    def test_reject_unbounded_or_unindexed_operations(self):
        for text in [
            "unit.make(1).__name__",
            "type(unit.make(1)).__dict__",
            "type(unit.make(1)).__name__.upper()",
            "type(unit.make(1)).__name__[0]",
            "type(unit.make(1), (), {}).__name__",
            "type(unit.make(1), extra=True).__name__",
            "type(subject=unit.make(1)).__name__",
            "type(unit.make(1).value).__name__",
            "type(unit.make(unit.make(1).value)).__name__",
            "type(unit.Record(1).__deepcopy__({})).__name__",
            "type(unit.Record(1)._private()).__name__",
            "type(unit.make(1).missing()).__name__",
            "type(unit.missing(1)).__name__",
            "type(copy.copy(unit.make(1))).__name__",
            "type(copy.deepcopy(unit.make(1), memo={})).__name__",
            "type(copy.deepcopy(copy.deepcopy(unit.make(1)))).__name__",
            "type(type(unit.make(1))).__name__",
            "type(unit.make(1) == 1).__name__",
            "type(unit.make(*[1])).__name__",
            "type(unit.make(lambda: 2)).__name__",
            "type(__import__('unit').make(1)).__name__",
            "type(unit.make(1)).__name__; print('x')",
            "type(" + "unit.make(" * 7 + "1" + ")" * 7 + ").__name__",
            NAME + " " * 8192,
            None,
        ]:
            with self.subTest(text=str(text)[:100]), self.assertRaises(ValueError):
                projections.parse_call(text, self.catalog)
        for spec in [
            {"expression": COPY},
            {**self.spec, "grammar": "predicates/1"},
            {**self.spec, "grammar": "projection/2"},
            {**self.spec, "expression": COPY + "  "},
            {**self.spec, "expression": "unit.make('x')"},
            {**self.spec, "extra": True},
        ]:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                projections.describe(spec, self.catalog)

    def test_shadowed_imports(self):
        for path in ("copy.py", "Copy/__INIT__.py", "inspect.py", "unittest/__init__.py"):
            snapshot = replace(self.left, files={**self.left.files, path: b""})
            catalog = contract.Catalog(snapshot)
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError, "shadows"):
                    projections.parse_call(COPY, catalog)
                with self.assertRaisesRegex(ValueError, "shadows"):
                    projections.describe(self.spec, catalog)

    def test_unavailable_or_changed_receiver_is_inconclusive(self):
        for target, call in [
            (project("def gone(): pass"), COPY),
            (project(SOURCE.replace("Record", "Other")), "type(unit.make(1).read()).__name__"),
            (replace(self.right, files={**self.right.files, "copy.py": b""}), COPY),
        ]:
            spec = projections.parse_call(call, self.catalog)
            with patch.object(isolate, "run", return_value=WANT) as worker:
                result = projections.run(self.left, target, spec, WANT)
            self.assertEqual(worker.call_count, 2)
            self.assertEqual(result["verdict"], "inconclusive")
            self.assertIsNone(result["test"])
            self.assertEqual(
                projections.inspect_receipt(result["receipt"], self.left, target), (spec, WANT)
            )

    def test_cancellation_and_unstable_readings(self):
        with patch.object(isolate, "run", return_value={"status": "cancelled"}) as worker:
            with self.assertRaises(model.Cancelled):
                projections.run(self.left, None, self.spec, cancel=lambda: True)
            worker.assert_not_called()
            with self.assertRaises(model.Cancelled):
                projections.run(self.left, None, self.spec)
        with patch.object(isolate, "run", side_effect=[WANT, ERROR]):
            result = projections.run(self.left, None, self.spec, WANT)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertIsNone(result["test"])
        self.assertEqual(projections.inspect_receipt(result["receipt"], self.left, None), (self.spec, WANT))

    def test_setup_and_replay_disagreement(self):
        with patch.object(
            isolate, "run", return_value={"status": "error", "detail": "Setup failed."}
        ) as worker:
            result = projections.run(self.left, None, self.spec, ERROR)
            files, request = worker.call_args.args
            source = files[request["module"] + ".py"].decode()
            self.assertLess(source.index("reported_value ="), source.index("except Exception"))
            self.assertLess(source.index("raise ImportError"), source.index("return type(copy.deepcopy"))
            self.assertEqual(result["verdict"], "inconclusive")
            self.assertIsNone(result["test"])
        for final, verdict in [(FAIL, "inconclusive"), (PASS, "changed_to_expected")]:
            updates = []
            with patch.object(
                isolate, "run", side_effect=[ERROR, WANT, ERROR, WANT, ERROR, final]
            ) as worker:
                result = projections.run(
                    self.left,
                    self.right,
                    self.spec,
                    WANT,
                    backend="macos",
                    timeout=1.5,
                    progress=lambda *args: updates.append(args),
                )
            self.assertEqual(worker.call_count, 6)
            self.assertEqual(worker.call_args.kwargs, {"backend": "macos", "timeout": 1.5, "cancel": None})
            self.assertEqual(updates[-1][1:], (6, 6))
            self.assertEqual(result["verdict"], verdict)
            self.assertEqual(result["test"]["verified"], final == PASS)
            self.assertEqual(
                projections.inspect_receipt(result["receipt"], self.left, self.right), (self.spec, WANT)
            )

    def test_receipt_identity_even_after_rehash(self):
        with patch.object(isolate, "run", side_effect=[ERROR, WANT, ERROR, WANT, ERROR, PASS]):
            proof = projections.run(self.left, self.right, self.spec, WANT)["receipt"]
        first, second = proof["snapshots"]
        for change in [
            {"spec": {**self.spec, "expression": NAME}},
            {"spec": {**self.spec, "grammar": "predicates/1"}},
            {"spec": {"expression": COPY}},
            {"expected": ERROR},
            {"extra": True},
            {"verdict": "unchanged"},
            {"schema": "unknown"},
            {"snapshots": [second, first]},
            {"snapshots": [first, {**second, "runs": 1}]},
            {"snapshots": [first, {**second, "backend": "shell"}]},
            {"snapshots": [first, {**second, "test": "fail"}]},
            {"test_sha256": "0" * 64},
            {"test_sha256": None},
        ]:
            item = {k: v for k, v in deepcopy(proof).items() if k != "sha256"}
            item.update(change)
            item["sha256"] = contract.fingerprint(item)
            with self.subTest(change=change), self.assertRaises(ValueError):
                projections.inspect_receipt(item, self.left, self.right)
        with self.assertRaises(ValueError):
            projections.inspect_receipt(proof, self.left, None)

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_live_copy_regression_and_setup_errors(self):
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        spec = projections.parse_call(NAME, self.catalog)
        result = projections.run(self.left, None, spec, backend=backend)
        self.assertEqual(result["base"]["outcome"], WANT, result)
        self.assertEqual(projections.inspect_receipt(result["receipt"], self.left, None), (spec, None))
        result = projections.run(self.left, self.right, self.spec, WANT, backend=backend)
        self.assertEqual(result["verdict"], "changed_to_expected", result)
        self.assertEqual(result["base"]["outcome"], ERROR)
        self.assertEqual(result["target"]["outcome"], WANT)
        self.assertTrue(result["test"]["verified"])
        self.assertEqual(result["test"]["replays"]["base"]["result"], "fail")
        self.assertEqual(result["test"]["replays"]["target"]["result"], "pass")
        result = projections.run(self.left, None, self.spec, ERROR, backend=backend)
        self.assertEqual(result["verdict"], "matched", result)
        self.assertTrue(result["test"]["verified"])
        # The same ValueError can come from the API in unittest and from
        # deepcopy during observation. This must invalidate the replay.
        only_in_test = project(
            SOURCE.replace("if value == 'api':", "import sys\n    if 'unittest' in sys.modules:")
        )
        result = projections.run(only_in_test, None, self.spec, WANT, backend=backend)
        self.assertEqual(result["base"]["outcome"], ERROR, result)
        self.assertEqual(result["verdict"], "inconclusive", result)
        self.assertFalse(result["test"]["verified"])
        for inner in [
            "unit.make('api')",
            "unit.Record('constructor').read()",
            "unit.Record('method').read()",
        ]:
            with self.subTest(inner=inner):
                probe = projections.parse_call(f"type(copy.deepcopy({inner})).__name__", self.catalog)
                result = projections.run(self.left, None, probe, ERROR, backend=backend)
                self.assertEqual(result["verdict"], "inconclusive", result)
                self.assertIsNone(result["test"])
