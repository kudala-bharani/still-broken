"""Check ownership of literal results even when the model always agrees."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from tests import test_paired_reader as base
from tests.test_semantic_reader import Reply
from workbench import contract, paired_planner as planner


SCALAR = """Unexpected sign
```python
import kit
first = kit.format_token(-4)
other = kit.format_token(-5)
```
`first` should come back as the string `'4'`. I get `'-4'` instead."""
COLUMNS = """Empty results
|Received|Call|Expected return|
|:---|---|---:|
|`[1]`|`kit.collect([1], count=0)`|`[]`|
|`[2]`|`kit.collect([2], count=1)`|`[2]`|
"""
DISPLAY = """Visible spelling
```python
print(kit.format_token(12))
```
Expected stdout
```text
"row"

12
```
Either line ending convention is fine."""
INLINE = """Show the text
```python
print(kit.format_token('12'))
```
Expected visible text: `012`"""


def choices(text):
    return base.read(text, None)


class Ownership(unittest.TestCase):
    def test_only_the_named_assignment(self):
        (p,) = choices(SCALAR)
        self.assertEqual((p["call"], p["expected"]), ("kit.format_token(-4)", base.ok("4")))
        self.assertFalse(p["strong"])
        self.assertEqual((p["line"], p["label"]), (4, 7))
        for alternate in (
            SCALAR.replace("`first`", "This"),
            SCALAR.replace("`first`", "`missing`"),
            SCALAR.replace("other =", "first ="),
            SCALAR.replace("other =", "first = 'lost'\nother ="),
            SCALAR.replace("string", "integer"),
            SCALAR.replace("`'4'`.", "`'4'` or `'5'`."),
            SCALAR.replace("should", "should not"),
        ):
            with self.subTest(alternate=alternate):
                self.assertEqual(choices(alternate), [])

    def test_unresolved_sibling_is_still_a_competing_call(self):
        text = SCALAR.replace("-5", "external").replace("`first`", "It")
        self.assertEqual(choices(text), [])

    def test_full_return_and_literal_type(self):
        text = "I tried `kit.Entry(2.5).render()`. I was looking for `2.5` back, a float."
        (p,) = choices(text)
        self.assertEqual(p["expected"], base.ok(2.5))
        for other in (
            text.replace("2.5`", "load()`"),
            text.replace("looking for", "looking for about"),
            text.replace("looking for", "looking for at least"),
            text.replace("2.5`", "'a' 'b'`"),
            text.replace("I was looking for", "The prefix should be"),
            text.replace("I was looking for", "My wrapper prints"),
        ):
            self.assertEqual(choices(other), [])

    def test_prioritize_the_columns_and_keep_types(self):
        (row,) = choices(COLUMNS)
        self.assertEqual(row["expected"], base.ok([]))
        self.assertEqual((row["line"], row["label"], row["line_out"]), (4, 2, 4))
        self.assertTrue(row["strong"])
        self.assertEqual(choices(COLUMNS.replace("Received", "Yesterday")), [])
        self.assertEqual(choices(COLUMNS.replace("Expected return", "Today")), [])
        self.assertEqual(choices(COLUMNS.replace("`[]`", "`repr([])`")), [])
        self.assertEqual(choices(COLUMNS.replace("`[]`", "`…`")), [])
        self.assertEqual(choices(COLUMNS.replace("`[]`", "`[1]`")), [])
        self.assertEqual(
            choices(COLUMNS.replace("[2], count=1", "[1], count=0").replace("`[2]`|`kit", "`[4]`|`kit")),
            [],
        )
        self.assertEqual(choices(COLUMNS + "\nI reversed expected and actual."), [])

    def test_equation_requires_explicit_request(self):
        intro = "Here is the comparison I need to hold"
        for equation in ("False == kit.collect([])", "kit.collect([]) == False"):
            text = intro + "\n\n`" + equation + "`"
            (row,) = choices(text)
            self.assertEqual(row["call"], "kit.collect([])")
            self.assertIs(contract.decode(row["expected"]["value"]), False)
            self.assertFalse(row["strong"])
            self.assertEqual(choices(text.replace(intro, "Here is a comparison that passes")), [])
            self.assertEqual(choices(text.replace("False", "kit.collect([1])")), [])
            self.assertEqual(choices(text.replace("False", "1 == False")), [])

    def test_print_scope_is_explicit(self):
        (entry,) = choices(DISPLAY)
        self.assertEqual(entry["method"], "layout")
        self.assertEqual(entry["expected"], base.ok(['"row"', "", "12"]))
        self.assertEqual(choices(DISPLAY.replace("Expected stdout", "Current stdout")), [])
        self.assertEqual(
            choices(
                DISPLAY.replace("Either line ending convention is fine.", "The final newline matters.")
            ),
            [],
        )
        self.assertEqual(choices(DISPLAY.replace("print(", "print('prefix', ")), [])
        self.assertEqual(choices(INLINE.replace("print(", "print('item', ")), [])
        self.assertEqual(choices(INLINE.replace("012", "012...")), [])


class Host(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.PairedPlanner.setUpClass()
        cls.source = base.PairedPlanner.source

    def prior(self, *args, **kwargs):
        return base.PairedPlanner().prior(*args, **kwargs)

    def test_no_invented_value_and_no_unilateral_confirmation(self):
        prior = self.prior("kit.format_token(-4)")
        for replies in (["0"], ["1", "NO"], ["1", "'5'"]):
            out = planner.refine(prior, self.source, SCALAR, model=Reply(*replies))
            self.assertIsNone(out["plan"]["expected"])
        out = planner.refine(prior, self.source, SCALAR, model=Reply("1", "YES"))
        self.assertEqual(out["plan"]["expected"], base.ok("4"))
        self.assertEqual(out["plan"]["basis"], SCALAR.splitlines()[-1])
        self.assertEqual(out["usage"]["calls"], 3)
        self.assertIsNone(planner.refine(prior, self.source, SCALAR)["plan"]["expected"])
        prior["usage"]["calls"] = 3
        self.assertIsNone(planner.refine(prior, self.source, SCALAR, model=Reply("1"))["plan"]["expected"])

    def test_scope_column_and_visible_check(self):
        prior = self.prior()
        out = planner.refine(prior, self.source, COLUMNS)
        self.assertEqual(out["plan"]["call"], "kit.collect([1], count=0)")
        self.assertEqual(out["plan"]["expected"], base.ok([]))
        out = planner.refine(prior, self.source, INLINE, model=Reply("1", "YES"))
        self.assertEqual(out["plan"]["call"], "str(kit.format_token('12')).splitlines()")
        self.assertEqual(out["plan"]["expected"], base.ok(["012"]))
        (claim,) = choices(INLINE)
        with self.assertRaises(ValueError):
            planner._compile(
                dict(claim, expected=base.ok(["12"])), INLINE.splitlines(), base.PairedPlanner.catalog
            )
        with self.assertRaises(ValueError):
            planner._compile(dict(claim, strong=True), INLINE.splitlines(), base.PairedPlanner.catalog)

    def test_prior_expected_can_be_retracted(self):
        previous = self.prior("kit.format_token(-4)")
        previous["plan"].update(
            expected=base.ok("-4"),
            basis=SCALAR.splitlines()[-1],
            result_source=dict(method="wording", line=7, label=7, end=7, observation="same"),
        )
        updated = planner.refine(previous, self.source, SCALAR, model=Reply("1", "YES"))
        self.assertEqual(updated["plan"]["expected"], base.ok("4"))
        self.assertEqual(updated["usage"]["dropped_expectations"], 1)
        for problem in (
            "I cannot tell which example was selected.",
            "The labels were reversed.",
            "I withdraw the earlier assertion.",
            "Our own wrapper has the same name.",
            "The copy lost its parent message.",
            "The author hasn't clarified which spelling was meant.",
        ):
            with patch.object(planner, "_bounded", side_effect=AssertionError("Unsafe evidence")):
                out = planner.refine(
                    previous, self.source, SCALAR + "\n" + problem, model=Reply("1", "YES")
                )
            self.assertIsNone(out["plan"]["expected"])
            self.assertNotIn("result_source", out["plan"])
            self.assertEqual(out["plan"]["basis"], "")

    def test_intervening_mutation_cannot_be_erased(self):
        report = """```python
xs = [12]
k = kit.Entry(xs)
xs.append(13)
k.render()
```
It must return `'12'`."""
        prior = self.prior("kit.Entry([12]).render()")
        prior["plan"].update(line=5, expected=base.ok("12"), basis=report.splitlines()[-1])
        out = planner.refine(prior, self.source, report, model=Reply("1", "YES"))
        self.assertIsNone(out["plan"]["expected"])
        self.assertIn("setup", out["plan"]["mapping"])
        # An unrelated later mutation, or an invalidation from a
        # previous block, must not erase an already established result.
        fresh = report.replace("xs.append(13)\nk.render()", "k.render()\nxs.append(13)\nk.render()")
        prior["plan"]["line"] = 4
        self.assertEqual(planner.refine(prior, self.source, fresh)["plan"], prior["plan"])
        text = report + "\n" + fresh
        prior["plan"]["line"] = len(report.splitlines()) + 4
        self.assertEqual(planner.refine(prior, self.source, text)["plan"], prior["plan"])
