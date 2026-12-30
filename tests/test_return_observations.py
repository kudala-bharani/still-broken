"""Synthetic indexed packages. Optional execution uses the normal isolated test runner."""

import ast
from collections import Counter
from copy import deepcopy
from dataclasses import replace
import os
import unittest
from unittest.mock import patch

from workbench import contract, index, isolate, model, observations, projections

SOURCE = """class Paint(str):
    def splitlines(self):
        raise AssertionError('must never invoke a custom splitlines')

class Impostor(Paint):
    def __str__(self):
        return self

class CannotRender:
    def __str__(self):
        raise TypeError('display failure')

class NeedsSetup:
    def __init__(self, text):
        raise TypeError('constructor failure')

class Document:
    def __init__(self, text):
        self.text = text

    def render(self, *, prefix=''):
        return prefix + self.text

def parse(text) -> Document:
    if text == 'bad':
        raise TypeError('parse failure')
    if text == 'nothing':
        return None
    if text == 'zero':
        return 0
    return Document(text)

def show(text):
    if text == 'impostor':
        return Impostor('unsafe')
    if text == 'conversion':
        return CannotRender()
    if text == 'large':
        return 'a' * 32769
    if text == 'many':
        return 'a\\n' * 129
    return Paint(parse(text).render())
"""
FIXED = SOURCE.replace("raise TypeError('parse failure')", "return Document('fixed')")
LINES = "str(unit.show('text')).splitlines()"
DIRECT = "unit.parse('bad') is not None"
METHOD = "unit.parse('text').render(prefix='  ')"
ERROR = {"status": "exception", "exception": "TypeError"}
PASS = {"status": "ok", "value": None}
YES = {"status": "ok", "value": True}
DISPLAY = {"status": "ok", "value": ["text"]}


def project(source):
    stats = Counter()
    data = source.encode()
    plan = index._plan("unit", {"unit.py": len(data)}, stats)
    return index._snapshot("unit", plan, {"unit.py": data}, stats)


class ReturnObservations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.target = project(SOURCE), project(FIXED)
        cls.catalog = contract.Catalog(cls.base)
        cls.lines = observations.parse_call(LINES, cls.catalog)
        cls.direct = observations.parse_call(DIRECT, cls.catalog)

    def test_editor_round_trip_with_checked_inputs(self):
        value = " ')\nimport fictitious\n#"
        with patch.object(isolate, "run", side_effect=AssertionError("Planning must not execute")):
            for call, canonical, expected in [
                ('str(show("text")).splitlines()', LINES, DISPLAY),
                ('parse("bad") is not None', DIRECT, YES),
                (f"str({METHOD}).splitlines()", f"str({METHOD}).splitlines()", DISPLAY),
                (f"str(show({value!r})).splitlines()", f"str(unit.show({value!r})).splitlines()", DISPLAY),
            ]:
                with self.subTest(call=call):
                    spec = observations.parse_call(call + " # ignored", self.catalog)
                    self.assertEqual(spec, {"grammar": "returns/1", "expression": canonical})
                    name, symbol, test = observations.describe(spec, self.catalog, expected)
                    self.assertEqual(observations.parse_call(name, self.catalog), spec)
                    self.assertEqual(symbol["module"], "unit")
                    self.assertIsNone(observations.describe(spec, self.catalog)[2])
                    self.assertNotIn("# ignored", test["source"])
                    tree = ast.parse(test["source"])
                    imports = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
                    self.assertEqual(imports, ["inspect", "unittest"])
                    if repr(value) in call:
                        constants = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)]
                        self.assertIn(value, constants)

    def test_direct_call_remains_in_the_observation(self):
        source = observations.describe(self.direct, self.catalog, ERROR)[2]["source"]
        self.assertEqual(source.count("api_1('bad')"), 1)
        order = [
            "inspect.signature(api_1).bind('bad')",
            "raise ImportError",
            "with self.assertRaises",
            "api_1('bad') is not None",
        ]
        self.assertEqual(sorted(order, key=source.index), order)
        with patch.object(isolate, "run", side_effect=[ERROR, ERROR, PASS]) as worker:
            result = observations.run(self.base, None, self.direct, ERROR)
        files, request = worker.call_args_list[0].args
        staged = files[request["module"] + ".py"].decode()
        self.assertIn("return api_1('bad') is not None", staged)
        self.assertEqual(result["test"]["source"], source)
        self.assertEqual(result["verdict"], "matched")

    def test_display_allows_an_observed_function_exception_only(self):
        with patch.object(isolate, "run", side_effect=[ERROR, DISPLAY, ERROR, DISPLAY, ERROR, PASS]) as box:
            result = observations.run(self.base, self.target, self.lines, DISPLAY)
        self.assertEqual(result["verdict"], "changed_to_expected")
        self.assertEqual(result["base"]["outcome"], ERROR)
        self.assertEqual(
            observations.inspect_receipt(result["receipt"], self.base, self.target), (self.lines, DISPLAY)
        )
        files, request = box.call_args_list[0].args
        source = files[request["module"] + ".py"].decode()
        self.assertIn("return display(api_1('text'))", source)
        self.assertIn("actual = display(api_1('text'))", result["test"]["source"])
        self.assertLess(source.index("inspect.signature"), source.index("def display"))
        self.assertLess(source.index("raise ImportError"), source.index("return display"))
        with self.assertRaises(ValueError):
            observations.describe(self.lines, self.catalog, ERROR)
        for inner in (METHOD, "unit.Document('text')", "unit.show(unit.parse('bad'))"):
            with self.subTest(inner=inner):
                spec = observations.parse_call(f"str({inner}).splitlines()", self.catalog)
                with patch.object(isolate, "run", return_value=ERROR):
                    outcome = observations.run(self.base, None, spec)
                self.assertEqual(outcome["verdict"], "inconclusive")
                proof = outcome["receipt"]
                proof["snapshots"][0].update(stable=True, outcome=ERROR)
                proof["verdict"] = "observed"
                proof.pop("sha256")
                proof["sha256"] = contract.fingerprint(proof)
                with self.assertRaises(ValueError):
                    observations.inspect_receipt(proof, self.base, None)

    def test_old_receipts_and_indexed_method_projection_keep_their_grammar(self):
        for call in [
            "unit.parse('splitlines')",
            "str(unit.show('None'))",
            "type(unit.parse('text')).__name__",
            "unit.parse('text') is None",
            METHOD,
            METHOD + " is not None",
            "unit.Document('text') is not None",
            "unit.parse(unit.show('text')) is not None",
            DIRECT,
        ]:
            with self.subTest(call=call):
                old = projections.parse_call(call, self.catalog)
                if call != DIRECT:
                    self.assertEqual(observations.parse_call(call, self.catalog), old)
                self.assertEqual(
                    observations.describe(old, self.catalog, YES),
                    projections.describe(old, self.catalog, YES),
                )
                with patch.object(isolate, "run", return_value=YES):
                    saved = observations.run(self.base, None, old)["receipt"]
                self.assertEqual(observations.inspect_receipt(saved, self.base, None), (old, None))

    def test_reject_unbounded_or_unindexed_operations(self):
        for text in [
            "unit.show(1).splitlines()",
            "str(unit.show(1)).splitlines(True)",
            "str(unit.show(1)).splitlines(keepends=True)",
            "str(unit.show(1)).strip().splitlines()",
            "str(unit.show(1)).splitlines()[0]",
            "str(unit.parse(1).text).splitlines()",
            "str(unit.show(unit.parse(1).text)).splitlines()",
            "str(unit.missing(1)).splitlines()",
            "str(unit.parse(1)._secret()).splitlines()",
            "str(unit.parse(1).missing()).splitlines()",
            "str(unit.parse(1).render(unknown=2)).splitlines()",
            "str(unit.show(lambda: 0)).splitlines()",
            "str(unit.show(*['x'])).splitlines()",
            "str(unit.show('x')).splitlines(); print('x')",
            "unit.parse() is not None",
            "unit._secret('x') is not None",
            LINES + " " * 8192,
        ]:
            with self.subTest(text=text[:80]), self.assertRaises(ValueError):
                observations.parse_call(text, self.catalog)
        for path in ("Inspect.py", "unittest/__init__.py"):
            shadow = contract.Catalog(replace(self.base, files={**self.base.files, path: b""}))
            for expr in (LINES, DIRECT):
                with self.subTest(path=path, expr=expr), self.assertRaisesRegex(ValueError, "shadows"):
                    observations.parse_call(expr, shadow)

    def test_expected_values_and_specs_are_checked_before_execution(self):
        for spec in [
            {**self.lines, "expression": LINES + "  "},
            {**self.lines, "expression": METHOD},
            {**self.lines, "expression": "unit.parse('x') is None"},
            {**self.lines, "extra": False},
            {**self.lines, "grammar": "returns/2"},
        ]:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                observations.describe(spec, self.catalog)
        with patch.object(isolate, "run", side_effect=AssertionError("must fail before execution")):
            for value in ["text", ["a\nb"], ["a\u2028"], [1], [""] * 129, [None]]:
                with self.subTest(value=value), self.assertRaises(ValueError):
                    observations.run(self.base, None, self.lines, {"status": "ok", "value": value})
            for spec, expected in [(self.lines, ERROR), (self.direct, DISPLAY), (self.direct, PASS)]:
                with self.subTest(spec=spec), self.assertRaises(ValueError):
                    observations.describe(spec, self.catalog, expected)

    def test_replay_uses_same_artifact_and_round_trips_after_disagreement(self):
        for last, wanted in [(PASS, "changed_to_expected"), (ERROR, "inconclusive")]:
            updates = []
            with patch.object(isolate, "run", side_effect=[ERROR, YES, ERROR, YES, ERROR, last]) as worker:
                result = observations.run(
                    self.base,
                    self.target,
                    self.direct,
                    YES,
                    backend="macos",
                    progress=lambda *args: updates.append(args),
                    timeout=2,
                )
            self.assertEqual(result["verdict"], wanted)
            self.assertEqual(worker.call_args.kwargs, {"backend": "macos", "cancel": None, "timeout": 2})
            self.assertEqual(updates[-1][1:], (6, 6))
            test = result["test"]
            self.assertEqual(test["verified"], last == PASS)
            for call in worker.call_args_list[-2:]:
                self.assertEqual(call.args[0][test["filename"]], test["source"].encode())
            self.assertEqual(
                observations.inspect_receipt(result["receipt"], self.base, self.target), (self.direct, YES)
            )

    def test_unavailable_setup_unstable_or_wrong_output_cannot_verify(self):
        for target in [
            project("def show(): pass"),
            project("def missing(text): pass"),
            project("class show:\n    def __init__(self, text): pass"),
        ]:
            with patch.object(isolate, "run", return_value=DISPLAY) as worker:
                result = observations.run(self.base, target, self.lines, DISPLAY)
            self.assertEqual(worker.call_count, 2)
            self.assertEqual(result["verdict"], "inconclusive")
            self.assertIsNone(result["test"])
            observations.inspect_receipt(result["receipt"], self.base, target)
        for rows in [[DISPLAY, {"status": "ok", "value": []}], [YES, YES]]:
            with patch.object(isolate, "run", side_effect=rows):
                result = observations.run(self.base, None, self.lines, DISPLAY)
            self.assertEqual(result["verdict"], "inconclusive")
            self.assertIsNone(result["test"])
            observations.inspect_receipt(result["receipt"], self.base, None)
        with patch.object(isolate, "run", return_value={"status": "cancelled"}) as worker:
            with self.assertRaises(model.Cancelled):
                observations.run(self.base, None, self.lines, cancel=lambda: True)
            worker.assert_not_called()
            with self.assertRaises(model.Cancelled):
                observations.run(self.base, None, self.lines)

    def test_forged_receipt_rejected_even_after_rehash(self):
        with patch.object(isolate, "run", side_effect=[DISPLAY, DISPLAY, PASS]):
            saved = observations.run(self.base, None, self.lines, DISPLAY)["receipt"]
        first = saved["snapshots"][0]
        for change in [
            {"verdict": "missed"},
            {"spec": self.direct},
            {"spec": {**self.lines, "expression": LINES + " "}},
            {"expected": YES},
            {"test_sha256": "0" * 64},
            {"snapshots": [first, first]},
            {"snapshots": [{**first, "test": "fail"}]},
            {"snapshots": [{**first, "runs": 1}]},
            {"snapshots": [{**first, "digest": self.target.digest}]},
            {"snapshots": [{**first, "outcome": YES, "test": "fail"}], "verdict": "missed"},
        ]:
            item = deepcopy(saved)
            item.pop("sha256")
            item.update(change)
            item["sha256"] = contract.fingerprint(item)
            with self.subTest(change=change), self.assertRaises(ValueError):
                observations.inspect_receipt(item, self.base, None)

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_live_preserves_display_lines_and_declines_unsupported_values(self):
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        text = "   first  \r\n\r\n\tlast  \n\n"
        expected = {"status": "ok", "value": ["   first  ", "", "\tlast  ", ""]}
        spec = observations.parse_call(f"str(unit.show({text!r})).splitlines()", self.catalog)
        result = observations.run(self.base, None, spec, expected, backend=backend)
        self.assertEqual(result["verdict"], "matched", result)
        self.assertTrue(result["test"]["verified"])
        for key in ["conversion", "impostor", "large", "many"]:
            spec = observations.parse_call(f"str(unit.show({key!r})).splitlines()", self.catalog)
            result = observations.run(self.base, None, spec, DISPLAY, backend=backend)
            self.assertEqual(result["verdict"], "inconclusive", result)
            self.assertIsNone(result["test"])

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_live_display_distinguishes_function_and_conversion_errors(self):
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        spec = observations.parse_call("str(unit.show('bad')).splitlines()", self.catalog)
        expected = {"status": "ok", "value": ["fixed"]}
        result = observations.run(self.base, self.target, spec, expected, backend=backend)
        self.assertEqual(result["base"]["outcome"], ERROR, result)
        self.assertEqual(result["target"]["outcome"], expected)
        self.assertEqual(result["verdict"], "changed_to_expected")
        self.assertEqual(result["test"]["replays"]["base"]["result"], "fail")
        self.assertEqual(result["test"]["replays"]["target"]["result"], "pass")
        for inner in [
            "unit.parse('bad').render()",
            "unit.NeedsSetup('bad')",
            "unit.show(unit.parse('bad'))",
        ]:
            probe = observations.parse_call(f"str({inner}).splitlines()", self.catalog)
            result = observations.run(self.base, None, probe, expected, backend=backend)
            self.assertEqual(result["verdict"], "inconclusive", result)
            self.assertIsNone(result["test"])
        for setup in ["show.__signature__ = 7", "show = NeedsSetup"]:
            broken = project(SOURCE + "\n" + setup + "\n")
            result = observations.run(broken, None, spec, expected, backend=backend)
            self.assertEqual(result["verdict"], "inconclusive", result)
            self.assertIsNone(result["test"])
        # The call raises TypeError in the probe. The conversion alone raises
        # TypeError in the replay. Counting them as the same would falsely verify.
        replay_only = project(
            SOURCE.replace("if text == 'conversion':", "import sys\n    if 'unittest' in sys.modules:")
        )
        result = observations.run(replay_only, None, spec, expected, backend=backend)
        self.assertEqual(result["base"]["outcome"], ERROR)
        self.assertEqual(result["verdict"], "inconclusive", result)
        self.assertFalse(result["test"]["verified"])

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_live_parse_exception_is_distinct_from_setup_failure(self):
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        old = projections.parse_call(DIRECT, self.catalog)
        legacy = observations.run(self.base, None, old, YES, backend=backend)
        self.assertEqual(legacy["verdict"], "inconclusive")
        result = observations.run(self.base, self.target, self.direct, YES, backend=backend)
        self.assertEqual(result["base"]["outcome"], ERROR, result)
        self.assertEqual(result["target"]["outcome"], YES)
        self.assertEqual(result["verdict"], "changed_to_expected")
        self.assertTrue(result["test"]["verified"])
        for key, expected in [("zero", True), ("nothing", False)]:
            spec = observations.parse_call(f"unit.parse({key!r}) is not None", self.catalog)
            result = observations.run(self.base, None, spec, backend=backend)
            self.assertEqual(result["base"]["outcome"], {"status": "ok", "value": expected})
        # Binding raises the same TypeError as the call. A failure unique to
        # the replay must also invalidate a seemingly matching observation.
        for change in [
            "parse.__signature__ = 7",
            "class Other:\n    def __init__(self, text): raise TypeError\nparse = Other",
        ]:
            broken = project(SOURCE + "\n" + change + "\n")
            result = observations.run(broken, None, self.direct, ERROR, backend=backend)
            self.assertEqual(result["verdict"], "inconclusive", result)
            self.assertIsNone(result["test"])
        test_only = project(
            SOURCE + "\nimport sys\nif 'unittest' in sys.modules: parse.__signature__ = 7\n"
        )
        result = observations.run(test_only, None, self.direct, YES, backend=backend)
        self.assertEqual(result["base"]["outcome"], ERROR, result)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertFalse(result["test"]["verified"])

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_live_terminal_method_requires_the_indexed_receiver(self):
        backend = os.environ["STILLBROKEN_TEST_BOX"]
        spec = observations.parse_call(METHOD, self.catalog)
        expected = {"status": "ok", "value": "  text"}
        result = observations.run(self.base, None, spec, expected, backend=backend)
        self.assertEqual(result["verdict"], "matched", result)
        self.assertTrue(result["test"]["verified"])
        for key in ("bad", "zero"):
            spec = observations.parse_call(METHOD.replace("text", key), self.catalog)
            result = observations.run(self.base, None, spec, ERROR, backend=backend)
            self.assertEqual(result["verdict"], "inconclusive", result)
            self.assertIsNone(result["test"])
