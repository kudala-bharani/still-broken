"""Behavior under corrections, current values and transcripts in the editor."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from workbench import answer_review as editor


def proposal(basis, value=3, method="statement", label=1):
    return dict(
        call="loom.convert('3')",
        line=1,
        mapping="proposal",
        basis=basis,
        expected={"status": "ok", "value": value},
        result_source={"method": method, "label": label},
    )


def answer(plan, *alternatives):
    return dict(
        version="repo-v9",
        plan=plan,
        alternatives=list(alternatives),
        draft={"test": "old"},
        suggestion={"answer": "old"},
        usage={"calls": 1},
        events=[{"stage": s, "detail": s} for s in ("read", "mapping", "evidence", "review", "validate")],
    )


class AnswerReview(TestCase):
    def protect(self, text, *rows):
        raw = answer(*(rows or (proposal(text),)))
        before = deepcopy(raw)
        screened = editor.protect(raw, {"body": text})
        self.assertEqual(raw, before)
        self.assertEqual(screened["usage"], raw["usage"])
        self.assertEqual(screened["version"], editor.PLANNER_VERSION)
        return screened

    def test_withdrawn_examples_clear_stale_artifacts_and_events(self):
        basis = "I expect `3`."
        for tail in (
            "Ignore the example.",
            "I take that back.",
            "This is the wrong dataset.",
            "The old assertion needs to change.",
            "That is no longer valid.",
        ):
            with self.subTest(tail=tail):
                value = self.protect(basis + " " + tail, proposal(basis))
                r = value["plan"]
                self.assertEqual(r["call"], proposal(basis)["call"])
                self.assertIsNone(r["expected"])
                self.assertEqual(r["basis"], "")
                self.assertNotIn("result_source", r)
                self.assertIn("withdrawn", r["mapping"])
                self.assertNotIn("draft", value)
                self.assertNotIn("suggestion", value)
                self.assertEqual([e["stage"] for e in value["events"]], ["read", "mapping", "review"])

    def test_local_correction_can_survive_an_earlier_retraction(self):
        fix = "Corrected test is `assert loom.convert('3') == 3`"
        text = "Forget that assertion.\n" + fix
        self.assertEqual(self.protect(text, proposal(fix))["plan"], proposal(fix))
        self.assertIsNone(self.protect(text + "\nIgnore that.", proposal(fix))["plan"]["expected"])
        self.assertIsNone(self.protect(text, proposal(fix, value=4))["plan"]["expected"])

    def test_code_and_html_template_text_do_not_retract_an_assertion(self):
        for ignored in (
            "`wrong branch`",
            "```py\nprint('wrong branch')\n```",
            "~~~py\n# ignore that\n~~~",
            ">>> print('wrong input')",
            "<!-- wrong dataset -->",
        ):
            row = proposal("Expected `3`.")
            self.assertEqual(self.protect(ignored + "\nExpected `3`.", row)["plan"], row)

    def test_current_value_is_compared_by_type(self):
        basis = "Actual result `3`. We expected `4`."
        value = self.protect(basis, proposal(basis), proposal(basis, value=4))
        self.assertIsNone(value["plan"]["expected"])
        self.assertEqual(value["alternatives"], [proposal(basis, value=4)])
        other = "Got `False` but I expected `0`."
        self.assertEqual(self.protect(other, proposal(other, 0))["plan"]["expected"]["value"], 0)
        self.assertIsNone(self.protect(other, proposal(other, False))["plan"]["expected"])
        self.assertEqual(self.protect("Currently `run()`. Expected `3`.")["plan"]["expected"]["value"], 3)

    def test_repl_requires_a_positive_label_on_the_cited_line(self):
        txt = "Incorrect output\nExpected result\n>>> loom.convert('3')\n3"
        for label in (None, False, True, -1, 0, 1, 3, 4, 5):
            self.assertIsNone(
                self.protect(txt, proposal(txt, method="repl", label=label))["plan"]["expected"]
            )
        self.assertIsNotNone(self.protect(txt, proposal(txt, method="repl", label=2))["plan"]["expected"])

    def test_alternatives_are_screened_even_on_abstention(self):
        txt = "I am seeing `3`."
        value = self.protect(txt, None, proposal(txt))
        self.assertIsNone(value["plan"])
        self.assertIsNone(value["alternatives"][0]["expected"])
        self.assertEqual(self.protect(txt, None)["alternatives"], [])

    def test_main_path_uses_frozen_first_decision_once(self):
        report = {"body": "This is wrong. I got `3`."}
        raw = answer(proposal(report["body"]))
        events = []

        def start(*args, **kwargs):
            kwargs["progress"]("read", 1, 2)
            return raw

        with patch.object(editor.claim_planner, "investigate", side_effect=start) as read:
            result = editor.investigate(
                object(), report, model=object(), progress=lambda *m: events.append(m)
            )
        read.assert_called_once()
        self.assertIsNone(result["plan"]["expected"])
        self.assertEqual(events[0], ("read", 1, 3))
        self.assertEqual(events[-1][1], events[-1][2])
        self.assertIn("Checking example setup", events[-2][0])
