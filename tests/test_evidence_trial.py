"""Four-arm evaluation on invented inputs, with no downloads, model or package execution."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from benchmarks.grounding import measurement, next_trial, outcomes, study
from benchmarks.grounding.next_outcomes import ARMS, summary
from benchmarks.repository.sampling import screen
from tests.test_grounding_study import record
from workbench import contract, evidence_planner, index, isolate, observations


class FourArmScores(unittest.TestCase):
    def test_all_three_paired_comparisons_and_unchanged_legacy_totals(self):
        cases, rows = [], []
        for i in range(1, 9):
            key = f"X{i:02}"
            cases.append(dict(case=key, repo=f"someone/repo{i % 2}"))
            for arm, ok in zip(ARMS, (i == 1, i <= 5, i <= 7, i > 1), strict=True):
                rows.append(dict(record(arm, ok), case=key, proposal=f"{i:016x}" if ok else None))
        result = summary(cases, rows)
        old = outcomes.summary(cases, [r for r in rows if r["arm"] != "repo-v6"])
        for arm, metrics in old["arms"].items():
            self.assertEqual(result["arms"][arm], metrics)
        self.assertEqual(result["unique_proposals"], 8)
        self.assertEqual(result["arms"]["repo-v6"]["successful_projects"], 2)
        pairs = result["paired"]
        self.assertEqual(list(pairs), ["repo-v4", "repo-v5", "without-model"])
        self.assertEqual(pairs["repo-v4"]["sign_p"], 0.03125)
        self.assertEqual(pairs["repo-v4"]["delta_points"], 75)
        self.assertEqual(pairs["repo-v5"]["gained"], ["X06", "X07"])
        self.assertEqual(pairs["without-model"]["lost"], ["X08"])
        self.assertEqual(pairs["without-model"]["ties"], 6)

    def test_strict_failure_accounting_and_ledger_integrity(self):
        cases = [dict(case="X01", repo="someone/repo")]
        rows = [record(arm, arm == "repo-v6") for arm in ARMS]

        def score(**changes):
            return summary(cases, [*rows[:2], dict(rows[2], **changes), rows[3]])["arms"]["repo-v6"]

        for status in ("late", "model_error", "error", "step_limit", "invalid", "source_error"):
            self.assertEqual(score(status=status)["success"], 0)
        for scope in ("property", "non-null", "display"):
            self.assertEqual(score(scope=scope)["direct_or_exception"], 0)
            self.assertEqual(score(scope=scope)["success_by_scope"], {scope: 1})
        self.assertEqual(score(votes=[["yes", "yes"], ["yes", "unclear"]])["success"], 0)
        incomplete = score(replay=["inconclusive", "pass"], verified=False, verdict="inconclusive")
        self.assertEqual(incomplete["success"], 0)
        for changes in (
            dict(ms=90001),
            dict(turns=5),
            dict(turns=1, input_tokens=12289),
            dict(turns=1, output_tokens=385),
            dict(receipt=None),
            dict(artifact=None),
            dict(verified=False),
            dict(stable=[False, True]),
            dict(matches=["no", True]),
            dict(matches=[False]),
            dict(replay=["pass", "pass"]),
            dict(verified=False, replay=["pass", "inconclusive"], verdict="inconclusive"),
            dict(verdict="matched"),
            dict(body="private"),
            dict(arm="repo-v5"),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                score(**changes)
        duplicate = deepcopy(rows)
        duplicate[0] = dict(rows[2], arm="repo-v4", votes=[["no", "yes"], ["yes", "yes"]])
        for invalid in (duplicate, rows[:-1], rows + [rows[0]], [*rows[:3], dict(rows[3], turns=1)]):
            with self.assertRaises(ValueError):
                summary(cases, invalid)
        self.assertEqual(outcomes.ARMS, ("repo-v4", "repo-v5", "without-model"))

    def test_planner_errors_limits_and_invalid_drafts_are_retained(self):
        with patch.object(evidence_planner, "investigate") as propose:
            for reason, usage, expected in (
                ("complete", dict(errors=1), "model_error"),
                ("budget", dict(errors=0), "step_limit"),
                ("complete", None, "invalid"),
                ("complete", dict(errors=0, calls=5), "step_limit"),
            ):
                propose.return_value = dict(usage=usage, reason=reason, plan=None)
                self.assertEqual(next_trial.predict("repo-v6", None, {}, None)["status"], expected)
            propose.return_value["plan"] = {"missing": "fields"}
            self.assertEqual(next_trial.predict("repo-v6", None, {}, None)["status"], "invalid")
            propose.side_effect = ValueError()
            self.assertEqual(next_trial.predict("repo-v6", None, {}, None)["status"], "error")
        self.assertEqual(study.grounded.PLANNER_VERSION, "repo-v5")


class TrialStages(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.sample, self.out, self.lock = (self.root / p for p in ("sample", "out", "lock.json"))
        self.enterContext(redirect_stdout(StringIO()))

    def trial(self):
        lock = next_trial.freeze(self.lock, "X")
        self.assertEqual(lock["policy"]["arms"], list(ARMS))
        self.assertTrue(set(next_trial.SOURCES) <= lock["policy"]["sources"].keys())
        self.assertEqual(study.policy(), study.load(study.HERE / "H/planner.json")["policy"])
        rows, bases, reports, labels = [], [], [], []
        repo, date = "owner/project", "2020-01-01T00:00:00Z"
        for i in range(1, 5):
            title, body = f"Example {i}", "api.fix(1) should return 2"
            issue = dict(repo=repo, number=i)
            reports.append(dict(issue, created_at=date, title=title, body=body))
            rows.append(
                dict(
                    issue,
                    created_at=date,
                    url=f"https://github.com/{repo}/issues/{i}",
                    skip=False,
                    sha256=screen.fingerprint(title, body),
                )
            )
            base = dict(issue, base="a" * 40)
            bases.append(base)
            labels.append(
                dict(
                    base,
                    merge="b" * 40,
                    pr=i + 50,
                    runtime=["api.py"],
                    tests=["test.py"],
                    assertions=[["test.py", 4]],
                    context=[],
                )
            )
        sample = {
            "manifest.json": dict(rows=rows, repositories=[dict(repo=repo, canonical=repo)]),
            "bases.json": bases,
            "private/runtime.json": reports,
            "private/labels.json": labels,
        }
        for name, value in sample.items():
            study.write(self.sample / name, value)
        study.write(
            self.sample / "freeze.json", dict(sha256={k: study.digest(self.sample / k) for k in sample})
        )
        trial = next_trial.Study("X", self.sample, self.out, self.lock)
        for side, sha, value in (("base", "a", 1), ("target", "b", 2)):
            folder = trial.location(self.out, repo, sha * 40)
            folder.mkdir(parents=True)
            (folder / "api.py").write_text(f"def fix(x):\n    return {value}\n")
            row = dict(snapshot=index.scan(folder).digest, stats=dict(truncated=False))
            study.write(self.out / f"{side}-index.json", {r["case"]: row for r in trial.rows})
        return trial

    def test_precommit_checked_before_opening_any_manifest(self):
        study.write(self.sample / "precommit.json", {"synthetic": True})
        with self.assertRaisesRegex(ValueError, "Unexpected sampling commitment"):
            next_trial.Study("I", self.sample, self.out, self.lock)
        study.write(self.sample / "freeze.json", dict(sha256={"precommit.json": "0" * 64}))
        with patch.object(next_trial, "PRECOMMIT", study.digest(self.sample / "precommit.json")):
            with self.assertRaisesRegex(ValueError, "Inconsistent sampling seal"):
                next_trial.Study("I", self.sample, self.out, self.lock)
            (self.sample / "freeze.json").write_text('{"sha256": {}}')
            with self.assertRaisesRegex(ValueError, "Unexpected sampling archive"):
                next_trial._commitment(self.sample, "I")
            with patch.object(next_trial, "I_SAMPLE", study.digest(self.sample / "freeze.json")):
                next_trial._commitment(self.sample, "I")
            with self.assertRaisesRegex(ValueError, "Unexpected sampling commitment"):
                next_trial._commitment(self.sample, "J")
            with patch.object(next_trial, "REPLICATION", study.digest(self.sample / "precommit.json")):
                next_trial._commitment(self.sample, "J")
        self.assertFalse(self.out.exists())

    def test_freeze_rejects_source_changes_and_restores_the_earlier_policy(self):
        first = next_trial.freeze(self.lock, "X")
        self.assertEqual(first, next_trial.freeze(self.lock, "X"))
        with patch.object(next_trial, "SOURCES", next_trial.SOURCES[:-1]):
            with self.assertRaisesRegex(ValueError, "changed after freeze"):
                next_trial.freeze(self.lock, "X")
        self.assertIs(study.policy, next_trial.previous_policy)

    def test_rotated_planning_shared_judgments_replay_and_portable_audit(self):
        trial, engine, order = self.trial(), Mock(), []
        expected = dict(status="ok", value=2)
        cat = contract.Catalog(trial.snapshot(trial.rows[0]))
        spec = observations.parse_call("api.fix(1)", cat)
        plan = dict(spec=spec, expected=expected, call=contract.call_text(spec))

        def planner(version):
            def propose(snap, report, *, model):
                self.assertEqual(set(report), {"title", "body"})
                self.assertIn(model, (None, engine))
                order.append(version if model is engine else "without-model")
                return dict(plan=plan, usage=dict(calls=int(model is engine), errors=0), reason="done")

            return propose

        with (
            patch.object(study.model, "installed", return_value=True),
            patch.object(study.model, "LocalModel", return_value=engine),
            patch.object(study.guided, "investigate", planner("repo-v4")),
            patch.object(study.grounded, "investigate", planner("repo-v5")),
            patch.object(evidence_planner, "investigate", planner("repo-v6")),
        ):
            trial.plan()
            trial.plan()
        self.assertEqual(order, [arm for i in range(4) for arm in ARMS[i:] + ARMS[:i]])
        self.assertIs(study.predict, next_trial.previous_predict)
        self.assertEqual(study.ARMS, outcomes.ARMS)
        self.assertEqual(engine.close.call_count, 2)
        blind = trial.blind()
        self.assertEqual(len(blind), 4)
        self.assertEqual(set(blind[0]), {"id", "call", "expected", "title", "body"})
        votes = [
            dict(id=item["id"], operation="yes", expectation="yes", reason="Example") for item in blind
        ]
        study.write(self.out / "review-1.json", votes)
        with self.assertRaises(FileNotFoundError):
            measurement.references(trial)
        study.write(self.out / "review-2.json", votes)
        responses = [dict(status="ok", value=i, backend="macos") for i in (1, 2, 1, 2)]
        responses += [
            dict(status="exception", exception="AssertionError", backend="macos"),
            dict(status="ok", value=None, backend="macos"),
        ]
        with patch.object(isolate, "run", side_effect=responses * 4) as worker:
            measurement.measure(trial, execute=True)
            measurement.measure(trial, execute=False)
        self.assertEqual(worker.call_count, 24)
        result = next_trial.export(trial)
        self.assertEqual(result["arms"]["repo-v6"]["success"], 4)
        self.assertEqual(result["unique_proposals"], 4)
        public = self.out / "public"
        self.assertEqual(next_trial.audit(public), result)
        next_trial.main(["audit", "--group", "X", "--out", str(public)])
        seals = public / "seals.json"
        original = study.load(seals)
        for change in ("missing", "order", "summary"):
            invalid = deepcopy(original)
            if change == "missing":
                del invalid["files"]["cases.json"]
            elif change == "order":
                invalid["stages"]["reviews"]["at"] = "2020-01-01T00:00:00+00:00"
            else:
                (public / "summary.json").write_text("{}")
                invalid["files"]["summary.json"] = study.digest(public / "summary.json")
            seals.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError):
                next_trial.audit(public)
        trial.decision("X01", "repo-v6").write_text("{}")
        with self.assertRaisesRegex(ValueError, "Evidence has changed"):
            trial.review()
