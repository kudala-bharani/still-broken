"""Regression checks for measured fixes, study isolation and public replays."""

import contextlib
from copy import deepcopy
import io
from unittest import TestCase
from unittest.mock import patch

from benchmarks import editor_update, field, public_sources, recheck
from stillbroken import report_fit
from stillbroken.releases import attribute


class DecisionEvidence(TestCase):
    def test_output_projection_matches_the_question(self):
        # A stack trace containing an escaped line ending is weak evidence.
        # Prefer the actual assertion about the application's output.
        for description in (
            r"assert res.output.count('row') == 12. The command exited with 'Failed\n'.",
            "Wrong number of records. Our command prints 0 rows.",
        ):
            gap = report_fit.review_gap(description, "click-exit-stderr")
            self.assertEqual(gap.finding, "Output contents")
            self.assertIn(gap.excerpt, description)
        for description in (
            "I trimmed my failing test to a single command. Result.output is empty.",
            "Expected 'test' after trimming whitespace, got ''.",
        ):
            self.assertIsNone(report_fit.review_gap(description, "click-exit-stderr"))
        text = "Last green build used Click 8.1.8. The red build runs Click 8.2.0."
        self.assertEqual(attribute(text, "click", None).version, "8.2.0")

    def test_all_original_disagreements_have_a_recorded_disposition(self):
        with contextlib.redirect_stdout(io.StringIO()):
            data = recheck.check()
        group = data["groups"]["pairs"]
        questions = {
            r["id"]: r["after"]["finding"]
            for r in group
            if r["before"].get("candidate") and r["after"]["status"] == "clarify"
        }
        self.assertEqual(
            questions,
            {
                "p01-ambiguous": "Unattributed release",
                "p16-ambiguous": "Unattributed release",
                "p18-ambiguous": "Output formatting",
                "p21-ambiguous": "Conversion count",
                "p25-ambiguous": "Unattributed release",
            },
        )
        row = next(r for r in group if r["id"] == "p16-clear")
        self.assertIsNone(row["before"]["run"]["reported"])
        self.assertEqual(row["after"]["run"]["reported"], "8.2.0")
        self.assertEqual(row["after"]["run"]["params"], {"exit_code": 4})
        self.assertEqual(row["after"]["candidate"], "8.2.1")
        self.assertEqual(data["summary"]["pairs"]["paired"]["correct_kept"], 8)

    def test_printable_report_keeps_the_zero_denominator_explicit(self):
        buf = io.StringIO()
        with patch.object(public_sources, "fetch") as fetch, contextlib.redirect_stdout(buf):
            recheck.main(["--report"])
        fetch.assert_not_called()
        for phrase in (
            "6/14",
            "0/9",
            "19/30",
            "0 lost",
            "p16-clear",
            "240 issues",
            "precision is undefined",
            "different revisions",
        ):
            self.assertIn(phrase, buf.getvalue())

    def test_blocking_everything_fails_the_coverage_test(self):
        groups = editor_update.current()["groups"]
        for row in groups["pairs"]:
            row["after"] = {"status": "clarify"}
        with self.assertRaisesRegex(ValueError, "Lost an upgrade|not recovered"):
            recheck._regressions(groups)

    def test_public_grouping_and_a_post_replay_question_change(self):
        snap = editor_update.current()
        self.assertEqual(snap["summary"]["all_editor"]["n"], 240)
        self.assertEqual(snap["summary"]["all_editor"]["ready_by_judge"], [0, 0])
        self.assertEqual(snap["summary"]["fresh"]["after"]["all_upgrades"], 0)
        example = next(
            r
            for r in snap["groups"]["downstream"]
            if public_sources.identity(r) == ("toblerity/fiona", 414)
        )
        self.assertEqual(example["before"]["candidate"], "8.2.1")
        self.assertEqual(example["after"], {"status": "clarify", "finding": "Output contents"})
        self.assertNotIn("body", example)
        with patch.object(
            public_sources,
            "fetch",
            return_value={
                public_sources.identity(r): dict(title="Private test", body="", repo=r["repo"])
                for r in snap["groups"]["fieldtest"]
            },
        ) as fetch:
            rows = list(recheck._reports(snap["groups"], ["fieldtest", "fieldtest"]))
            self.assertEqual(len(fetch.call_args.args[0]), 50)
            self.assertEqual(len(rows), 100)
            self.assertEqual(sum(row["component"] for _, _, row in rows), 50)
            self.assertTrue(all(set(row) == {"title", "body", "repo", "component"} for _, _, row in rows))


class PublicRefresh(TestCase):
    def setUp(self):
        self.items = []
        self.rows = []
        for i in range(1, 4):
            item = dict(
                html_url=f"https://github.com/Pallets/Click/issues/{i}",
                number=i,
                created_at=f"2025-04-0{i}T11:30:00Z",
                title=f"Example {i}",
                body="A report",
            )
            self.items.append(item)
            self.rows.append(
                dict(
                    repo="pallets/click",
                    number=i,
                    created_at=item["created_at"],
                    sha256=field.sha(field._normalized(item)),
                )
            )

    def test_batch_then_fallback_read_exact_id(self):
        with (
            patch.object(public_sources, "_page", return_value=self.items[:2]) as page,
            patch.object(public_sources, "_read", return_value=self.items[2]) as read,
        ):
            reports = public_sources.fetch(self.rows)
        page.assert_called_once_with("pallets/click", self.rows[2]["created_at"])
        read.assert_called_once_with("/repos/pallets/click/issues/3")
        self.assertEqual(list(reports), [("pallets/click", i) for i in (1, 2, 3)])
        self.assertTrue(all(set(report) == {"title", "body", "repo"} for report in reports.values()))

    def test_reject_changed_or_replaced_issue(self):
        for update in (
            {"body": "A new report"},
            {"title": "Edited"},
            {"pull_request": {}},
            {"created_at": "2025-04-30T11:30:00Z"},
            {"number": 2},
            {"html_url": "https://github.com/other/repo/issues/1"},
        ):
            with (
                self.subTest(update=update),
                patch.object(public_sources, "_read", return_value={**self.items[0], **update}),
                self.assertRaisesRegex(ValueError, "changed"),
            ):
                public_sources.fetch(self.rows[:1])

    def test_bad_or_duplicated_id_short_circuits_network(self):
        records = deepcopy(self.rows[:1])
        with patch.object(public_sources, "_read") as read, patch.object(public_sources, "_page") as page:
            for override in (
                {"number": 0},
                {"number": True},
                {"number": "3"},
                {"repo": "a/b?c"},
                {"repo": "ok/../../etc"},
                {"repo": "a/b/c"},
            ):
                with self.subTest(override=override), self.assertRaisesRegex(ValueError, "identity"):
                    public_sources.fetch([{**records[0], **override}])
            with self.assertRaisesRegex(ValueError, "Repeated"):
                public_sources.fetch(records + records)
            read.assert_not_called()
            page.assert_not_called()
