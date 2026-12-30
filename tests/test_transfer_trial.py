"""Verify the issue-first protocol on invented reports and isolated worker replies."""

from collections import Counter
import json
import shutil
import unittest
from unittest.mock import Mock, patch

from benchmarks.grounding import measurement, next_trial, semantic_trial, study, transfer_trial as trial
from tests import test_evidence_trial as first
from tests.test_semantic_trial import measured, votes
from workbench import contract, evidence_planner, observations, semantic_planner


class TransferTest(unittest.TestCase):
    def setUp(self):
        first.TrialStages.setUp(self)

    def test_quota_and_commitment(self):
        with self.assertRaises(ValueError):
            trial.quota([dict(repo="org/p")] * 3)
        with self.assertRaises(ValueError):
            trial.quota([dict(repo=f"org/p{i}") for i in range(33)])
        self.assertEqual(len(trial.quota([dict(repo="org/p")] * 2)), 2)
        study.write(self.sample / "precommit.json", {})
        with self.assertRaisesRegex(ValueError, "Unexpected sampling commitment"):
            trial.Transfer(self.sample, self.out, self.lock)

    def test_order_model_assignment_blind_seals_and_audit(self):
        original = first.TrialStages.trial(self)
        pre = self.sample / "precommit.json"
        study.write(pre, {"synthetic": True})
        self.enterContext(patch.object(trial, "PRECOMMIT", study.digest(pre)))
        path = self.sample / "freeze.json"
        pins = study.load(path)
        pins["sha256"]["precommit.json"] = study.digest(pre)
        for name in ("manifest.json", "bases.json", "private/runtime.json", "private/labels.json"):
            data = study.load(self.sample / name)
            del (data["rows"] if name == "manifest.json" else data)[2:]
            (self.sample / name).write_text(json.dumps(data))
            pins["sha256"][name] = study.digest(self.sample / name)
        path.write_text(json.dumps(pins))
        new = self.root / "transfer"
        lock = self.root / "transfer.json"
        trial.freeze(lock)
        checked = trial.Transfer(self.sample, new, lock)
        for side in ("base", "target"):
            old = study.load(self.out / f"{side}-index.json")
            study.write(new / f"{side}-index.json", {r["case"]: old["X01"] for r in checked.rows})
        shutil.copytree(self.out / "trees", new / "trees")
        catalog = contract.Catalog(original.snapshot(original.rows[0]))
        spec = observations.parse_call("api.fix(1)", catalog)
        wanted = dict(status="ok", value=2)
        engine, order = Mock(), []

        def stub(version):
            def draft(snapshot, report, *, model):
                variant = version if model is engine else "without-model"
                if model is not engine:
                    self.assertEqual(version, "repo-v7")
                    self.assertIsNone(model)
                order.append(variant)
                result = dict(
                    call=contract.call_text(spec),
                    spec=spec,
                    expected=wanted if variant == "repo-v7" else None,
                )
                return dict(plan=result, reason="done", usage=dict(calls=int(model is engine), errors=0))

            return draft

        with (
            patch.object(study.model, "installed", return_value=True),
            patch.object(study.model, "LocalModel", return_value=engine),
            patch.object(study.guided, "investigate", stub("repo-v4")),
            patch.object(evidence_planner, "investigate", stub("repo-v6")),
            patch.object(semantic_planner, "investigate", stub("repo-v7")),
        ):
            checked.plan()
        self.assertEqual(order, list(trial.ARMS + trial.ARMS[1:] + trial.ARMS[:1]))
        self.assertEqual(Counter(order), dict.fromkeys(trial.ARMS, 2))
        self.assertEqual(semantic_trial.ARMS, ("repo-v6", "repo-v7", "without-model"))
        self.assertEqual(next_trial.ARMS, ("repo-v4", "repo-v5", "repo-v6", "without-model"))
        packet = checked.blind()
        self.assertEqual(len(packet), 4)
        study.write(new / "review-1.json", votes(packet))
        with self.assertRaises(FileNotFoundError):
            measurement.references(checked)
        study.write(new / "review-2.json", votes(packet))
        with patch.object(observations, "run", side_effect=measured):
            measurement.measure(checked, execute=True)
        result = trial.export(checked)
        self.assertEqual(result["arms"]["repo-v7"]["success"], 2)
        self.assertTrue(all(pair["wins"] == 2 for pair in result["paired"].values()))
        self.assertEqual(set(result["paired"]), {"repo-v4", "repo-v6", "without-model"})
        self.assertEqual(result, trial.audit(new / "public"))
        (new / "public" / "summary.json").write_text("{}")
        with self.assertRaises(ValueError):
            trial.audit(new / "public")
