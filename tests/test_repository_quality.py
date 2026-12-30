"""Proposals and tests must preserve the operation described in the report."""

import ast
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from workbench import agent, contract, evidence, index, regression

PACKAGE = """\
def size(data):
    return len(data)


def steps(limit):
    if limit < 0:
        raise ValueError("negative limit")
    yield from range(limit)
"""


class RepositoryFidelityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "toy.py").write_text(PACKAGE, encoding="utf-8")
            cls.snapshot = index.scan(root)
        cls.catalog = contract.Catalog(cls.snapshot)

    def candidates(self, text):
        calls, parsed = evidence.report_examples(text, self.catalog)
        self.assertTrue(parsed)
        return calls

    def test_bindings_still_work_for_a_direct_assertion(self):
        plans = self.candidates("items = [2, 3]\nassert toy.size(items) == 2")
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["spec"]["args"], [[2, 3]])
        self.assertEqual(plans[0]["expected"], {"status": "ok", "value": 2})

    def test_stale_literal_cannot_supply_a_new_assertion(self):
        updates = (
            "items.append(3)",
            "items += [3]",
            "alias = items\nalias.append(3)",
            "if enabled:\n    items = [2, 3]",
            "items[:] = [2, 3]",
        )
        for update in updates:
            with self.subTest(update=update):
                text = f"items = [2]\n{update}\nassert toy.size(items) == 2"
                plans = self.candidates(text)
                self.assertFalse(
                    any(plan["spec"]["args"] == [[2]] and plan["expected"] is not None for plan in plans),
                    "The assertion follows a change to the bound input.",
                )

    def test_both_examples_on_one_line_reach_disambiguation(self):
        text = "Works for `toy.size([])` but `toy.size([1])` breaks. I expected 1."
        calls = {contract.call_text(plan["spec"]) for plan in self.candidates(text)}
        self.assertEqual(calls, {"toy.size([])", "toy.size([1])"})
        choice = agent.investigate(self.snapshot, {"body": text})["plan"]
        self.assertTrue(choice is None or choice["spec"]["args"] == [[1]])

    def test_an_inline_reference_does_not_mask_an_actual_call(self):
        text = "The `size` documentation conflicts with `toy.size([1])`."
        calls = self.candidates(text)
        self.assertEqual([item["spec"]["args"] for item in calls], [[[1]]])

    def test_the_result_of_print_is_not_the_call_result(self):
        for report in ("assert print(toy.size([1])) is None", "v = print(toy.size([1]))\nassert v is None"):
            with self.subTest(report=report):
                self.assertFalse(any(plan["expected"] for plan in self.candidates(report)))
        self.assertEqual(self.candidates("print(toy.size([1]))")[0]["spec"]["args"], [[1]])

    def test_object_identity_is_not_an_equality_assertion(self):
        report = "assert toy.size([]) is 0"
        self.assertFalse(any(plan["expected"] for plan in self.candidates(report)))

    def test_expected_exception_covers_the_observation(self):
        report = "with pytest.raises(ValueError):\n    list(toy.steps(-1))"
        plan = self.candidates(report)[0]
        source = regression.render(plan["spec"], plan["expected"])
        checks = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.With)]
        self.assertEqual(len(checks), 1)
        self.assertEqual(ast.unparse(checks[0].body[0]), "list(subject(-1))")
