"""Synthetic controls for binding reported inputs to complete expectations."""

import ast
import unittest
from unittest import mock

from workbench import bindings, report_links


def answer(text, call="app.convert(2)", names=("app.convert",), *, typed=None):
    # All inputs here are fixed test fixtures. Untrusted input goes through the
    # separate worker in workbench.grounded.
    if typed is None:
        typed = bindings.blank(text, bindings.outputs(text))
    return report_links.resolve(text, typed, [(call, list(names))])["answers"][0]


def find(text, *args, **kwargs):
    return answer(text, *args, **kwargs).get("answer", {}).get("expected")


def ok(value):
    return {"status": "ok", "value": value}


class ReportLinks(unittest.TestCase):
    def test_map_precedes_selected_call_and_keeps_exact_types(self):
        text = """A translation is missing

### Expected behaviour
2 -> zwei
3 -> drei

### Actual behaviour
2 -> two

### Steps to reproduce
* convert(2)
"""
        result = answer(text)["answer"]
        self.assertEqual(result["expected"], ok("zwei"))
        self.assertEqual((result["label"], result["line"], result["end"]), (3, 4, 4))
        for key in ("True", "2.0", "1 + 1", "'2'", "4"):
            with self.subTest(key=key):
                self.assertIsNone(find(text.replace("2 -> zwei", key + " -> zwei")))
        self.assertIsNone(find(text + "convert(2, language='de')\n"))

    def test_repl_outputs_have_one_to_one_positions_or_none(self):
        example = """## Expected output
```pycon
>>> inputs = [1, 2, 3]
>>> for item in inputs:
...     convert(item)
...
'first'
'second'
'third'
```
"""
        link = answer(example)["answer"]
        self.assertEqual((link["expected"], link["line"]), (ok("second"), 8))
        for change in (
            example.replace("2, 3", "2, 2"),
            example.replace("'third'\n", ""),
            example.replace("'first'", "convert(1)"),
            example.replace("'third'", "'extra'\n'last'"),
            example.replace("Expected", "Unexpected"),
            example.replace("Expected", "Current"),
            example.replace("convert(item)", "convert(2)"),
            example.replace(">>> for item in inputs:", ">>> for item in reversed(inputs):"),
            example.replace("convert(item)", "convert(item)\n...     print(item)"),
        ):
            self.assertIsNone(find(change), change)

    def test_single_transcript_cannot_borrow_from_another_command(self):
        example = """## Expected
```pycon
>>> convert(1)
'one'
>>> convert(2)
'two'
```"""
        self.assertEqual(find(example), ok("two"))
        self.assertIsNone(find(example.replace("convert(2)", "convert(9)")))

    def test_scoped_sentences_comments_and_silence(self):
        self.assertEqual(find("`convert(2)` should return `0`. It returns an error."), ok(0))
        self.assertEqual(find("convert(2) # None; expected False"), ok(False))
        self.assertEqual(find("convert(2) # should be None"), ok(None))
        self.assertEqual(
            find("x = convert(2)\n\nThe value in `x` should be `('a', 3)`."),
            ok({"$kind": "tuple", "items": ["a", 3]}),
        )
        self.assertEqual(
            find("convert(2)\nI had expected a `TypeError` here. It returns 2."),
            {"status": "exception", "exception": "TypeError"},
        )
        for change in [
            "`convert(3)` should return `0`. `convert(2)` gives 2.",
            "convert(2)\nExpected: `a_day(2)`",
            "convert(2)\nExpected: 2 or 3",
            "convert(2)\nExpected: 3?",
            "convert(2)\nExpected: the integer 2.0",
            "convert(2)\nExpected: 1\nExpected: True",
            "convert(2)\nShould not return 9",
            "convert(2) # 1\n# raises TypeError",
            "convert(2)\nExpected: -3.0 for another call",
            "x = convert(2)\nThe value in `y` should be `2`.",
            "convert(2)\nThe other function should return `0`.",
            "convert(2)\nIt should return 2. Or 5 would work.",
            "convert(2)\nIf configured differently, it should return 3.",
            "convert(2)\nThe title should be '2'.",
        ]:
            self.assertIsNone(find(change), change)

    def test_rejected_test_with_explicit_correction(self):
        text = """```py
original=2
result=convert(original)
self.assertEqual(result,'b')
```

I believe the result should be 'B', not 'b'."""
        self.assertEqual(answer(text)["answer"]["method"], "correction")
        self.assertEqual(find(text), ok("B"))
        for change in (
            "This assertion records what the current build does.",
            "The test is obsolete.",
            "Which one should we follow?",
            "Neither change has been approved.",
        ):
            self.assertEqual(answer(text + "\n" + change)["state"], "disputed")

    def test_labeled_block_preserves_whitespace_and_result_type(self):
        code = "```python\nfrom app import convert as translate\ntranslate(2)\n```"
        text = f"{code}\n**Expected behavior**\n```\n['  a', 'β', 'c  ']\n```"
        self.assertEqual(find(text), ok(["  a", "β", "c  "]))
        for invalid in (
            "('x' 'y')",
            "['a'] or ['b']",
            "3 # lines",
            "list(['a'])",
            "new Project()",
            "{'x': 1, 'x': 2}",
            "1e309",
            "[...",
            "{'$kind': 'tuple', 'items': []}",
        ):
            self.assertIsNone(find(text.replace("['  a', 'β', 'c  ']", invalid)), invalid)
        self.assertIsNone(find(text.replace("app import", "other import")))
        self.assertIsNone(find(text[:-3]))
        raw = f"{code}\nExpected\n```\nA divider\n   - first   \n```\nActual\n```\nA divider\n- first\n```"
        self.assertEqual(find(raw), ok("A divider\n   - first   "))
        self.assertIsNone(find(raw.replace("A divider", "...")))
        self.assertIsNone(find("Bug in trailing newlines\n" + raw))

    def test_preserves_projection_scope(self):
        text = """```python
converted=app.convert(2)
print(converted)
```
### Expected output
```html
<p>One</p>

  <p>Two</p>
```"""
        result = answer(text)["answer"]
        self.assertEqual(result["observe"], "lines")
        self.assertEqual(result["expected"], ok(["<p>One</p>", "", "  <p>Two</p>"]))
        self.assertIsNone(find(text.replace("print(converted)", "print(repr(converted))")))
        self.assertIsNone(find(text.replace("print(converted)", "print(converted.strip())")))
        self.assertIsNone(find(text.replace("Expected output", "Actual output")))
        self.assertIsNone(find("Please keep the line endings.\n" + text))
        comment = "```py\nprint(app.convert(2))\n# Actual: <b>!</b>\n# Expected: <b>?</b>\n```"
        self.assertEqual(find(comment), ok(["<b>?</b>"]))

    def test_sensitive_to_distinct_examples_and_result_subjects(self):
        self.assertIsNone(find("```\napp.convert(2)\napp.convert(3)\n```\nExpected: 4"))
        self.assertIsNone(find("```\napp.convert(2)\nother(3)\n```\nExpected: 4"))
        self.assertIsNone(find("answer=app.convert(2)\nprint(len(answer))\nExpected: 4"))
        self.assertIsNone(find("answer=app.convert(2)\nprint(answer[0])\nExpected: 4"))
        self.assertIsNone(find("other.convert(2)\nExpected: 4"))

    def test_empty_variants_must_share_shape_and_materialization(self):
        text = """```python
list(convert([]))
```
Same happens with the sizes option.
```python
list(convert([],sizes=[]))
```
Expected result
The result should be an empty list, matching other functions for empty input."""
        call = "list(app.convert([]))"
        self.assertEqual(find(text, call), ok([]))
        for changed in (
            text.replace("sizes=[]", "sizes=[2]"),
            text.replace("Same happens", "Also tested"),
            text.replace("[],sizes", "[3],sizes"),
            text.replace("empty input", "bad input"),
        ):
            self.assertIsNone(find(changed, call), changed)

    def test_ordered_token_preservation_is_not_fuzzy_string_matching(self):
        text = """```py
app.convert("देव भाषा")
app.convert("café")
```
**What you expected**
`'café'`, `'देव-भाषा'`: retain the marks."""
        wanted = "app.convert('देव भाषा')"
        self.assertEqual(find(text, wanted), ok("देव-भाषा"))
        for change in (
            text.replace("देव-भाषा", "देव-भाष"),
            text.replace("café'", "देव भाषा'"),
            text.replace("café'", "cafe'"),
            text.replace("What you expected", "What happened"),
        ):
            self.assertIsNone(find(change, wanted), change)

    def test_parsing_is_a_property_only_if_requested_across_inputs(self):
        text = "app.parse(1)\napp.parse(2)\nExpected: all of them parse."
        result = answer(text, "app.parse(2)", ["app.parse"])["answer"]
        self.assertEqual(result["observe"], "non_none")
        self.assertEqual(result["expected"], ok(True))
        for change in ("most of them parse", "all of them parse, except the second", "some should parse"):
            self.assertIsNone(
                find(text.replace("all of them parse", change), "app.parse(2)", ["app.parse"])
            )

    def test_final_method_needs_matching_input_order_and_terminal_arguments(self):
        text = """```py
for item in ["FIND a","FIND b"]:
    tree = app.parse(item)
    print("->", tree.sql(dialect="old"))
```
Expected output:
round-trip SQL `FIND COLUMN a` / `FIND COLUMN b`"""

        def result(s):
            return answer(s, "app.parse('FIND b')", ["app.parse"]).get("answer")

        self.assertEqual(result(text)["kwargs"], {"dialect": "old"})
        self.assertEqual(result(text)["expected"], ok("FIND COLUMN b"))
        for invalid in (
            text.replace("COLUMN b", "COLUMN a"),
            text.replace("b`", "x`"),
            text.replace("tree.sql", "tree.execute"),
            text.replace('dialect="old"', "dialect=get()"),
        ):
            self.assertIsNone(result(invalid))

    def test_contrast_requires_single_exact_container_change(self):
        text = """Good:
```pycon
In [1]: print(f.format(['a']*2, widths=[2, 4]))
| a |  a   |
```
Bad:
```pycon
In [2]: print(f.format(['a']*2, widths=(2, 4)))
TypeError: incompatible types
```"""

        def contrast(s):
            return report_links.resolve(s, bindings.blank(s, bindings.outputs(s)), [])["contrast"]

        result = contrast(text)
        self.assertEqual(result["input"]["args"], [["a", "a"]])
        self.assertEqual(result["input"]["kwargs"], {"widths": {"$kind": "tuple", "items": [2, 4]}})
        self.assertEqual(result["answer"]["expected"], ok(["| a |  a   |"]))
        for invalid in (
            text.replace("2, 4)", "4, 2)"),
            text.replace("TypeError", "Warning"),
            text.replace("*2", "*99999"),
            text.replace("['a']", "[[]]"),
            text.replace("Good:", "Earlier:"),
            text.replace("f.format", "get().format"),
            text.replace("f.format", "f._private"),
        ):
            self.assertIsNone(contrast(invalid), invalid)

    def test_never_evaluate_snippets_or_treat_commands_as_literals(self):
        text = "app.convert(2)\nExpected result:\n```python\n__import__('example').read()\n```"
        with mock.patch.object(ast, "literal_eval", side_effect=AssertionError):
            self.assertIsNone(find(text))
        self.assertIsNone(report_links.resolve("x" * 32001, "x", []))
        self.assertIsNone(report_links.resolve("x", "", []))
