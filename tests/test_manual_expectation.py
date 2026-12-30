"""Round-trip the editor's observed output without executing a checkout or model."""

import json
import subprocess
import unittest
from unittest.mock import patch

from workbench import contract, evidence, experiment, isolate, probe_worker, service

CALL = "shiftlog.format_duration(75)"


def requested(literal):
    return service.requested({"kind": "value", "literal": literal})


class ManualExpectationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = service.open_project()

    def setUp(self):
        self.enterContext(patch.object(isolate, "available", return_value={"available": False}))
        self.enterContext(patch.object(isolate, "run", side_effect=AssertionError("Unexpected probe")))
        self.app = service.Service(self.project, with_model=False)
        self.addCleanup(self.app.close)

    def prepare(self, literal, call=CALL):
        return self.app.dispatch({"op": "prepare", "call": call, "kind": "value", "literal": literal})

    def test_use_as_expectation_preserves_worker_identity_and_exact_test(self):
        spec = service.checks.parse_call(CALL, self.app.catalog)
        for raw in (
            {1: "one"},
            {(1, 2): False},
            {"$kind": "x"},
            {"$kind": "bytes", "hex": "ff"},
            {"10": [], "2": [({(True, None, b"\x01"): {"$kind": "tuple", "items": []}},)]},
            {b"key": [-0.0, 1, True, 1.0], 4.5: (b"",), "4.5": {"é": "✓"}},
            "x" * 18_000,
            b"\x00" * 12_000,
        ):
            with self.subTest(value=repr(raw)[:64]):
                observed = {"status": "ok", "value": probe_worker._output(raw)}
                side = experiment.summarize([observed] * experiment.REPEATS, None)
                with patch("ast.parse", side_effect=AssertionError("Unexpected host AST")):
                    preview = self.prepare(side["detail"])
                self.assertTrue(contract.matches(observed, preview["expected"]))
                self.assertEqual(preview["literal"], side["detail"])
                self.assertEqual(preview["test"], service.draft(self.app.catalog, spec, observed)["test"])
                self.assertIn("ticket", preview)

    def test_manual_edit_and_receipt_preview_keep_the_same_types_and_order(self):
        preview = self.prepare('  {(2,): -0.0, "$kind": "tuple", "items":[b"ok"]}  ')
        value = {(2,): -0.0, "$kind": "tuple", "items": [b"ok"]}
        expected = {"status": "ok", "value": probe_worker._output(value)}
        self.assertTrue(contract.matches(preview["expected"], expected))
        spec = service.checks.parse_call(CALL, self.app.catalog)
        success = {"status": "ok", "value": None}
        with patch.object(isolate, "run", side_effect=[expected] * 4 + [success] * 2):
            receipt = experiment.run(self.project.base, self.project.target, spec, expected)["receipt"]
        replay = self.app.dispatch({"op": "prepare", "receipt": json.dumps(receipt)})
        self.assertEqual(replay["literal"], preview["literal"])
        self.assertEqual(replay["test"], preview["test"])

    def test_result_support_does_not_change_calls_report_literals_or_projection_rules(self):
        for literal in ("{1:'one'}", "{(1,2): False}", "{'$kind':'tuple','items':[]}", repr("x" * 18_000)):
            with self.subTest(literal=literal[:64]):
                with self.assertRaises(ValueError):
                    evidence.parse_literal(literal)
                with self.assertRaises(ValueError):
                    self.prepare("0", f"shiftlog.format_duration({literal})")
        with self.assertRaisesRegex(ValueError, "displayed lines"):
            self.prepare("{1:'one'}", f"str({CALL}).splitlines()")
        self.assertFalse(self.app._tickets)

    def test_no_collisions_unhashable_keys_or_expressions(self):
        for literal in (
            "{'a': 1, 'a': 2}",
            "{1: 0, True: 1}",
            "{(1,): 0, (1.0,): 1}",
            "{-0.0: 1, 0: 2}",
            "{([1],): 0}",
            "{**{'k': 1}}",
            "{'k': [*'a']}",
            "{'k': set()}",
            "{'k': f'{1}'}",
            "{1: x}",
            "{1: __import__('sys')}",
            "{x: 1 for x in []}",
            "[1] * 20",
            "-True",
            "1j",
            "1e999",
            "1; 2",
            repr(2**53),
        ):
            with self.subTest(literal=literal), self.assertRaises(ValueError):
                requested(literal)

    def test_probe_limits_apply_to_the_complete_encoded_result(self):
        depth, size = probe_worker.MAX_DEPTH, probe_worker.MAX_ITEMS
        rows, rest = divmod(probe_worker.MAX_NODES - 1, size + 1)
        tree = [[0] * size] * rows + [[0] * (rest - 1)]
        nested = "[" * depth + "-0.0" + "]" * depth
        overhead = len(probe_worker.encode({"status": "ok", "value": ""}))
        text = "é" * ((probe_worker.RESULT_BYTES - overhead) // 2)
        self.assertEqual(len(contract.wire(requested(repr(text)))), probe_worker.RESULT_BYTES)
        self.assertEqual(contract.format_outcome(requested(nested)), nested)
        self.assertEqual(requested(repr(tree))["value"], tree)
        tree[-1].append(0)
        for literal in (repr(text + "x"), repr(tree), f"[{nested}]", repr([1] * (size + 1))):
            with self.subTest(length=len(literal)), self.assertRaises(ValueError):
                requested(literal)

    def test_extra_space_is_only_for_bounded_canonical_display_literals(self):
        literal = repr(b"\xff" * 9_000)
        self.assertEqual(contract.format_outcome(requested(literal)), literal)
        with self.assertRaisesRegex(ValueError, "32,000"):
            requested(" " + literal)
        with patch.object(subprocess, "run", side_effect=AssertionError("Input too large")):
            with self.assertRaisesRegex(ValueError, "smaller"):
                requested(repr("\x7f" * 32_500))

    def test_private_values_are_checked_before_and_after_parsing(self):
        marker = "gh" + "p_" + "x" * 34
        for literal in (
            "{1: 'safe'} # " + marker,
            r"{(b'\x67" + marker[1:] + "',): False}",
            r"{'$kind': [{'name': '\x67" + marker[1:] + "'}]}",
        ):
            with self.assertRaisesRegex(ValueError, "credentials") as error:
                self.prepare(literal)
            self.assertNotIn(marker, str(error.exception))
        self.assertFalse(self.app._tickets)

    def test_failed_or_invalid_parser_responses_never_become_expectations(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("parser", 3)):
            with self.assertRaises(ValueError):
                requested("1")
        for raw in (
            b"{}",
            b'{"status":"exception","exception":"ValueError"}',
            b'{"status":"ok","value":1,"value":2}',
            b'{"status":"ok","value":{"$kind":"dict","items":[[1,2],[true,3]]}}',
        ):
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, raw)):
                with self.assertRaises(ValueError):
                    requested("1")
