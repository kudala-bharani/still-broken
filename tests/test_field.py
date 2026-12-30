"""The field audit has an offline default. Online behavior uses synthetic responses here."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from benchmarks import field


def page(numbers):
    return {
        "incomplete_results": False,
        "items": [
            {
                "number": i,
                "title": " Synthetic report ",
                "body": " a test\nline ",
                "user": {"login": "not-retained"},
                "labels": ["not-retained"],
            }
            for i in numbers
        ],
    }


class FieldAuditTests(unittest.TestCase):
    def test_check_does_not_fetch_or_infer(self):
        with (
            patch("http.client.HTTPSConnection", side_effect=AssertionError),
            patch.object(field, "predict", side_effect=AssertionError),
        ):
            for argv in ([], ["--check"]):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(field.main(argv), 0)
                self.assertIn("50 issues", out.getvalue())
        snapshot = field.check()
        self.assertEqual(len(set(field.ISSUES)), 50)
        self.assertEqual(snapshot["request"]["unavailable"], [])
        self.assertEqual(snapshot["request"]["fallback"], [])
        self.assertEqual(snapshot["summary"]["all"]["scope"], {"ready": 8, "unsupported": 40, "clarify": 2})
        self.assertEqual(snapshot["summary"]["prior_issue_ids"]["reports"], 21)
        self.assertEqual(snapshot["summary"]["other_issue_ids"]["scope"]["ready"], 1)

    def test_no_raw_fields_in_decision_rows(self):
        snapshot = field.check()
        for label in snapshot["labels"]:
            self.assertEqual(set(label), {"number", "text_sha256", "status", "probe_id", "reason"})
            self.assertRegex(label["text_sha256"], r"^[0-9a-f]{64}$")
            self.assertLessEqual(len(label["reason"]), 160)
            self.assertNotRegex(label["reason"], r"@|https?://|[\n\r`]")
            decisions = snapshot["predictions"][str(label["number"])]
            self.assertEqual(set(decisions), set(field.MODES))
            self.assertTrue(all(isinstance(v, str) for v in decisions.values()))

    def test_detect_edits_to_labels_predictions_metadata_and_totals(self):
        snapshot = field.check()
        for field_name in ("labels", "predictions", "request", "summary", "sources_sha256"):
            with self.subTest(field_name=field_name):
                modified = deepcopy(snapshot)
                if field_name == "labels":
                    modified["labels"][0]["reason"] = "Edited."
                elif field_name == "predictions":
                    modified[field_name][str(field.ISSUES[0])]["rules"] = "clarify"
                elif field_name == "request":
                    modified[field_name]["path"] = "/unrelated"
                elif field_name == "summary":
                    modified[field_name]["all"]["routes"]["guard"]["matched"] += 1
                else:
                    modified[field_name]["guard"] = "new"
                with self.assertRaises(ValueError):
                    field.check(modified)

    def test_wrong_check_and_outside_proposal_are_distinct(self):
        labels = [
            {"number": 1, "status": "ready", "probe_id": "click-float-clamp"},
            {"number": 2, "status": "ready", "probe_id": "click-typed-flag"},
            {"number": 3, "status": "unsupported", "probe_id": None},
            {"number": 4, "status": "clarify", "probe_id": None},
        ]
        preds = {
            str(i): dict.fromkeys(field.MODES, "click-float-clamp" if i < 4 else "clarify")
            for i in range(1, 5)
        }
        row = field.summarize(labels, preds)["routes"]["guard"]
        self.assertEqual((row["matched"], row["wrong_check"], row["false_positive"]), (1, 1, 1))
        self.assertEqual((row["proposed"], row["abstained"], row["decision_matches"]), (3, 1, 2))
        self.assertEqual((row["coverage"], row["precision"], row["eligible_recall"]), (0.25, 0.3333, 0.5))
        self.assertIsNone(field.summarize([], {})["routes"]["guard"]["precision"])

    def test_exactly_one_anonymous_search_for_complete_page(self):
        with patch("http.client.HTTPSConnection") as connection:
            client = connection.return_value
            response = client.getresponse.return_value
            response.status = 200
            response.getheader.return_value = "1"
            response.read.return_value = json.dumps(page(reversed(field.ISSUES))).encode()
            reports, metadata = field.collect()
        connection.assert_called_once_with("api.github.com", timeout=15)
        client.request.assert_called_once()
        args = client.request.call_args
        self.assertEqual(args.args, ("GET", field.SEARCH))
        self.assertEqual(set(args.kwargs["headers"]), {"Accept", "User-Agent"})
        self.assertEqual(tuple(reports), field.ISSUES)
        self.assertEqual(reports[field.ISSUES[0]], "Synthetic report\n\na test\nline")
        self.assertNotIn("not-retained", json.dumps((reports, metadata)))
        self.assertEqual(metadata["fallback"], [])

    def test_absent_ids_use_fixed_paths_and_stop_on_rate_limit(self):
        with patch.object(
            field,
            "_get",
            side_effect=[
                (page(field.ISSUES[3:]), {"status": 200, "remaining": "3"}),
                (page(field.ISSUES[:1])["items"][0], {"status": 200, "remaining": "1"}),
                ({}, {"status": 429, "remaining": "0"}),
            ],
        ) as get:
            reports, metadata = field.collect()
        self.assertEqual(
            [c.args[0] for c in get.call_args_list],
            [field.SEARCH, "/repos/pallets/click/issues/3547", "/repos/pallets/click/issues/3458"],
        )
        self.assertEqual(metadata["unavailable"], list(field.ISSUES[1:3]))
        self.assertEqual(len(reports), 48)
        with patch.object(field, "_get", return_value=({}, {"status": 403})) as get:
            reports, metadata = field.collect()
        get.assert_called_once_with(field.SEARCH)
        self.assertEqual(reports, {})
        self.assertEqual(metadata["unavailable"], list(field.ISSUES))

    def test_refresh_compares_matching_reports_only_and_preserves_archive(self):
        original = field.SNAPSHOT.read_bytes()
        snap = field.check()
        number = field.ISSUES[0]
        snap["labels"][0]["text_sha256"] = field.sha("unchanged")
        fake = ({number: "unchanged", field.ISSUES[1]: "edited"}, {"search": {"status": 200}})
        different = dict.fromkeys(field.MODES, "clarify")
        with (
            patch.object(field, "collect", return_value=fake),
            patch.object(field, "predict", return_value={str(number): different}) as predict,
        ):
            comparison = field.refresh(snap)
        predict.assert_called_once_with({number: "unchanged"})
        self.assertEqual(comparison["comparable"], 1)
        self.assertEqual(comparison["changed_text"], [field.ISSUES[1]])
        self.assertEqual(set(comparison["changed_routes"][str(number)]), set(field.MODES))
        self.assertEqual(field.SNAPSHOT.read_bytes(), original)

    def test_fallbacks_capped_and_invalid_fields_excluded(self):
        with patch.object(field, "_get", return_value=({}, {"status": 200, "remaining": "7"})) as get:
            reports, metadata = field.collect()
        self.assertEqual(get.call_count, 1 + field.MAX_FALLBACKS)
        self.assertEqual(metadata["unavailable"], list(field.ISSUES))
        self.assertEqual(reports, {})
        for item in [
            {"title": " "},
            {"title": "Issue", "body": False},
            {"title": "Issue", "body": "x" * field.MAX_TEXT},
            {"title": "Issue", "pull_request": {}},
        ]:
            self.assertIsNone(field._normalized(item))
        self.assertEqual(field._normalized({"title": "Issue", "body": None}), "Issue")

    def test_refresh_exit_codes_without_network(self):
        with (
            patch("http.client.HTTPSConnection", side_effect=AssertionError),
            patch.object(field, "refresh") as compare,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            compare.return_value = {"comparable": 50, "changed_routes": {}}
            self.assertEqual(field.main(["--refresh"]), 0)
            compare.return_value = {"comparable": 49, "changed_routes": {}}
            self.assertEqual(field.main(["--refresh"]), 1)
            compare.return_value = {"comparable": 50, "changed_routes": {"1": ["local"]}}
            self.assertEqual(field.main(["--refresh"]), 1)
            compare.side_effect = OSError()
            self.assertEqual(field.main(["--refresh"]), 2)

    def test_each_route_receives_package_and_discards_private_fields(self):
        def fake(text, probes, *, package, mode="guard"):
            self.assertEqual(package, "click")
            return {
                "status": "ready",
                "probe_id": "click-exit-stderr",
                "mode": mode,
                "params": {"name": text},
                "evidence": [text],
            }

        with (
            patch("stillbroken.guard.assess_plan", side_effect=fake),
            patch("stillbroken.planner.plan", side_effect=fake),
        ):
            actual = field.predict({42: "temporary input only"})
        self.assertEqual(actual, {"42": dict.fromkeys(field.MODES, "click-exit-stderr")})


if __name__ == "__main__":
    unittest.main()
