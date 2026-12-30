"""Exercise the broader three-arm study with one invented issue, no external calls."""

import json
import shutil
from unittest import TestCase
from unittest.mock import Mock, patch

from benchmarks.grounding import general_trial as trial, measurement, study
from tests.test_semantic_trial import measured, votes
from tests import test_evidence_trial as fixture
from workbench import contract, editor, observations


class BroaderStudy(TestCase):
    setUp = fixture.TrialStages.setUp

    def test_no_repeat_project_or_uncommitted_sample(self):
        with self.assertRaises(ValueError):
            trial.quota([dict(repo="owner/p"), dict(repo="Owner/P")])
        with self.assertRaises(ValueError):
            trial.quota([dict(repo=f"org/p{i}") for i in range(33)])
        study.write(self.sample / "precommit.json", {})
        with self.assertRaisesRegex(ValueError, "Unexpected sampling commitment"):
            trial.Trial(self.sample, self.out, self.lock)

    def test_three_blinded_first_attempts_and_offline_audit(self):
        sample = fixture.TrialStages.trial(self)
        pre = self.sample / "precommit.json"
        study.write(pre, {"test": True})
        self.enterContext(patch.object(trial, "PRECOMMIT", study.digest(pre)))
        path = self.sample / "freeze.json"
        pins = study.load(path)
        pins["sha256"]["precommit.json"] = study.digest(pre)
        for name in ("manifest.json", "bases.json", "private/runtime.json", "private/labels.json"):
            data = study.load(self.sample / name)
            del (data["rows"] if name == "manifest.json" else data)[1:]
            (self.sample / name).write_text(json.dumps(data))
            pins["sha256"][name] = study.digest(self.sample / name)
        path.write_text(json.dumps(pins))
        new = self.root / "general"
        lock = self.root / "general.json"
        trial.freeze(lock)
        checked = trial.Trial(self.sample, new, lock)
        for side in ("base", "target"):
            old = study.load(self.out / f"{side}-index.json")
            study.write(new / f"{side}-index.json", {"M01": old["X01"]})
        shutil.copytree(self.out / "trees", new / "trees")
        catalog = contract.Catalog(sample.snapshot(sample.rows[0]))
        spec = observations.parse_call("api.fix(1)", catalog)
        engine, order = Mock(), []

        def fake(arm):
            def draft(snapshot, report, *, model):
                name = arm if model is engine else "without-model"
                order.append(name)
                plan = dict(
                    spec=spec,
                    call=contract.call_text(spec),
                    expected=dict(status="ok", value=2) if name == trial.CURRENT else None,
                )
                return dict(plan=plan, reason=None, usage={"calls": int(model is engine), "errors": 0})

            return draft

        with (
            patch.object(study.model, "installed", return_value=True),
            patch.object(study.model, "LocalModel", return_value=engine),
            patch.object(study.guided, "investigate", fake(trial.BASE)),
            patch.object(editor, "investigate", fake(trial.CURRENT)),
            patch.object(trial.app_trial.report_pointer, "attach") as check,
        ):
            checked.plan()
            checked.plan()
            self.assertEqual(order, list(trial.ARMS))
            self.assertEqual(check.call_count, 2)
        packets = checked.blind()
        self.assertEqual(len(packets), 2)
        study.write(new / "review-1.json", votes(packets))
        with self.assertRaises(FileNotFoundError):
            measurement.references(checked)
        study.write(new / "review-2.json", votes(packets))
        with patch.object(observations, "run", side_effect=measured):
            measurement.measure(checked, execute=True)
        summary = trial.export(checked)
        self.assertEqual(summary["arms"][trial.CURRENT]["success"], 1)
        self.assertEqual(set(summary["paired"]), {"repo-v4", "without-model"})
        self.assertEqual(trial.audit(new / "public"), summary)
        (new / "public/records.json").write_text("[]")
        with self.assertRaises(ValueError):
            trial.audit(new / "public")
