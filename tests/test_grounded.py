"""End-to-end planning and isolation of the report-to-result reader."""

import json
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from stillbroken.intake import report_text
from workbench import (
    contract,
    report_reader,
    grounded,
    guided,
    index,
    isolate,
    model,
    observations,
    report_pointer,
    service,
)


BODY = "Expected output\r\n4 -> quatre\r\n\r\nSteps to reproduce\r\nlang.convert(4)"
SOURCE = """def convert(number, **settings):
    return str(number)

def parse(text):
    return object()

def format(data, widths):
    return ''
"""


class Model:
    name = "fixed reply"

    def __init__(self):
        self.count = 0

    def complete(self, messages, **kwargs):
        self.count += 1
        return model.Completion(json.dumps({"tool": "choose", "id": 1}), 40, 8, 3)


class Grounded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        (Path(temp.name) / "lang.py").write_text(SOURCE)
        cls.project = index.scan(Path(temp.name))
        cls.catalog = contract.Catalog(cls.project)
        cls.report = {"title": "Please translate", "body": BODY}
        cls.prior = guided.investigate(cls.project, cls.report)
        cls.text = report_text(cls.report)

    def test_deployed_reader_can_use_the_original_input_without_a_model(self):
        self.assertIs(service.guide, report_reader)
        self.assertIs(service.checks, observations)
        before = deepcopy(self.prior)
        with patch.object(isolate, "run", side_effect=AssertionError("Do not measure before review")):
            after = grounded.investigate(self.project, self.report)
            deployed = service.guide.investigate(self.project, self.report)
        self.assertEqual(deployed["usage"]["calls"], 0)
        self.assertEqual(deployed["version"], service.guide.PLANNER_VERSION)
        self.assertEqual(deployed["plan"]["expected"], after["plan"]["expected"])
        self.assertEqual(deployed["plan"]["spec"], after["plan"]["spec"])
        self.assertEqual(before, self.prior)
        self.assertIsNone(before["plan"]["expected"])
        self.assertEqual(before["plan"]["spec"], after["plan"]["spec"])
        self.assertEqual(after["version"], "repo-v5")
        self.assertEqual(after["usage"]["calls"], 0)
        p = after["plan"]
        self.assertEqual(
            p["result_source"], dict(label=3, line=4, end=4, observation="same", method="arrow")
        )
        self.assertEqual(p["basis"], "4 -> quatre")
        self.assertEqual(p["expected"], {"status": "ok", "value": "quatre"})
        draft = service.draft(self.catalog, p["spec"], p["expected"])
        self.assertIn("quatre", draft["test"]["source"])

    def test_no_extra_model_call_or_editor_candidate_for_bound_value(self):
        engine = Model()
        result = grounded.investigate(self.project, self.report, model=engine)
        report_pointer.attach(result, self.report, engine=engine, enabled=True)
        self.assertNotIn("suggestion", result)
        self.assertEqual(engine.count, 1)
        self.assertEqual(result["usage"]["calls"], 1)
        self.assertEqual(result["plan"]["expected"]["value"], "quatre")

    def test_old_test_cannot_override_a_correction(self):
        text = """```python
name=lang.convert(2)
self.assertEqual(name, 'two')
```
I believe the result should be 'deux', not 'two'."""
        new = grounded.investigate(self.project, {"body": text})
        self.assertEqual(new["plan"]["expected"]["value"], "deux")
        self.assertEqual(new["plan"]["result_source"]["method"], "correction")
        self.assertEqual(new["plan"]["result_source"]["line"], 5)

    def test_disputed_or_contradictory_result_stays_open(self):
        for text in (
            "assert lang.convert(0) == 1\nThis assertion records what we see.",
            "lang.convert(0)\nExpected: True\nExpected: 1",
            "lang.convert(0)\nExpected: 'one'\nExpected: 'zero'",
        ):
            plan = grounded.investigate(self.project, {"body": text})["plan"]
            self.assertIsNone(plan["expected"])
            self.assertEqual(plan["basis"], "")
            self.assertNotIn("result_source", plan)

    def test_display_lines_recompile_to_approved_test(self):
        body = """```python
print(lang.convert(2))
# Actual: <b>two</b>
# Expected: <b>deux</b>
```"""
        plan = grounded.investigate(self.project, {"body": body})["plan"]
        self.assertEqual(plan["call"], "str(lang.convert(2)).splitlines()")
        self.assertEqual(plan["expected"]["value"], ["<b>deux</b>"])
        self.assertEqual(observations.parse_call(plan["call"], self.catalog), plan["spec"])
        test = service.draft(self.catalog, plan["spec"], plan["expected"])["test"]
        self.assertIn("splitlines()", test["source"])
        self.assertIn("<b>deux</b>", test["source"])

    def test_unsafe_ambiguous_or_invalid_payload_cannot_add_a_new_operation(self):
        original = self.prior["plan"]
        answer = dict(
            line=4,
            end=4,
            label=3,
            expected={"status": "ok", "value": "quatre"},
            method="arrow",
            observe="same",
            kwargs=None,
        )
        for change in (
            dict(method="unknown"),
            dict(observe="exec"),
            dict(observe="lines"),
            dict(kwargs={"method": "exec"}),
            dict(end=3000),
            dict(line=False),
            dict(end=1),
            dict(line=3, label=4),
            dict(expected={"status": "ok", "value": {"$kind": "other"}}),
            dict(method="method", observe="sql", kwargs={"dialect": 42}),
            dict(method="method", observe="sql", kwargs={"_private": "bad"}),
            dict(method="display", observe="lines"),
            dict(method="parse", observe="non_none"),
        ):
            with self.subTest(change=change):
                forged = dict(answers=[dict(state="linked", answer=dict(answer, **change))], contrast=None)
                with patch.object(grounded, "_bounded", return_value=forged):
                    result = grounded.refine(self.prior, self.project, self.text)
                self.assertEqual(result["plan"], original)

    def test_blocked_source_does_not_trigger_reconstruction(self):
        with patch.object(grounded, "_bounded", side_effect=AssertionError):
            result = grounded.refine(
                self.prior, self.project, self.text + "\na=[]\na.append(4)\nlang.convert(a)"
            )
        self.assertEqual(result["plan"], self.prior["plan"])

    def test_parser_limits_and_cancellation(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 3)) as proc:
            self.assertIsNone(grounded._bounded("x", "x", []))
            self.assertEqual(proc.call_args.kwargs["timeout"], 3)
            self.assertIn("-IBS", proc.call_args.args[0])
            self.assertNotIn("HOME", proc.call_args.kwargs["env"])
        with self.assertRaises(model.Cancelled):
            grounded.refine(self.prior, self.project, self.text, cancel=lambda: True)
