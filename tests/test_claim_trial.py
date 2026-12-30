"""Exercise a miniature frozen trial using only temporary data and fake workers."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from benchmarks.grounding import (
    claim_trial as claims,
    measurement,
    next_trial,
    paired_trial,
    study,
    transfer_trial,
)
from tests import test_paired_trial as paired
from tests.test_semantic_trial import measured, votes
from workbench import observations


class ClaimsStudy(TestCase):
    setUp = paired.PairedTrial.setUp
    quota_sample = paired.PairedTrial.quota_sample
    prepare = paired.PairedTrial.prepare
    supplement = paired.PairedTrial.supplement
    plan_extra = paired.PairedTrial.plan_extra
    primary_review = paired.PairedTrial.primary_review

    def prep(self):
        # The mini sample has a generated commitment, with the same order constraints.
        self.enterContext(patch.dict(claims.FRESH))
        self.claim_lock = self.root / "claims.json"
        self.results = self.root / "claims"
        self.enterContext(patch.object(study, "now", return_value=study.now()))
        self.prepare("K")
        claims.FRESH["K"] = transfer_trial.PRECOMMIT
        claims.freeze(self.claim_lock, "K")
        self.v8, self.v8_packets = self.plan_extra()
        self.v9 = claims.Study("K", self.sample, self.results, self.claim_lock, self.extra, self.reference)

        def propose(snap, report, *, model):
            return dict(
                plan=self.plan if model else None,
                usage=dict(calls=int(model is not None), errors=0),
                reason=None,
            )

        with patch.object(claims.claim_planner, "investigate", side_effect=propose) as reader:
            self.v9.plan()
            self.v9.plan()
            self.assertEqual(reader.call_count, 4)
        self.v9_packets = self.v9.blind()
        self.primary_review()
        for n in (1, 2):
            study.write(self.extra / f"review-{n}.json", votes(self.v8_packets))
        self.v8.review()

    def test_sealed_votes_and_shared_measurements(self):
        self.prep()
        for n in (1, 2):
            study.write(self.results / f"review-{n}.json", votes(self.v9_packets))
        self.v9.review()
        study.write(self.reference / "target-index.json", self.targets)
        with patch.object(observations, "run", side_effect=measured):
            measurement.measure(self.primary, execute=True)
            transfer_trial.export(self.primary)
            self.v8.measure(execute=True)
            paired_trial.export(self.v8)
        before = paired.pins(self.extra)
        with patch.object(observations, "run", side_effect=AssertionError("Do not remeasure")):
            self.v9.measure(execute=True)
            self.v9.measure()
        self.assertEqual(before, paired.pins(self.extra))
        with patch.object(next_trial, "summary", claims.summary):
            next_trial.export(self.v9)
        with (
            patch.object(claims, "original", return_value=self.extra / "public"),
            patch.object(claims, "HERE", self.root),
            patch.object(claims, "check_order", wraps=claims.check_order),
        ):
            (self.root / "K").mkdir()
            for name in ("planner.json", "seals.json"):
                (self.root / "K" / name).write_bytes((self.reference / "public" / name).read_bytes())
            result = claims.audit(self.results / "public", "K")
        self.assertEqual(set(result["arms"]), set(claims.ARMS))
        self.assertEqual(result["arms"]["repo-v9"]["success"], 2)
        changed = deepcopy(study.load(self.results / "public/records.json"))
        changed[0]["ms"] += 1
        with self.assertRaises(ValueError):
            claims.compare(
                study.load(self.results / "public/cases.json"), changed, result, self.extra / "public"
            )

    def test_refuses_different_votes_or_early_execution(self):
        self.prep()
        for n in (1, 2):
            records = votes(self.v9_packets)
            records[0]["operation"] = "no"
            study.write(self.results / f"review-{n}.json", records)
        with self.assertRaises(ValueError):
            self.v9.review()
        with self.assertRaises((ValueError, FileNotFoundError)):
            self.v9.measure(execute=True)

    def test_policy_covers_all_new_reader_and_control_code(self):
        policy = claims.policy()
        self.assertEqual(policy["steps"], 4)
        self.assertEqual(policy["reuse"], "repo-v8")
        self.assertTrue(set(claims.SOURCES) <= policy["sources"].keys())
        with self.assertRaises(ValueError):
            claims.freeze(self.root / "no", "Z")
        with self.assertRaises(ValueError):
            claims.predict(claims.BASE, None, None, None)
