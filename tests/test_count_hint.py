"""Offline checks for optional iterable-count suggestions, using invented examples."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stillbroken.intake import report_text
from workbench import contract, count_hint, index, isolate, service


SOURCE = """
raise RuntimeError('Never import a project during a preview')

def cut_layers(pattern):
    yield pattern

def find_layers(pattern, width):
    yield pattern

async def stream_layers(pattern):
    yield pattern

def read_stories(pattern):
    yield pattern

class Layers:
    pass
"""
GOAL = "The cutter yields more layers than it should (got 4, expected 2 with 5 tiles)."
EXAMPLE = '''from mosaics import cut_layers
pattern = """red
yellow
blue
"""
for layer in cut_layers(pattern):
    print(layer.code, layer.tiles)'''


def report(goal=GOAL, code=EXAMPLE, title="Grouping color layers"):
    return {"title": title, "body": f"{goal}\n\n~~~python\n{code}\n~~~"}


class CountHintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "mosaics.py").write_text(SOURCE)
            # An explicit module import matters when short names collide.
            (root / "unrelated.py").write_text("def cut_layers(value): return value")
            cls.snapshot = index.scan(root)

    def propose(self, data):
        with patch.object(isolate, "run", side_effect=AssertionError("No execution during preview")):
            return count_hint.propose(self.snapshot, data)

    def test_outer_count_with_distinct_inner_count_and_exact_citations(self):
        data = report()
        data["body"] = data["body"].replace("\n", "\r\n")
        hint = self.propose(data)
        self.assertEqual(
            hint,
            {
                "call": "len(list(mosaics.cut_layers('red\\nyellow\\nblue\\n')))",
                "literal": "2",
                "line": 6,
                "end": 12,
                "goal_line": 3,
                "evidence": EXAMPLE,
                "goal": GOAL,
            },
        )
        lines = report_text(data).splitlines()
        self.assertEqual(hint["evidence"], "\n".join(lines[hint["line"] - 1 : hint["end"]]))
        self.assertEqual(hint["goal"], lines[hint["goal_line"] - 1])
        catalog = contract.Catalog(self.snapshot)
        expected = service.requested({"kind": "value", "literal": hint["literal"]})
        spec = service.checks.parse_call(hint["call"], catalog)
        preview = service.draft(catalog, spec, expected)
        self.assertEqual(preview["call"], hint["call"])
        self.assertEqual(preview["expected"], {"status": "ok", "value": 2})
        self.assertIs(type(preview["expected"]["value"]), int)
        self.assertTrue(preview["test"])

    def test_aliases_plural_forms_and_zero(self):
        for binding, caller in (
            ("from mosaics import read_stories as read", "read"),
            ("import mosaics as fiction", "fiction.read_stories"),
            ("import mosaics", "mosaics.read_stories"),
        ):
            code = f"{binding}\ntext = '''a page\nanother page'''\nfor story in {caller}(text):\n    print(story)"
            for goal, value in (
                ("I got 6 stories, expected 1 story.", "1"),
                ("Got 3 stories, expected 0.", "0"),
                ("Too few stories (got 0, expected 2).", "2"),
            ):
                with self.subTest(binding=binding, goal=goal):
                    hint = self.propose(report(goal, code, title=""))
                    self.assertEqual(hint["literal"], value)
                    self.assertEqual(
                        hint["call"], "len(list(mosaics.read_stories('a page\\nanother page')))"
                    )

    def test_legacy_print_and_optional_output_are_data_only(self):
        code = ">>\n" + EXAMPLE.replace("print(layer.code, layer.tiles)", "print layer.code, layer.tiles")
        code += "\n\n...\nfirst []\nsecond [u'red']\nthird [('blue', 1)]\nfourth []"
        hint = self.propose(report(GOAL + "\nAm I overlooking something?", code))
        self.assertEqual(hint["literal"], "2")
        self.assertTrue(hint["evidence"].endswith("print layer.code, layer.tiles"))
        self.assertNotIn("first", hint["call"])
        for changed in (
            code.replace("fourth []", ""),
            code.replace("first []", "first [choose()]"),
            code.replace("first []", "return []"),
            code.replace("first []", "first []; break"),
            code.replace("...", "pattern = another"),
            code + "\nExpected 7",
        ):
            with self.subTest(code=changed):
                self.assertIsNone(self.propose(report(code=changed)))

    def test_count_must_be_explicit_consistent_and_about_the_outer_items(self):
        for goal in (
            "I got 4, expected 2.",
            "I got 4 tiles, expected 2.",
            "I got 4 layers, expected 2 tiles.",
            "I got 4 layers, expected 4.",
            "I got 4 layers, expected 2 with 6 colors.",
            "I got 4 layers, expected 0 with 6 tiles.",
            "I expected 4 layers, got 2.",
            "I got 4 layers, expected at least 2.",
            "I got 4 layers, expected 2 or 3.",
            "I got 4 layers, expected 2 per tile.",
            "I got 4 layers, expected 2.5.",
            "I got 4 layers, expected -2.",
            "I got 4 layers, expected 002.",
            "I got 4 layers, expected 999.",
            "I got 4 layers, expected 2?",
            "The control yields too many layers (got 4, expected 2).",
            "These are distinct layers (got 4, expected 2).",
            GOAL.replace("more", "fewer"),
            GOAL.replace("more", "not more"),
            GOAL.replace("more", "more filtered"),
            GOAL + "\n" + GOAL,
            GOAL + "\nCorrection, I meant three.",
            GOAL + "\nOr should it be four?",
            GOAL + "\nI take that back.",
            GOAL + "\nThe labels were reversed.",
            GOAL + "\nAm I expected to ignore this?",
        ):
            with self.subTest(goal=goal):
                self.assertIsNone(self.propose(report(goal)))

    def test_reject_changed_bindings_dynamic_inputs_and_nontrivial_loops(self):
        for code in (
            EXAMPLE.replace("from mosaics import cut_layers\n", ""),
            EXAMPLE.replace("mosaics", "elsewhere"),
            EXAMPLE.replace("cut_layers", "find_layers"),
            EXAMPLE.replace("cut_layers", "stream_layers"),
            EXAMPLE.replace("cut_layers", "Layers"),
            EXAMPLE.replace("cut_layers", "_cut_layers"),
            EXAMPLE.replace("import cut_layers", "import *"),
            EXAMPLE.replace("cut_layers", "list"),
            EXAMPLE.replace("pattern", "cut_layers"),
            EXAMPLE.replace("for layer in", "for pattern in"),
            EXAMPLE.replace("for layer in", "cut_layers = another\nfor layer in"),
            EXAMPLE.replace("for layer in", "pattern += more\nfor layer in"),
            EXAMPLE.replace("for layer in", "change(pattern)\nfor layer in"),
            EXAMPLE.replace('"""red', 'f"""{fetch()}'),
            EXAMPLE.replace('"""red', '"""red"""; run(); """'),
            EXAMPLE.replace('"""\nfor', '""" + other\nfor'),
            EXAMPLE.replace("cut_layers(pattern)", "cut_layers(other)"),
            EXAMPLE.replace("cut_layers(pattern)", "cut_layers(pattern.strip())"),
            EXAMPLE.replace("cut_layers(pattern)", "filter(test, cut_layers(pattern))"),
            EXAMPLE.replace("print(", "if layer: print("),
            EXAMPLE.replace("print(", "sink("),
            EXAMPLE.replace("layer.code", "layer.method()"),
            EXAMPLE.replace("layer.code", "other.code"),
            EXAMPLE.replace("layer.code", "layer.layers"),
            EXAMPLE.replace("layer.code", "layer._private"),
            EXAMPLE + "\n    break",
            EXAMPLE + "\n    continue",
            EXAMPLE + "\n    layer.tiles.clear()",
            EXAMPLE + "\nelse:\n    print('done')",
            EXAMPLE + "\nfetch()",
        ):
            with self.subTest(code=code):
                self.assertIsNone(self.propose(report(code=code)))

    def test_refuse_ambiguous_reports_secrets_and_oversized_inputs(self):
        for data in (
            {},
            report(title="Current control example"),
            report(title="Correction"),
            dict(report(), linked=[{}]),
            dict(report(), body=report()["body"] + "\n~~~py\nrun()\n~~~"),
            dict(report(), body=report()["body"].replace("~~~python", "~~~shell")),
            dict(report(), body=report()["body"].removesuffix("~~~")),
            report(code=EXAMPLE.replace("red", 'password = "abcdefghij"')),
            report(code=EXAMPLE.replace("red", r'pass\x77ord = "abcdefghij"')),
            report(code=EXAMPLE.replace("red", "ab" * 3000)),
            report(code=EXAMPLE.replace("red", "x\n" * 250)),
        ):
            with self.subTest(title=data.get("title")):
                self.assertIsNone(self.propose(data))
