"""Supplemental setup validation against invented Python examples only."""

from collections import Counter
import copy
import subprocess
import unittest
from unittest.mock import patch

from workbench import assertion_flow, index, paired_planner, state_guard


def proposal(line, name="read"):
    return {
        "line": line,
        "symbol": {"name": f"loom.{name}"},
        "call": "loom.Box('item').read()" if name == "read" else "loom.convert('3')",
        "expected": None,
    }


def answer(plan, *alternatives):
    return {
        "plan": plan,
        "alternatives": list(alternatives),
        "events": [dict(stage=s, detail=s) for s in ("parse", "evidence", "review")],
        "usage": {"calls": 0},
        "reason": None,
        "question": None,
    }


class AssertionFlowTests(unittest.TestCase):
    def check(self, body, *, name="read", blocked, line=None):
        original = answer(proposal(line or body.count("\n") + 1, name))
        result = assertion_flow.protect(original, {"body": body})
        if blocked:
            self.assertEqual(result["reason"], "context")
            self.assertIsNone(result["plan"])
            self.assertEqual(result["alternatives"], [])
        else:
            self.assertIs(result, original)

    def test_conditional_change_after_a_literal_assignment(self):
        report = {
            "title": "Unexpected input",
            "body": (
                "The final result should be three.\n\n```py\nimport loom\nrow = '3'\n"
                "if needs_work:\n    row = clean(source)\nloom.convert(row)\n```"
            ),
        }
        original = answer(proposal(10, "convert"))
        original["plan"]["expected"] = {"status": "ok", "value": 3}
        original.update(draft={"test": "discard"}, suggestion={"call": "discard"})
        prior = state_guard.protect(original, report)
        self.assertIs(prior, original)
        before = copy.deepcopy(prior)
        with patch("ast.parse", side_effect=AssertionError("no host parsing")):
            result = assertion_flow.protect(prior, report)
        self.assertEqual(prior, before)
        self.assertEqual(result["reason"], "context")
        self.assertIsNone(result["plan"])
        self.assertIn("path", result["question"])
        self.assertNotIn("draft", result)
        self.assertNotIn("suggestion", result)
        self.assertEqual([e["stage"] for e in result["events"]], ["parse", "abstain"])
        self.assertEqual(result["events"][-1]["detail"], result["question"])
        self.assertIs(result["usage"], original["usage"])

    def test_reassigned_value_reaches_input_or_receiver(self):
        for body in (
            "if flag: row = other\nloom.convert(row)",
            "if flag:\n    row: str = clean()\nalias = row\nloom.convert(alias)",
            "if flag: row += '0'\nloom.convert(value=row)",
            "if flag: row, extra = raw, 0\nloom.convert(row)",
            "if flag: pass\nelse: row = raw\nloom.convert([row])",
            "if flag:\n    if nested: row = raw\nloom.convert(row)",
            "if flag: row = left\nelse: row = right\nloom.convert(row)",
            "row = clean() if flag else row\nloom.convert(row)",
            "if flag: row = raw\nanswer = loom.convert(row)\nassert answer == 3",
            "if flag: row = raw\nloom.convert(\n   row\n)",
            "if flag: row = raw\nobj = loom.Box(row)\nobj.read()",
            "if flag: row = raw\nobj = loom.Box(row)\nalias = obj\nalias.read()",
        ):
            with self.subTest(body=body):
                text = "row = '3'\n" + body
                line = text.count("\n") - 1 if body.endswith("\n)") else None
                self.check(
                    text, name="read" if body.endswith("read()") else "convert", blocked=True, line=line
                )
        self.check("obj = loom.Box('item')\nif present: obj = saved\nobj.read()", blocked=True)
        self.check(
            "An example:\nrow = '3'\nif flag:\n    row = clean(raw)\nloom.convert(row)\nThe expected value was 3.",
            name="convert",
            line=5,
            blocked=True,
        )

    def test_unrelated_or_overwritten_branches_do_not_veto_inputs(self):
        for body in (
            "if flag: other = raw\nloom.convert(row)",
            "if False: row = raw\nloom.convert(row)",
            "if flag: other = row\nloom.convert(row)",
            "if flag: row = raw\nrow = '3'\nloom.convert(row)",
            "if flag: row = '3'\nloom.convert(row)",
            "if flag: row = raw\nloom.convert('3')",
            "if flag: row = raw\nelse: loom.convert(row)",
            "if flag:\n    row = '3'\n    loom.convert(row)",
            "if flag: row = raw\nhelper(row); loom.convert('3')",
            "copy = row\nif flag: row = raw\nloom.convert(copy)",
            "copy = row\nif flag: copy = raw\nloom.convert(row)",
            "if flag: row = raw\ndef test_fn(row):\n    loom.convert(row)",
            "if flag: row = raw\nloom.convert('3')  # loom.convert(row)",
            "if flag: row = raw\nassert loom.convert('3') == 3",
        ):
            with self.subTest(body=body):
                self.check("row = '3'\n" + body, name="convert", blocked=False)

    def test_frozen_reader_can_cite_the_first_unasserted_read(self):
        source = b"""class Box:
    def __init__(self, value):
        self.value = value
    def read(self):
        return self.value
"""
        skipped = Counter()
        files = index._plan("sample", {"loom.py": len(source)}, skipped)
        snapshot = index._snapshot("sample", files, {"loom.py": source}, skipped)
        report = {
            "title": "Reading twice",
            "body": "```py\nimport loom\nb = loom.Box('item')\nb.read()\ny = b.read()\n```\n\nThe last call should return `None`.",
        }
        prior = state_guard.protect(paired_planner.investigate(snapshot, report), report)
        self.assertEqual(prior["plan"]["line"], 6)
        self.assertEqual(prior["plan"]["call"], "loom.Box('item').read()")
        result = assertion_flow.protect(prior, report)
        self.assertIsNone(result["plan"])
        self.assertIn("same method", result["question"])

    def test_repeated_calls_through_receiver_and_method_aliases(self):
        for body in (
            "b.read()\nlater = b.read()",
            "b.read(); b.read()",
            "other = b\nother.read()\nb.read()",
            "other, code = b, 0\nother.read()\nb.read()",
            "other = b\nalias = other\nb.read()\nprint(alias.read())",
            "read = b.read\nread()\nread()",
            "read = b.read\nb.read()\nread()",
            "if optional: b.read()\nb.read()",
            "b.read()\nif optional: b.read()",
            "b.read()\nassert b.read() is None",
            "b.read()\nlast = b.read()\nassert last is None",
        ):
            text = "b = loom.Box('item')\n" + body
            for line in (1, text.count("\n") + 1):
                with self.subTest(body=body, line=line):
                    self.check(text, blocked=True, line=line)

    def test_independently_asserted_first_read_is_not_a_repeat(self):
        for body in (
            "b = loom.Box('item')\nassert b.read() == 'item'\nb.read()",
            "b = loom.Box('item')\nfirst = b.read()\nassert first == 'item'\nb.read()",
            "b = loom.Box('item')\nwith pytest.raises(IOError):\n    b.read()\nb.read()",
        ):
            with self.subTest(body=body):
                self.check(body, line=2, blocked=False)
                self.check(body, blocked=True)

    def test_fresh_receivers_pure_inputs_and_exclusive_paths(self):
        for body in (
            "loom.Box('item').read()\nloom.Box('item').read()",
            "a = loom.Box('item')\nb = loom.Box('item')\na.read()\nb.read()",
            "b = loom.Box('item')\nb.read()\nb = loom.Box('item')\nb.read()",
            "b = loom.Box('item')\na = b\nb = loom.Box('item')\na.read()\nb.read()",
            "b = loom.Box('item')\nb.read()\nb.peek()",
            "b = loom.Box('item')\nb.left.read()\nb.right.read()",
            "b = loom.Box('item')\nif flag:\n    b.read()\nelse:\n    b.read()",
            "b = loom.Box('item')\nif flag: b.read()\nelse: b.read()",
            "b = loom.Box('item')\ndef unused():\n    b.read()\nb.read()",
            "b = loom.Box('item')\nunused = lambda: b.read()\nb.read()",
            "value = '3'\nloom.convert(value)\nloom.convert(value)",
            "value = '3'\nif flag: loom.convert(value)\nloom.convert(value)",
            "v = 'item'\nb = loom.Box(v)\nif flag: v = other\nb.read()",
            "b = loom.Box('item')\nif flag: other = b\nb.read()",
        ):
            with self.subTest(body=body):
                self.check(body, blocked=False)

    def test_markdown_output_and_examples_remain_separate(self):
        for body in (
            "raise SystemExit('never execute')\nb = loom.Box('item')\nb.read()",
            "b = loom.Box('item')\n<!-- b.read() -->\nb.read()",
            "b = loom.Box('item')\n# b.read()\nb.read()",
            ">>> b = loom.Box('item')\nb.read()\n>>> b.read()",
            "In [1]: b = loom.Box('item')\nb.read()\nIn [2]: b.read()",
            "```py\nb = loom.Box('item')\nb.read()\n```\n\n```py\nb.read()",
            "b = loom.Box('item')\nb.read()\n\nA separate case:\nb.read()",
        ):
            with self.subTest(body=body):
                self.check(body, blocked=False)
        self.check(">>> b = loom.Box('item')\n>>> b.read()\n>>> b.read()", blocked=True)

    def test_preserve_a_safe_selection_and_filter_alternatives(self):
        report = {"body": "b = loom.Box('item')\nb.read()\nb.read()\nloom.convert('3')"}
        good = proposal(4, "convert")
        bad = proposal(2)
        for original in (answer(good, bad), answer(None, good, bad)):
            with self.subTest(original=original):
                before = copy.deepcopy(original)
                result = assertion_flow.protect(original, report)
                self.assertIs(result["plan"], original["plan"])
                self.assertEqual(result["alternatives"], [] if original["plan"] else [good])
                self.assertEqual(original, before)
        for original in (answer(bad, good), answer(None, bad)):
            result = assertion_flow.protect(original, report)
            self.assertIsNone(result["plan"])
            self.assertEqual(result["alternatives"], [])
            self.assertEqual(result["reason"], "context")

    def test_bounded_worker_and_fail_closed_protocol(self):
        report = {"body": "b = loom.Box('item')\nb.read()\nb.read()"}
        original = answer(proposal(2))
        with patch.object(subprocess, "run", wraps=subprocess.run) as run:
            assertion_flow.protect(original, report)
        run.assert_called_once()
        self.assertIn("-IBS", run.call_args.args[0])
        self.assertLessEqual(run.call_args.kwargs["timeout"], 3)
        self.assertNotIn("HOME", run.call_args.kwargs["env"])
        for error in (OSError("private"), subprocess.TimeoutExpired("worker", 3)):
            with patch.object(subprocess, "run", side_effect=error):
                result = assertion_flow.protect(original, report)
                self.assertIsNone(result["plan"])
                self.assertIn("verify", result["question"])
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"00")):
            self.assertIsNone(assertion_flow.protect(original, report)["plan"])
        oversized = {"body": "b = loom.Box('item')\nb.read()\n#" + "x" * 32000}
        self.assertIn("verify", assertion_flow.protect(original, oversized)["question"])

    def test_empty_or_trivially_independent_plans_skip_the_worker(self):
        with patch.object(subprocess, "run", side_effect=AssertionError("unexpected worker")):
            original = answer(None)
            self.assertIs(assertion_flow.protect(original, {"body": "b = loom.Box(1)\nb.read()"}), original)
            self.check("loom.Box('item').read()", blocked=False)


if __name__ == "__main__":
    unittest.main()
