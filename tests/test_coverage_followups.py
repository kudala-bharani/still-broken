"""Check coverage integrity, sampling flags, agreement and inclusive deployment gates."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from benchmarks import coverage_consumers as recent, coverage_routing as routing
from benchmarks import coverage_mdhistory as history, coverage_more as followups
from benchmarks import coverage_search as audit, coverage_relevance as model
from benchmarks.coverage_labels import release_labels
from benchmarks.evidence_data import load


class StudyIntegrity(unittest.TestCase):
    def test_original_collection_gaps_are_preserved(self):
        data = load(recent.RESULTS)
        self.assertEqual(sum(map(len, data["groups"].values())), 24)
        self.assertEqual(data["groups"]["jsonpath-ng"], [])
        with release_labels():
            self.assertEqual(recent.verify_report(data), (8, 3))
            changed = deepcopy(data)
            changed["groups"]["click"].reverse()
            with self.assertRaises(ValueError):
                recent.verify_report(changed)
            changed = deepcopy(data)
            bad = next(r for group in changed["groups"].values() for r in group if r["skip"])
            bad["skip"] = False
            with self.assertRaises(ValueError):
                recent.verify_report(changed)

    def test_search_grades_and_first_results_are_sealed(self):
        study = load(audit.RESULTS)
        self.assertEqual(audit.check(study)["summary"]["keyword"]["total"], 188)
        self.assertEqual(sum(map(len, study["votes"].values())), 836)
        wrong = deepcopy(study)
        grades = wrong["votes"]["1a"]
        grades.pop(next(iter(grades)))
        with self.assertRaisesRegex(ValueError, "review"):
            audit.check(wrong)
        study["forecast"]["rows"][0]["first"]["keyword"] = 999
        with self.assertRaisesRegex(ValueError, "predictions"):
            audit.check(study)

    def test_inclusive_gates_and_undefined_precision(self):
        def case(useful, offered):
            return dict(useful=useful, offered=offered)

        self.assertTrue(all(routing.gate(case(10, 20), case(20, 50)).values()))
        self.assertFalse(routing.gate(case(9, 18), case(20, 50))["half_retained"])
        self.assertFalse(routing.gate(case(10, 20), case(21, 50))["ten_points"])
        self.assertFalse(routing.gate(case(10, 21), case(20, 50))["half_useful"])
        self.assertFalse(any(routing.gate(case(0, 0), case(0, 0)).values()))

    def test_both_archive_comparisons_share_their_judgments(self):
        card = followups.build()
        self.assertEqual(card, load(followups.CARD))
        self.assertEqual(len(card["click"]["leads"]), 76)
        old, new = card["markdown"]["revisited"], card["markdown"]["mdhistory"]
        for group, n, matched, small, large in ((old, 17, 17, 7, 13), (new, 120, 21, 10, 17)):
            for key, seen in (("standard", small), ("extended", large)):
                self.assertEqual(group[key]["total"], n)
                self.assertEqual(group[key]["combined"], matched)
                self.assertEqual(group[key]["symptom_observed"], seen)
                self.assertEqual(group[key]["upgrade_actions"], 0)
            self.assertEqual(len(group["examples"]), large - small)
            self.assertEqual(group["common_readout_changed"], [])
            self.assertTrue(all(set(r["observed"]) <= set(history.ARCHIVE) for r in group["examples"]))
        self.assertTrue(all(r["observed"] == ["3.2.2"] for r in new["examples"]))

    def test_first_appearance_counts_each_identity_and_digest_once(self):
        year = followups.year_view()
        self.assertEqual(year, load(followups.YEAR))
        self.assertEqual((year["unique"], year["unseen"], year["unseen_in_year"]), (2034, 1794, 112))
        self.assertEqual(year["development_in_year"], 123)
        self.assertEqual(set(k for k in year["samples"] if "/" not in k), {"markdown", "reserve", "dates"})
        for key in ["number", "sha256"]:
            old = load(followups.run.result_path("holdout"))
            a, b = old["groups"]["development"][:2]
            b["repo"] = a["repo"]
            b[key] = a[key]
            with (
                self.subTest(key=key),
                patch.object(followups, "load", return_value=old),
                self.assertRaises(ValueError),
            ):
                followups.year_view()

    def test_archive_refuses_input_observation_and_review_drift(self):
        study = load(history.RESULTS)
        with release_labels():
            history.verify_results(study)
            changed = deepcopy(study)
            changed["standard"]["979"]["input_sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "Selection drift"):
                history.verify_results(changed)
            changed = deepcopy(study)
            changed["standard"]["979"]["observed"].reverse()
            with self.assertRaisesRegex(ValueError, "Common releases"):
                history.verify_results(changed)
            changed = deepcopy(study)
            changed["groups"][history.OLD][0]["example"]["reviews"][0]["version"] = "0.1"
            with self.assertRaises(ValueError):
                history.verify_results(changed)
            changed = deepcopy(study)
            changed["scores"][history.STAGE]["added_symptoms"] = []
            with self.assertRaisesRegex(ValueError, "Paired results"):
                history.verify_results(changed)

    def test_follow_up_replay_rejects_unregistered_or_withheld_inputs_before_fetch(self):
        skipped = next(
            row["number"] for row in load(routing.RESULTS)["groups"][routing.STAGE] if row["skip"]
        )
        with patch.object(followups.public_sources, "fetch") as read:
            for issue in (
                "pallets/click#1.0",
                f"pallets/click#{skipped}",
                "Python-Markdown/markdown#1",
                "example/unknown#999",
            ):
                with self.subTest(issue=issue), self.assertRaises(ValueError):
                    followups.replay(issue)
            with self.assertRaisesRegex(ValueError, "Only a measured Markdown"):
                followups.replay("pallets/click#1064", object())
            read.assert_not_called()

    def test_candidate_order_and_threshold(self):
        controls = {"bias": 0, "weights": [1.0], "threshold": 0.5}
        self.assertEqual(model.choose({"17": [0.0], "1": [0.0]}, controls), 17)
        self.assertEqual(model.choose({"17": [0.0], "1": [0.3]}, controls), 1)
        self.assertIsNone(model.choose({"1": [-0.1]}, controls))
        self.assertIsNone(model.choose({}, controls))

    def test_numeric_model_preserves_grouping_and_heldout_decisions(self):
        data = load(model.TRAIN)
        self.assertNotIn("title", data)
        rows = model.examples(data)
        self.assertEqual(len(rows), 188)
        self.assertEqual(sum(len(r["candidates"]) for r in rows), 418)
        self.assertEqual(set(r["fold"] for r in rows), set(range(model.FOLDS)))
        trained = model.verify()
        report = load(routing.RESULTS)
        leads = report["leads"]
        ids = {row["number"] for row in audit.selected()}
        self.assertFalse(ids.intersection(r["number"] for r in report["groups"][routing.STAGE]))
        self.assertTrue(report["search"]["passed"])
        self.assertEqual(len(leads), 168)
        self.assertEqual(
            [r["highlight"] for r in leads], [model.choose(r["values"], trained) for r in leads]
        )
        leads[0]["highlight"] = 999
        with self.assertRaisesRegex(ValueError, "leads"):
            routing.validate_search(report, routing.eligible(report["groups"][routing.STAGE]), trained)
