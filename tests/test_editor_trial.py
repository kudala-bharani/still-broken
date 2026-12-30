"""The published controls and editor diagnostic are reproducible, with all misses."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from benchmarks.grounding import (
    editor_trial as trial,
    claim_controls as claims,
    control_trial as original,
)
from benchmarks.grounding.study import digest, load

PINS = {
    "confirmation-model.json": "673c28fbb481397127f07c98eb47623801b6efece9a6b5449f38815a915547ce",
    "development-model.json": "824f8a126f09eed28bb575e566ddbe8c55d1077db1fa29b0acd8a3ca51a5f378",
    "replication-model.json": "91a07b37a028d81eee2095bef4b0259cc7cf2052f5dbecbbfa0c45139affa518",
    "unseen-model.json": "907b46cbb8d34c18dde36680ea71708748e9eeecfb241d13ce144baa0d755d07",
    "confirmation-literal.json": "f325c41cf13aa8572f3c22986a5b13f87a88eedcb426f6fa18aa1ce1b177a102",
    "development-literal.json": "c03c94a5fd8c8b0cad5ea772914298b1f50551422787412e27fb7a9211acd564",
    "replication-literal.json": "9096737eeef94b5fe859e7c51223b25fb9cd904598d15149034fcf4360a3bbb5",
    "unseen-literal.json": "076329a265ef76de303291a336781d39ff3a41de114f945996cf70da816fda3b",
    "lock.json": "69c9758e15ed2e424bbb2d8871f91936ea6b7d8d3d348e959ba07ef34a054411",
    "labels.json": "032c55ecf3010d1bf60e6303d78092a3bf94f38be3b807df42cdf635a92e526f",
}


class ControlTests(TestCase):
    def test_policy_and_diagnostic_records_are_pinned(self):
        for name, sha in PINS.items():
            self.assertEqual(digest(trial.HOME / name), sha, name)
        trial.bind_labels()
        self.assertTrue(set(trial.SOURCES) <= trial.locked()["policy"]["sources"].keys())
        with (
            patch.object(trial.answer_review, "PLANNER_VERSION", "modified"),
            self.assertRaises(ValueError),
        ):
            trial.locked()

    def test_reference_is_one_positive_and_one_negative_per_pair(self):
        refs, pairs = trial.reference("confirmation")
        self.assertEqual(len({r["id"] for r in refs}), 60)
        self.assertEqual(len({r["id"] for r in refs if r["positives"]}), 30)
        self.assertEqual(len({k for pair in pairs for k in pair.values()}), 60)
        self.assertEqual(sum(len(r["positives"]) for r in refs), 42)
        for ref in refs:
            for call, result in ref["positives"]:
                self.assertEqual(original.classify(ref["positives"], call, result), "correct")

    def test_claim_comparison_includes_unseen_errors(self):
        comparisons = [
            ("development", 29, 34, 0, 0),
            ("replication", 18, 26, 0, 0),
            ("unseen", 16, 22, 3, 5),
        ]
        for sample, base, correct, wrong, unsupported in comparisons:
            total = claims.evaluate(sample, "model")
            self.assertEqual(total["repo-v8"]["correct"], base)
            v9 = total["repo-v9"]
            self.assertEqual((v9["correct"], v9["wrong"], v9["unsupported"]), (correct, wrong, unsupported))
            self.assertEqual(sum(v9.values()), len(claims.inputs(sample)))

    def test_full_rerun_matches_all_six_earlier_first_attempts(self):
        for sample in claims.SAMPLES:
            for mode in original.MODES:
                score = trial.controls_run(sample, mode)
                self.assertEqual(score["before"], claims.evaluate(sample, mode)["repo-v9"])
                self.assertEqual(score["before"]["correct"], score["after"]["correct"])
                if sample == "unseen":
                    self.assertEqual((score["after"]["wrong"], score["after"]["unsupported"]), (0, 1))
                else:
                    self.assertEqual(score["before"], score["after"])

    def test_new_confirmation_controls_preserve_errors_and_abstentions(self):
        for mode, correct, both in (("literal", 14, 14), ("model", 21, 20)):
            result = trial.controls_run("confirmation", mode)
            self.assertEqual(result["before"], result["after"])
            self.assertEqual(
                result["after"],
                dict(correct=correct, missed=30 - correct, declined=29, unsupported=1, both=both),
            )

    def test_projection_can_only_remove_results(self):
        answer = {"call": "loom.convert(False)", "expected": "0"}
        empty = {"call": None, "expected": None}
        self.assertEqual(trial.check(answer, dict(answer, expected=None)), "blank")
        self.assertEqual(trial.check(answer, empty), "dropped")
        for before, after in (
            (empty, answer),
            (answer, dict(answer, expected="False")),
            (answer, dict(answer, call="loom.convert(0)")),
            (answer, dict(answer, call=None)),
        ):
            with self.assertRaises(ValueError):
                trial.check(before, after)

    def test_rejects_missing_and_edited_predictions(self):
        rows = load(trial.HOME / "confirmation-literal.json")
        for modified in (
            rows[:-1],
            rows[::-1],
            [dict(rows[0], calls=1), *rows[1:]],
            [dict(rows[0], errors=1), *rows[1:]],
        ):
            with self.assertRaises(ValueError):
                trial.scores(modified, "confirmation", "literal")
        source = load(claims.CONTROL / "unseen-model.json")
        for modified in (source[:-1], source[::-1], [dict(source[0], calls=5), *source[1:]]):
            with self.assertRaises(ValueError):
                claims.scores(modified, "unseen", "model")

    def test_real_proposals_bound_to_archived_decision_ids(self):
        for group, count in zip("GHIJ", [11, 12, 3, 5]):
            self.assertEqual(trial.audit(group)["repo-v9"]["retained"], count)
        decisions = load(trial.HOME / "G.json")["rows"]
        raw = load(trial.HERE / "claims/G/records.json")
        for key, wrong in (
            ("decision", "0" * 64),
            ("case", "M01"),
            ("call", False),
            ("change", "created"),
        ):
            edited = deepcopy(decisions)
            edited[0][key] = wrong
            with self.assertRaises(ValueError):
                trial.retained(edited, raw)
        edited = deepcopy(decisions)
        edited[0]["change"] = "blank"
        total = trial.retained(edited, raw)["repo-v9"]
        self.assertEqual((total["retained"], total["original"]), (10, 11))
