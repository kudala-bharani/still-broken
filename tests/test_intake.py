"""Public issue import and report construction. No GitHub traffic or credentials."""

from __future__ import annotations

import http.client
import json
import unittest
from unittest.mock import patch

from stillbroken.intake import (
    MAX_ISSUE_BYTES,
    MAX_TEXT,
    ImportFailure,
    fetch_issue,
    issue_references,
    parse_issue_url,
    report_text,
)

ISSUE = "https://github.com/pallets/click/issues/3185"


class IssueImportTests(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch("stillbroken.intake.http.client.HTTPSConnection"))
        self.client = self.connect.return_value
        self.response = self.client.getresponse.return_value
        self.response.status = 200

    def respond(self, **values):
        payload = {"number": 3185, "title": "Optional flag", "body": "See #3130", **values}
        self.response.read.return_value = json.dumps(payload).encode()

    def test_only_the_canonical_issue_is_requested(self):
        self.respond(body="Compare #3130 and https://github.com/pallets/click/issues/3084")
        url = f"  {ISSUE}/?view=thread#issuecomment-1234  "
        self.assertEqual(parse_issue_url(url), ("pallets/click", 3185))
        item = fetch_issue(url)
        self.connect.assert_called_once_with("api.github.com", timeout=8)
        self.client.request.assert_called_once()
        args, kwargs = self.client.request.call_args
        self.assertEqual(args, ("GET", "/repos/pallets/click/issues/3185"))
        self.assertFalse({"authorization", "cookie"}.intersection(k.lower() for k in kwargs["headers"]))
        self.response.read.assert_called_once_with(MAX_ISSUE_BYTES + 1)
        self.assertEqual((item["url"], item["package"]), (ISSUE, "click"))
        self.assertEqual([r["number"] for r in item["links"]], [3130, 3084])
        self.client.close.assert_called_once()

    def test_empty_body_and_an_unmapped_repository(self):
        self.respond(body=None)
        item = fetch_issue("https://github.com/another-org/example.py/issues/3185")
        self.assertEqual(item["body"], "")
        self.assertIsNone(item["package"])
        self.assertEqual(report_text(item), "Optional flag")

    def test_invalid_urls_fail_before_connecting(self):
        for url in (
            None,
            "",
            [],
            12,
            "https://github.com/pallets/click/issues/0",
            "http://github.com/pallets/click/issues/42",
            "https://github.com.example.test/pallets/click/issues/42",
            "https://user@github.com/pallets/click/issues/42",
            "https://github.com:80/pallets/click/issues/42",
            "https://github.com/pallets/click/pull/42",
            "https://github.com/pallets/click/issues/42/comments",
            "https://github.com/pallets/click/issues/42%20",
            "https://github.com/pallets/click/issues/４２",
            "https://github.com/pallets/click/issues/12345678901",
            ISSUE + "?" + "x" * 1000,
        ):
            with self.subTest(url=str(url)[:80]), self.assertRaises(ValueError):
                fetch_issue(url)
        self.connect.assert_not_called()

    def test_reference_filter_preserves_first_seen_order_and_limits_count(self):
        text = (
            "#3185 #3130 #3130 and https://github.com/other/project/issues/42 "
            "other/project#12 and https://github.com/Pallets/Click/issues/13#issuecomment-3 "
            "#14 #15 #16 #17"
        )
        refs = issue_references(text, "pallets/click", 3185)
        self.assertEqual([r["number"] for r in refs], [3130, 13, 14, 15])
        self.assertTrue(all(r["url"].startswith("https://github.com/pallets/click/") for r in refs))

    def test_a_trailing_slash_is_valid_for_same_repository_references(self):
        links = issue_references(
            "Related https://github.com/pallets/click/issues/3130/ and #3130",
            "pallets/click",
            3185,
        )
        self.assertEqual([link["number"] for link in links], [3130])
        only_url = issue_references(
            "See https://github.com/pallets/click/issues/3130/", "pallets/click", 3185
        )
        self.assertEqual(only_url, links)

    def test_invalid_import_fields_are_rejected_at_the_import_boundary(self):
        for changes in ({"title": []}, {"title": "x" * 513}, {"body": "a\0b"}, {"body": ["x"]}):
            self.respond(**changes)
            with self.subTest(field=list(changes)), self.assertRaises(ImportFailure):
                fetch_issue(ISSUE)
        self.respond(number=True)
        with self.assertRaises(ImportFailure):
            fetch_issue("https://github.com/pallets/click/issues/1")

    def test_rate_limits_redirects_and_missing_issues_have_no_follow_up(self):
        for code in (301, 302, 403, 404, 429, 500):
            with self.subTest(status=code):
                self.client.reset_mock()
                self.response.status = code
                with self.assertRaises(ImportFailure) as caught:
                    fetch_issue(ISSUE)
                self.assertIn("paste", str(caught.exception).lower())
                self.client.request.assert_called_once()
                self.response.read.assert_not_called()
                self.client.close.assert_called_once()

    def test_malformed_or_oversized_responses_and_pull_requests_are_not_reports(self):
        invalid = [
            b"",
            b"[]",
            b"{}",
            b"invalid JSON",
            b"x" * (MAX_ISSUE_BYTES + 1),
            b'{"number":3184,"title":"A different issue"}',
            b'{"number":3185,"title":"A PR","pull_request":{}}',
            json.dumps({"number": 3185, "title": "Large", "body": "z" * MAX_TEXT}).encode(),
        ]
        for raw in invalid:
            with self.subTest(size=len(raw), prefix=raw[:18]):
                self.client.reset_mock()
                self.response.read.return_value = raw
                with self.assertRaises(ImportFailure):
                    fetch_issue(ISSUE)
                self.client.close.assert_called_once()

    def test_connection_errors_are_redacted(self):
        for error in (TimeoutError("internal info"), http.client.HTTPException("internal info")):
            with self.subTest(error=type(error).__name__):
                self.client.reset_mock()
                self.client.getresponse.side_effect = error
                with self.assertRaises(ImportFailure) as caught:
                    fetch_issue(ISSUE)
                self.assertNotIn("internal info", str(caught.exception))
                self.client.close.assert_called_once()


class ReportContextTests(unittest.TestCase):
    def test_only_the_selected_text_enters_planner_context(self):
        report = {
            "title": "  Original title  ",
            "body": "  Description  ",
            "links": [{"url": "https://example.test/", "title": "Unselected"}],
            "linked": [{"url": ISSUE, "title": "Context", "body": "  Detail  ", "number": 12}],
            "extra": "not part of the report",
        }
        self.assertEqual(
            report_text(report), "Original title\n\nDescription\n\nLinked report #3185\nContext\n\nDetail"
        )

    def test_text_and_combined_limits(self):
        self.assertEqual(len(report_text({"body": "x" * MAX_TEXT})), MAX_TEXT)
        context = {"url": ISSUE, "title": "Linked context"}
        cases = [
            "report",
            None,
            {},
            {"body": " x "},
            {"title": ["invalid"]},
            {"title": "x" * 513},
            {"body": "bad\0text"},
            {"body": "bad\udc00text"},
            {"body": "a" * (MAX_TEXT + 1)},
            {"title": "four", "body": "y" * MAX_TEXT},
            {"body": "x" * MAX_TEXT, "linked": [context]},
            {"title": "Test", "linked": [context] * 3},
            {"title": "Test", "linked": "text"},
            {"title": "Test", "linked": [None]},
            {"title": "Test", "linked": [{"url": "bad"}]},
            {"title": "Test", "linked": [{**context, "body": 5}]},
        ]
        for i, report in enumerate(cases):
            with self.subTest(case=i), self.assertRaises(ValueError):
                report_text(report)


if __name__ == "__main__":
    unittest.main()
