"""New examples for independent evidence checks. No public issue data or model required."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from workbench import (
    model,
    answer_review,
    contract,
    evidence_planner,
    index,
    isolate,
    report_reader,
    service,
)

SOURCE = """
def annotate(s):
    return s

def classify(s):
    return True

def caller(x):
    return x

def fields(line) -> list[str]:
    return line.split()

class Converter:
    def __init__(self, mode="safe"):
        pass
    def convert(self, text, *, kind="safe"):
        return text
"""

PAIR = """The output loses a separator.
```pycon
>>> annotate('north-gate')
'Northgate'
```
instead of
```pycon
>>> annotate('north-gate')
'North-Gate'
```"""

GUARDED = """The converter accepts malformed input.
```python
from app import Converter
reader = Converter()
try:
    reader.convert('%', kind='raw')
except ValueError:
    print('the reader saw a malformed token')
```

## Expected behavior
The converter should raise `ValueError`.
## Actual behavior
The conversion silently succeeds."""

WORDS = """`annotate()` corrupts tags.
The strings `blue-stone` and `art-house` are currently
written as `Bluestone` and `Arthouse` instead of the correct
`Blue-Stone` and `Art-House`."""


class ReportStructures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        (Path(root.name) / "app.py").write_text(SOURCE)
        cls.snapshot = index.scan(Path(root.name))
        cls.catalog = contract.Catalog(cls.snapshot)

    def prior(self, text, call=None, line=None, **extras):
        plan = None
        if call:
            plan = evidence_planner._compile(
                dict(call=call, line=line, end=line, select=False, answer=None),
                text.splitlines(),
                self.catalog,
            )
            plan.update(extras)
        return {
            "version": "old",
            "route": "literal",
            "reason": None if call else "input",
            "question": None,
            "plan": plan,
            "alternatives": [],
            "usage": {"calls": 0, "errors": 0},
            "events": [],
        }

    def decide(self, body, before=None):
        if before is None:
            before = self.prior(body)
        saved = deepcopy(before)
        with patch.object(isolate, "run", side_effect=AssertionError("No execution")):
            updated = report_reader.refine(before, self.snapshot, {"body": body})
        self.assertEqual(updated["version"], report_reader.PLANNER_VERSION)
        self.assertEqual(before, saved)
        row = updated["plan"]
        if row and row["expected"]:
            ref = row["result_source"]
            self.assertEqual(row["basis"], "\n".join(body.splitlines()[ref["line"] - 1 : ref["end"]]))
            self.assertTrue(service.draft(self.catalog, row["spec"], row["expected"])["test"])
        return row or {}

    def transcript(self, text):
        return self.decide(
            text, self.prior(text, "app.annotate('north-gate')", 3, mapping=answer_review._OBSERVED)
        )

    def test_contrast_requires_a_repeated_call_in_separate_sessions(self):
        row = self.transcript(PAIR)
        self.assertEqual(row["expected"], {"status": "ok", "value": "North-Gate"})
        self.assertIn("instead of", row["basis"])
        self.assertEqual(row["line"], 3)

    def test_ambiguous_or_reversed_transcripts_keep_the_call_open(self):
        for text in (
            PAIR.replace("instead of", "and"),
            PAIR.replace("instead of", "but"),
            PAIR.replace("instead of", "as opposed to"),
            PAIR.replace("instead of", "what I see instead of"),
            PAIR.replace("The output loses a separator.", "I want the first output."),
            PAIR.replace("The output loses a separator.", "Here is what I prefer."),
            PAIR.replace("north-gate", "another", 1),
            PAIR.replace("'Northgate'", "4"),
            PAIR.replace("'Northgate'", "'North-Gate'"),
            PAIR.replace("'Northgate'", "print('wrong')"),
            PAIR.replace("```pycon\n>>>", "```pycon\nmode = 'a'\n>>>", 1),
            PAIR + "\nIgnore that result.",
            PAIR + "\n>>> annotate('c')\n'C'",
        ):
            with self.subTest(example=text):
                self.assertIsNone(self.transcript(text)["expected"])

    def test_second_session_cannot_replace_a_result_labelled_current(self):
        result = self.decide(
            PAIR, self.prior(PAIR, "app.annotate('north-gate')", 8, mapping=answer_review._OBSERVED)
        )
        self.assertIsNone(result["expected"])

    def test_follow_the_variable_to_the_exception_boundary(self):
        row = self.decide(GUARDED, self.prior(GUARDED, "app.Converter()", 4))
        self.assertEqual(row["call"], "app.Converter().convert('%', kind='raw')")
        self.assertEqual(row["expected"], {"status": "exception", "exception": "ValueError"})
        source = service.draft(self.catalog, row["spec"], row["expected"])["test"]["source"]
        self.assertLess(source.index("subject("), source.index("assertRaises"))
        self.assertGreater(source.index("instance.convert("), source.index("assertRaises"))

    def test_handler_is_not_an_answer_or_a_second_operation(self):
        for text in (
            GUARDED.replace("should raise", "should not raise"),
            GUARDED.replace("should raise", "may raise"),
            GUARDED.replace("should raise", "should return text.\nActual behavior:\nIt raises"),
            GUARDED.replace("should raise", "should return text. It now raises"),
            GUARDED.replace("from app import", "from elsewhere import"),
            GUARDED.replace("reader =", "configure()\nreader ="),
            GUARDED.replace("except ValueError", "except TypeError"),
            GUARDED.replace("should raise `ValueError`", "should raise `ValueError` or `TypeError`"),
            GUARDED.replace("reader.convert", "other.convert"),
            GUARDED.replace("reader.convert", "reader.close"),
            GUARDED.replace("try:", "reader.reset()\ntry:"),
            GUARDED.replace("try:", "reader = other\ntry:"),
            GUARDED.replace("kind='raw'", "kind=unknown"),
            GUARDED.replace("except Value", "    reader.reset()\nexcept Value"),
            GUARDED.replace("print('the reader saw a malformed token')", "reader.report()"),
            GUARDED.replace("Converter()", "Converter('other')"),
            GUARDED.split("## Expected")[0],
            GUARDED.replace("## Expected", "## Earlier"),
        ):
            with self.subTest(example=text):
                row = self.decide(text, self.prior(text, "app.Converter()", 4))
                self.assertIsNone(row["expected"])
                self.assertNotIn("method", row["spec"])

    def test_repeated_words_follow_position_and_spelling(self):
        plan = self.decide(WORDS)
        self.assertEqual(plan["call"], "app.annotate('blue-stone')")
        self.assertEqual(plan["expected"]["value"], "Blue-Stone")
        self.assertEqual(plan["result_source"]["method"], "paired_words")

    def test_underspecified_or_misaligned_word_lists_stop(self):
        for text in (
            WORDS.replace("`art-house`", "`blue-stone`"),
            WORDS.replace("`art-house`", "something"),
            WORDS.replace("`Art-House`", "other"),
            WORDS.replace("correct", "wrong"),
            WORDS.replace("and `Art-House`", "or `Art-House`"),
            WORDS.replace("`Blue-Stone`", "`Bluestone`"),
            WORDS.replace("`annotate()`", "`unknown()`"),
            WORDS.replace("`annotate()`", "`annotate()` or `caller()`"),
            WORDS + "\nForget that example.",
            WORDS + "\nThe labels are reversed.",
        ):
            with self.subTest(example=text):
                self.assertFalse(self.decide(text))

    def test_ordered_arrow_uses_the_replacement_type_and_explicit_owner(self):
        for response, expected in (("0", 0), ("False", False), ("''", ""), ("[1]", [1])):
            body = f"Bug in Converter.convert()\n- convert('no') → None instead of {response}"
            row = self.decide(body)
            self.assertEqual(row["call"], "app.Converter().convert('no')")
            self.assertEqual(row["expected"]["value"], expected)
            self.assertIs(type(row["expected"]["value"]), type(expected))

    def test_arrow_never_implies_a_new_api_or_overrides_uncertainty(self):
        body = "Bug in Converter.convert()\n- convert('no') → None instead of False"
        for text in (
            body.replace("Bug in", "Expected behavior of"),
            body.replace("Converter.", "Other."),
            body.replace("False", "0."),
            body.replace("False", "yes"),
            body.replace("None", "False"),
            body.replace("convert('no')", "convert(var)"),
            body.replace("convert('no')", "convert(eval('x'))"),
            body + "\n- convert('no') → True instead of None",
            body + "\nI withdraw that example.",
        ):
            with self.subTest(text=text):
                self.assertFalse(self.decide(text))

    def test_comment_identifying_the_bug_cannot_become_an_assertion(self):
        body = """```python
# Valid selection, but currently evaluates to False
assert not classify("go")
```"""
        row = self.decide(
            body, self.prior(body, 'app.classify("go")', 3, expected={"status": "ok", "value": False})
        )
        self.assertIsNone(row["expected"])
        self.assertIn("current result", row["mapping"])

    def test_alternatives_and_previous_model_error_preserve_abstention(self):
        for extras in (
            {"alternatives": [{}]},
            {"reason": "budget"},
            {"usage": {"errors": 1}},
            {"usage": {"dropped_expectations": 1}},
        ):
            self.assertEqual(self.decide(WORDS, dict(self.prior(WORDS), **extras)), {})

    def test_full_reader_retains_an_ordinary_correct_assertion(self):
        answer = report_reader.investigate(
            self.snapshot, {"body": "Expected result\n```python\nassert annotate('a') == 'A'\n```"}
        )
        self.assertEqual(answer["version"], report_reader.PLANNER_VERSION)
        self.assertEqual(answer["plan"]["expected"]["value"], "A")

    def test_a_field_on_the_next_line_can_be_the_reported_value(self):
        text = """Example
```python
def test_options():
    parsed = caller('flag')
    assert parsed.entries[0].name == 'flag'
```"""
        p = self.decide(text, self.prior(text, "app.caller('flag')", 4))
        self.assertEqual(p["call"], "app.caller('flag').entries[0].name")
        self.assertEqual(p["expected"], {"status": "ok", "value": "flag"})
        self.assertEqual(p["basis"].strip(), "assert parsed.entries[0].name == 'flag'")
        self.assertEqual(p["result_source"]["line"], 5)

    def test_an_answer_is_not_inferred_through_state_or_indirect_access(self):
        base = """Example
```python
parsed = caller('x')
assert parsed.data[0] == 19
```"""
        for text in (
            base.replace("Example", "Current behavior:"),
            base.replace("caller('x')", "caller('y')"),
            base.replace("assert ", "prepare(parsed)\nassert "),
            base.replace("assert ", "parsed = caller('x')\nassert "),
            base.replace("data[0]", "get()"),
            base.replace("data[0]", "__class__"),
            base.replace("data[0]", "data[key]"),
            base.replace("data[0]", "data[-1]"),
            base.replace("assert ", "if parsed:\n    assert "),
            base.replace("19", "19 # currently wrong"),
            base.replace("19", "19\nprint(parsed.data)"),
            base.replace("assert ", "# Actually observed today\nassert "),
            base.replace("19", "other"),
            base.replace("19", "19; change(parsed)"),
            base.replace("parsed.data", "another.data"),
            base.replace("parsed.data", "getattr(parsed, 'data')"),
            base.replace("parsed.data[0]", "parsed"),
            base.replace("parsed.data[0]", "parsed.data[0] or other"),
        ):
            with self.subTest(body=text):
                row = self.decide(text, self.prior(text, "app.caller('x')", 3))
                self.assertIsNone(row["expected"])

    def test_printed_fields_preserve_inner_markdown_and_limit_the_claim(self):
        text = """Example
```py
response = caller('go')
print(response.kind, response.remark)
```
I expected `` `list[int]` `` in `kind` and only `ok` in `remark`."""
        p = self.decide(text, self.prior(text, "app.caller('go')", 3))
        self.assertEqual(p["call"], "str(app.caller('go').kind)")
        self.assertEqual(p["expected"]["value"], "`list[int]`")
        self.assertEqual(p["result_source"]["observation"], "text")
        for other in (
            text.replace("`kind`", "`alias`"),
            text.replace("I expected", "I got"),
            text.replace("response.kind", "another.kind"),
            text.replace("print(response.kind", "print(str(response.kind)"),
            text.replace("and only", "or alternatively"),
            text.replace("only `ok` in `remark`", "only `ok` in `kind`"),
            text + "\nI retract that answer.",
        ):
            self.assertIsNone(self.decide(other, self.prior(other, "app.caller('go')", 3))["expected"])

    def test_explicit_numeric_print_checks_exact_spelling(self):
        text = """Example
```py
response = caller('a')
print(response.price)
# Actual: 1
# Expected: 1.0
```"""
        row = self.decide(text, self.prior(text, "app.caller('a')", 3))
        self.assertEqual(row["call"], "str(app.caller('a').price)")
        self.assertEqual(row["expected"]["value"], "1.0")

    def test_print_and_return_require_matching_section_meanings(self):
        text = """Reproduce this
```python
from app import caller as first
print(first('ok'))
```
## Expected output
The code prints `true`.
## Actual output
The code prints `TRUE`."""
        row = self.decide(text, self.prior(text, "app.caller('ok')", 4))
        self.assertEqual(row["expected"], {"status": "ok", "value": ["true"]})
        self.assertEqual(row["call"], "str(app.caller('ok')).splitlines()")
        self.assertEqual(row["result_source"]["label"], 6)
        for other in (
            text.replace("Actual", "Expected"),
            text.replace("`TRUE`", "`true`"),
            text.replace("prints", "returns"),
            text.replace("first('ok')", "first('different')"),
            text.replace("Expected", "Old"),
            text.replace("print(first('ok'))", "print(first('ok'), 'extra')"),
            text + "\nI swapped the details.",
        ):
            self.assertIsNone(self.decide(other, self.prior(other, "app.caller('ok')", 4))["expected"])
        returns = (
            text.replace("print(first('ok'))", "app.caller('ok')")
            .replace("prints", "returns")
            .replace("`true`", "`0`")
            .replace("`TRUE`", "`None`")
        )
        typed = self.decide(returns, self.prior(returns, "app.caller('ok')", 4))
        self.assertIs(type(typed["expected"]["value"]), int)
        self.assertEqual(typed["call"], "app.caller('ok')")

    def test_expect_exception_even_when_the_earlier_value_is_an_object(self):
        text = """Cannot read empty flags
```
>>> caller('!')
<Item object>
```

I think this should be a SyntaxError, because that symbol is invalid."""
        row = self.decide(text, self.prior(text, "app.caller('!')", 3))
        self.assertEqual(row["call"], "app.caller('!') is not None")
        self.assertEqual(row["expected"], {"status": "exception", "exception": "SyntaxError"})
        src = service.draft(self.catalog, row["spec"], row["expected"])["test"]["source"]
        self.assertIn("assertRaises", src)
        self.assertIn("SyntaxError", src)
        self.assertNotIn("assertTrue(", src)
        for other in (
            text.replace("should be", "should not be"),
            text.replace("should be", "should return"),
            text.replace("should be", "might be"),
            text.replace("SyntaxError,", "SyntaxError or NameError,"),
            text.replace("SyntaxError,", "SyntaxError object,"),
            text.replace("SyntaxError,", "SyntaxError?"),
            text.replace("caller('!')", "caller('!!')"),
            text.replace("<Item object>", "SyntaxError: error"),
            text.replace("<Item object>", "<Item object>\n>>> caller('x')"),
            text + "\nI actually meant to provide an example for a different library.",
        ):
            with self.subTest(body=other):
                self.assertIsNone(self.decide(other, self.prior(other, "app.caller('!')", 3))["expected"])

    def test_named_exception_in_two_sessions_and_prose(self):
        text = """caller should raise an IndexError here.
Current:
```
>>> print(caller([]))
None
```
Proposed:
```
>>> print(caller([]))
IndexError: list is empty
```"""
        p = self.decide(text)
        self.assertEqual(p["call"], "app.caller([]) is not None")
        self.assertEqual(p["expected"]["exception"], "IndexError")
        for other in (
            text.replace("raise an IndexError", "raise a KeyError"),
            text.replace("raise an IndexError", "never return None"),
            text.replace("should raise", "should not raise"),
            text.replace("raise an IndexError", "raise an IndexError or TypeError"),
            text.replace("caller([])", "caller([1])", 1),
            text.replace("IndexError: list is empty", "I would like a better error"),
            text.replace("Proposed", "Reference in another API"),
            text.replace("caller", "x.caller").replace(
                ">>> print", ">>> import foreign as x\n>>> print", 1
            ),
            text.replace("caller", "other.caller"),
            text.replace(">>> print", ">>> old = 3\n>>> print", 1),
        ):
            self.assertFalse(self.decide(other))

    def test_evidence_table_needs_the_signature_and_both_readings(self):
        text = """The columns should match the reference parser.
| Input | `fields()` | Reference |
| --- | --- | --- |
| `'x y'` | `x, x2, y` | `x, y` |"""

        def choose(text, replies, call="app.fields('x y')", calls=0):
            old = self.prior(text, call, 4)
            old["usage"].update(input_tokens=0, output_tokens=0, model_ms=0, calls=calls)
            engine = Mock()
            engine.complete.side_effect = [model.Completion(reply, 29, 1, 5) for reply in replies]
            value = report_reader.refine(old, self.snapshot, {"body": text}, model=engine)
            self.assertEqual(value["usage"]["calls"], engine.complete.call_count + calls)
            self.assertLessEqual(value["usage"]["calls"], 4)
            return value["plan"]

        yes = ["TARGET", "MATCH"]
        self.assertEqual(choose(text, yes)["expected"]["value"], ["x", "y"])
        self.assertIsNone(choose(text, ["TARGET", "MISMATCH"])["expected"])
        self.assertIsNone(choose(text, ["CURRENT"])["expected"])
        self.assertIsNone(choose(text, ["TARGET!"])["expected"])
        self.assertIsNone(choose(text, yes, calls=3)["expected"])
        self.assertIsNone(choose(text, yes, "app.fields('x')")["expected"])
        self.assertIsNone(
            choose(text.replace("fields()", "caller()"), yes, "app.caller('x y')")["expected"]
        )
        self.assertIsNone(choose(text.replace("`x, y`", "`x, y, x`"), yes)["expected"])
        self.assertIsNone(choose(text.replace("`x, y`", "`x, ?`"), yes)["expected"])
        self.assertIsNone(choose(text + "\n| `'x y'` | `x, z` | `x, z` |", yes)["expected"])
