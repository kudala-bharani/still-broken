"""Version two improves support without relaxing the trusted evidence boundary."""

import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from workbench import checks, examples, guide, index, model, service
from workbench.contract import Catalog


class Replies:
    name = "frozen mock planner"

    def __init__(self, *responses):
        self.responses = iter(responses)
        self.prompts = []

    def complete(self, messages, **_):
        self.prompts.append(list(messages))
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return model.Completion(json.dumps(value), 210, 20, 10)


SOURCE = """class Address:
    def __init__(self, value):
        self.value=value

    @classmethod
    def parse(cls, value):
        return cls(value)

    def __getitem__(self, index):
        return self.value[index]

def invert(number):
    return -number
"""


class Planner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        (Path(folder.name) / "address.py").write_text(SOURCE)
        cls.base = index.scan(Path(folder.name))
        cls.example = index.scan(examples.FIXTURES / "before")

    def plan(self, text, *steps):
        engine = Replies(*steps)
        with patch("workbench.isolate.run", side_effect=AssertionError):
            result = guide.investigate(self.base, {"body": text}, model=engine)
        return result, engine

    def test_literals_do_not_need_a_model_and_all_paths_coordinate(self):
        program = "from address import Address as A\nv=A.parse('ax')\nassert v[1:] == 'x'"
        result, engine = self.plan(program)
        self.assertFalse(engine.prompts)
        p = result["plan"]
        self.assertEqual(p["call"], "address.Address.parse('ax')[1:]")
        self.assertEqual(p["expected"], {"status": "ok", "value": "x"})
        self.assertEqual(p["line"], 3)
        self.assertEqual(result["version"], "repo-v2")
        self.assertEqual(p["spec"], checks.parse_call(p["call"], Catalog(self.base)))
        self.assertIn(
            "assertEqual", service.draft(Catalog(self.base), p["spec"], p["expected"])["test"]["source"]
        )
        simple = guide.investigate(self.example, examples.REPORTS[0], model=Replies())
        self.assertEqual(simple["plan"]["expected"]["value"], 30)
        self.assertNotIn("expression", simple["plan"]["spec"])

    def test_selecting_an_example_cannot_change_its_inputs_or_expected_value(self):
        text = "from address import Address\nv=Address.parse('a')\nprint(v[:1])\nprint(v[1:2])"
        answer, engine = self.plan(
            text, {"tool": "read", "ref": "S1"}, {"tool": "choose", "id": 2, "want": "guessed"}
        )
        self.assertEqual(len(engine.prompts), 2)
        self.assertIn("ID 2", engine.prompts[0][-1]["content"])
        self.assertEqual(answer["plan"]["call"], "address.Address.parse('a')[1:2]")
        self.assertIsNone(answer["plan"]["expected"])
        self.assertEqual(answer["usage"]["dropped_expectations"], 1)
        self.assertEqual(answer["usage"]["input_tokens"], 420)
        self.assertEqual(len(answer["alternatives"]), 1)

    def test_illegal_requests_failure_and_clarification(self):
        text = "v=Address.parse('a')\nprint(v[:1])\nprint(v[1:2])"
        for first in (
            {"id": True},
            {"id": 3},
            {"tool": "probe", "call": "Address.parse('b')[:1]"},
            {"tool": "choose", "id": 1, "source": "invented"},
        ):
            result, _ = self.plan(text, first, {"id": 1})
            self.assertEqual(result["usage"]["rejections"], 1)
            self.assertEqual(result["plan"]["line"], 2)
        result, _ = self.plan(text, {"tool": "ask", "need": "context"})
        self.assertIsNone(result["plan"])
        self.assertIn("Which", result["question"])
        repeated, engine = self.plan(text, {}, {}, {"id": 1})
        self.assertEqual(len(engine.prompts), 2)
        self.assertIsNone(repeated["plan"])
        self.assertEqual(repeated["usage"]["rejections"], 2)

    def test_call_support_must_come_from_the_report(self):
        answer, _ = self.plan(
            "The offset function invert fails for 5.",
            {"tool": "probe", "line": 1, "call": "invert(5)", "want": 888},
        )
        self.assertIsNotNone(answer["plan"])
        self.assertIsNone(answer["plan"]["expected"])
        answer, _ = self.plan(
            "invert fails with an unknown input.",
            {"tool": "probe", "line": 1, "call": "invert(999)"},
            {"tool": "ask", "need": "input"},
        )
        self.assertIsNone(answer["plan"])
        self.assertEqual(answer["usage"]["rejections"], 1)
        self.assertIn("invert", answer["question"])

    def test_contradictory_literals_do_not_auto_assert(self):
        answer = guide.investigate(
            self.base, {"body": "assert invert(5) == -5\nassert invert(5) == 8\nassert invert(5) == -5"}
        )
        self.assertIsNone(answer["plan"])

    def test_structured_expectation_and_earlier_report_with_empty_fallback(self):
        text = "Address.parse('abc')[2:4]  # expected IndexError"
        answer, _ = self.plan(text, model.ModelError("Model unavailable."))
        self.assertEqual(answer["usage"]["errors"], 1)
        self.assertEqual(answer["route"], "fallback")
        self.assertEqual(answer["plan"]["expected"], {"status": "exception", "exception": "IndexError"})
        no_call, _ = self.plan(
            "Something is wrong with the numbers.", model.ModelError("Model unavailable.")
        )
        self.assertIsNone(no_call["plan"])

    def test_credentials_and_cancellation_stop_early(self):
        with self.assertRaises(ValueError):
            self.plan("api_key=" + "a" * 32)
        with self.assertRaises(model.Cancelled):
            guide.investigate(self.base, {"body": "invert(1)"}, cancel=lambda: True)

    def test_explicit_compatibility_wraps_receipt_and_cannot_be_replayed_in_strict_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "units"
            pkg.mkdir()
            (pkg / "__init__.py").write_text(
                "from .api import scale\nfrom ._version import __version__\n__all__ = ['scale', '__version__']\n"
            )
            (pkg / "api.py").write_text("def scale(n): return n * 2\n")
            normal = service.open_project(tmp)
            supported = service.open_project(tmp, version_files=True)
            self.assertTrue(supported.caveat["base"]["caveated"])
            self.assertIsNone(normal.caveat)
            spec = checks.parse_call("units.scale(2)", Catalog(supported.base))
            with patch(
                "workbench.isolate.run", return_value={"status": "ok", "value": 4, "backend": "macos"}
            ):
                result = service.execute(supported, spec, None)
            receipt = result["receipt"]
            self.assertIn("exploratory", receipt["schema"])
            self.assertEqual(service.inspect_receipt(supported, receipt), (spec, None))
            with self.assertRaises(ValueError):
                service.inspect_receipt(normal, receipt)
            with self.assertRaises(ValueError):
                service.inspect_receipt(supported, receipt["measurement"])
            with self.assertRaises(ValueError):
                service.open_project(version_files=True)
