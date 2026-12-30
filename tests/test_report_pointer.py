"""Only original text, bound to this call, can enter the optional citation reader."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from workbench import report_pointer as pointer

CALL = "example.format(10)"


def proposed(text, index, stop=None):
    return {
        "call": CALL,
        "state": "offered",
        "route": "model",
        "elapsed_ms": 1,
        "conflict": False,
        "untrusted": "drop this",
        "candidate": {
            "line": index,
            "end": stop or index,
            "kind": "value",
            "literal": "'not in report'",
            "quote": "\n".join(text.splitlines()[index - 1 : stop or index]),
        },
    }


class ReportPointerTests(unittest.TestCase):
    def test_date_fragments_are_never_suggested_or_serialized(self):
        text = CALL + "\r\n# Expected 2030-03-27\r\nMore detail"
        item = proposed(text, 2)
        item["candidate"]["literal"] = "27"
        view = pointer.redact(item, text, 1)
        self.assertEqual(
            set(view), {"call", "route", "elapsed_ms", "version", "conflict", "state", "citation"}
        )
        self.assertEqual(view["state"], "evidence")
        self.assertEqual(
            view["citation"],
            {"before": CALL, "after": "More detail", "line": 2, "end": 2, "quote": "# Expected 2030-03-27"},
        )
        self.assertNotIn("literal", str(view))

    def test_quoted_display_is_never_typed_as_mapping(self):
        text = CALL + '\nExpected output\n```\n{ "tag": 1 }\n```'
        item = proposed(text, 4)
        item["candidate"]["literal"] = "{'tag': 1}"
        view = pointer.redact(item, text, 1)
        self.assertEqual(view["citation"]["quote"], '{ "tag": 1 }')
        self.assertIn("Expected output", view["citation"]["before"])
        self.assertNotIn("candidate", view)

    def test_unrelated_examples_remote_and_non_prescriptive_text_stay_hidden(self):
        for body in [
            CALL + "\nother(4) # expected 5",
            CALL + "\n" * 9 + "Expected 0",
            CALL + "\nThree characters at index 9",
            CALL + "\nresult.value()\nExpected 9",
            CALL + "\n    example.format(500)\nI want 50.",
        ]:
            with self.subTest(body=body):
                view = pointer.redact(proposed(body, len(body.splitlines())), body, 1)
                self.assertEqual(view["state"], "unclear")
                self.assertNotIn("citation", view)

    def test_invalid_markers_and_edited_quotations_fail_closed(self):
        body = CALL + "\nExpected 10"
        for key, bad in [
            ("line", 0),
            ("line", 2.0),
            ("line", True),
            ("end", 1),
            ("end", 3),
            ("end", None),
            ("quote", "expected 10"),
            ("quote", "Expected 10\n"),
        ]:
            item = proposed(body, 2)
            item["candidate"][key] = bad
            self.assertNotIn("citation", pointer.redact(item, body, 1))
        for anchor in (False, None, 0, 3, "1"):
            self.assertNotIn("citation", pointer.redact(proposed(body, 2), body, anchor))

    def test_context_is_bounded_and_never_truncates_a_claim(self):
        body = "z" * 800 + "\n" + CALL + "\nExpected result\n`☃`\n" + "x" * 800
        quote = pointer.redact(proposed(body, 4), body, 2)["citation"]
        self.assertEqual(quote["before"], CALL + "\nExpected result")
        self.assertEqual(quote["after"], "")
        self.assertEqual(quote["quote"], "`☃`")

    def test_no_answer_leaves_the_reader_for_any_of_the_240_paired_decisions(self):
        from benchmarks.assistance import transfer, transfer_score
        from benchmarks.repository.trial import get

        records = get(transfer_score.LEDGER)["records"]
        inspected = 0
        for key, text, call in transfer.cases(transfer_score.HERE / "pairs"):
            for arm in transfer.ARMS:
                info = records[f"{key}-{arm}.json"]["info"]
                self.assertEqual(info["call"], call)
                # Giving every selected excerpt the closest possible anchor tests
                # the strongest allowed disclosure. This measures no new score.
                anchor = info.get("candidate", {}).get("line", 1)
                view = pointer.redact(info, text, anchor)
                self.assertNotIn(view["state"], ["offered", "accepted"])
                self.assertFalse(set(view).intersection({"literal", "expected", "candidate", "kind"}))
                if "citation" in view:
                    citation = view["citation"]
                    self.assertEqual(set(citation), {"line", "end", "quote", "before", "after"})
                    self.assertIn(citation["quote"], text)
                inspected += 1
        self.assertEqual(inspected, 240)

    def test_lookup_never_creates_a_test_or_preserves_an_adoption_instruction(self):
        text = CALL + "\nI expected 10."
        value = {"plan": {"call": CALL, "line": 1, "expected": None}, "events": []}

        def fake(value, *args, **kwargs):
            value["suggestion"] = proposed(text, 2)
            value["events"].append({"stage": "expectation", "detail": "Accept a guess"})

        with patch.object(pointer.result_review, "attach", fake):
            pointer.attach(value, {"body": text}, engine=None, enabled=True)
        self.assertIsNone(value["plan"]["expected"])
        self.assertEqual(value["suggestion"]["state"], "evidence")
        self.assertNotIn("guess", str(value))
        self.assertNotIn("not in report", str(value))
        self.assertNotIn("test", value)
        self.assertNotIn("ticket", value)

    def test_disabled_lookup_removes_stale_data_without_a_model_request(self):
        value = {
            "plan": {"call": CALL, "line": 1, "expected": None},
            "events": [],
            "suggestion": {"state": "offered"},
        }
        pointer.attach(value, {"body": CALL}, engine=object(), enabled=False)
        self.assertNotIn("suggestion", value)
        self.assertFalse(value["events"])
