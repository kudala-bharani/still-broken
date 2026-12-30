"""The current editor is a separate secondary comparison on the same fresh issues."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from benchmarks.grounding import (
    app_trial as app,
    claim_trial as claims,
    measurement,
    next_trial,
    paired_trial,
    study,
    transfer_trial,
)
from tests import test_claim_trial as fixture, test_paired_trial as paired
from tests.test_semantic_trial import measured, votes
from workbench import editor, observations


class AppStudy(TestCase):
    setUp = fixture.ClaimsStudy.setUp
    quota_sample = fixture.ClaimsStudy.quota_sample
    prepare = fixture.ClaimsStudy.prepare
    supplement = fixture.ClaimsStudy.supplement
    plan_extra = fixture.ClaimsStudy.plan_extra
    primary_review = fixture.ClaimsStudy.primary_review
    prep = fixture.ClaimsStudy.prep

    def test_shipping_application_and_control_share_exact_historical_evidence(self):
        self.prep()
        path = self.root / "app"
        lock = self.root / "app.json"
        app.freeze(lock, "K")
        current = app.Study("K", self.sample, path, lock, self.results, self.reference)

        def propose(snap, report, *, model):
            return dict(
                plan=deepcopy(self.plan) if model else None,
                usage=dict(calls=int(model is not None), errors=0),
                reason=None,
                events=[],
                elapsed_ms=1,
            )

        with (
            patch.object(editor, "investigate", side_effect=propose) as read,
            patch.object(app.report_pointer, "attach") as check,
        ):
            current.plan()
            current.plan()
            self.assertEqual(read.call_count, 4)
            self.assertEqual(check.call_count, 4)
            self.assertTrue(all(call.kwargs["enabled"] is False for call in check.call_args_list))
        packets = current.blind()
        for n in (1, 2):
            study.write(self.results / f"review-{n}.json", votes(self.v9_packets))
            study.write(path / f"review-{n}.json", votes(packets))
        self.v9.review()
        current.review()
        study.write(self.reference / "target-index.json", self.targets)
        with patch.object(observations, "run", side_effect=measured):
            measurement.measure(self.primary, execute=True)
            transfer_trial.export(self.primary)
            self.v8.measure(execute=True)
            paired_trial.export(self.v8)
            self.v9.measure(execute=True)
        with patch.object(next_trial, "summary", claims.summary):
            next_trial.export(self.v9)
        prior = paired.pins(self.results)
        with patch.object(observations, "run", side_effect=AssertionError("Unexpected remeasurement")):
            current.measure(execute=True)
            current.measure()
        self.assertEqual(prior, paired.pins(self.results))
        with patch.object(next_trial, "summary", app.summary):
            next_trial.export(current)
        for name in ("planner.json", "seals.json"):
            for src, dest in ((self.reference, "K"), (self.extra, "paired/K")):
                folder = self.root / dest
                folder.mkdir(exist_ok=True, parents=True)
                (folder / name).write_bytes((src / "public" / name).read_bytes())
        with (
            patch.object(app, "original", return_value=self.results / "public"),
            patch.object(app, "HERE", self.root),
        ):
            outcome = app.audit(path / "public", "K")
        self.assertEqual(set(outcome["arms"]), set(app.ARMS))
        self.assertEqual(outcome["arms"][app.CURRENT]["success"], 2)
        self.assertEqual(outcome["arms"][app.OFF]["success"], 0)

    def test_freeze_and_reject_mutations(self):
        lock = self.root / "app-L.json"
        initial = app.freeze(lock, "L")
        self.assertEqual(initial["policy"]["arms"], list(app.ARMS))
        self.assertEqual(initial["policy"]["reuse"], claims.NEW)
        self.assertFalse(initial["policy"]["citations"])
        self.assertTrue(set(app.SOURCES) <= initial["policy"]["sources"].keys())
        with patch.object(app, "CURRENT", "changed"), self.assertRaises(ValueError):
            app.freeze(lock, "L")
        with self.assertRaises(ValueError):
            app.freeze(self.root / "dev", "H")
        with self.assertRaises(ValueError):
            app.predict(app.BASE, None, None, None)
