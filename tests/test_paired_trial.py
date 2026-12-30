"""Paired studies on invented issue archives, inert sources and scripted worker replies."""

from contextlib import redirect_stderr
from io import StringIO
import json
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from benchmarks.grounding import (
    measurement,
    next_trial,
    paired_trial as trial,
    semantic_trial,
    stage_limited,
    study,
    transfer_trial,
)
from tests import test_evidence_trial as first
from tests.test_semantic_trial import measured, votes
from workbench import contract, isolate, observations


def publish(folder, name, value):
    """Change one synthetic public file and recompute its superficial checksum."""
    path = folder / name
    path.write_text(json.dumps(value))
    seals = study.load(folder / "seals.json")
    if name == "planner.json":
        seals["planner"] = study.digest(path)
    else:
        seals["files"][name] = study.digest(path)
    (folder / "seals.json").write_text(json.dumps(seals))


def pins(directory):
    return {p: study.digest(p) for p in directory.rglob("*") if p.is_file()}


class PairedTrial(unittest.TestCase):
    def setUp(self):
        first.TrialStages.setUp(self)
        source = first.TrialStages.trial(self)
        self.catalog = contract.Catalog(source.snapshot(source.rows[0]))
        spec = observations.parse_call("api.fix(1)", self.catalog)
        self.plan = dict(spec=spec, expected=dict(status="ok", value=2), call=contract.call_text(spec))
        self.open = dict(self.plan, expected=None)
        self.reference = self.root / "reference"
        self.extra = self.root / "paired"
        self.paired_lock = self.root / "paired.json"
        self.enterContext(patch.object(study.model, "installed", return_value=True))
        self.enterContext(patch.object(study.model, "LocalModel", side_effect=Mock))
        self.enterContext(patch.object(isolate, "run", side_effect=AssertionError("No real execution")))

    def quota_sample(self):
        pre = self.sample / "precommit.json"
        study.write(pre, {"synthetic": True})
        if self.group == "K":
            self.enterContext(patch.object(transfer_trial, "PRECOMMIT", study.digest(pre)))
        else:
            self.enterContext(patch.object(next_trial, "REPLICATION", study.digest(pre)))
        path = self.sample / "freeze.json"
        pins = study.load(path)["sha256"]
        for name in pins:
            value = study.load(self.sample / name)
            del (value["rows"] if name == "manifest.json" else value)[2:]
            (self.sample / name).write_text(json.dumps(value))
            pins[name] = study.digest(self.sample / name)
        path.write_text(json.dumps(dict(sha256={**pins, "precommit.json": study.digest(pre)})))

    def prepare(self, group):
        self.group = group
        self.origin = None if group == "K" else self.root / "origin"
        if group in ("J", "K"):
            self.quota_sample()
        trial.freeze(self.paired_lock, group)
        lock = self.root / "primary.json"
        if group == "K":
            transfer_trial.freeze(lock)
            primary = transfer_trial.Transfer(self.sample, self.reference, lock)
            arms, base = transfer_trial.ARMS, trial.BASE
        else:
            next_trial.freeze(lock, group)
            primary = next_trial.Study(group, self.sample, self.origin, lock)
            arms, base = next_trial.ARMS, semantic_trial.BASE
            self.semantic_lock = self.root / "semantic.json"
            semantic_trial.freeze(self.semantic_lock, group)
        shutil.copytree(self.out / "trees", primary.out / "trees")
        for side in ("base", "target"):
            source = study.load(self.out / f"{side}-index.json")["X01"]
            index = {r["case"]: source for r in primary.rows}
            if group == "G":
                index["G04"] = stage_limited._unavailable("archive_size")
            if side == "base":
                study.write(primary.out / "base-index.json", index)
            else:
                self.targets = index
        for row in primary.rows:
            key = row["case"]
            for arm in arms:
                item = dict(
                    case=key, arm=arm, plan=None, trace=None, issue=None, usage={}, status="ok", ms=273
                )
                if key == "G04":
                    item.update(ms=0, status="source_error", issue="archive_size")
                elif key[-1] == "1" or (key[-1] == "2" and arm != base):
                    # G02's expected answer occurs only in the four-arm original.
                    plan = self.plan if arm == base or key in ("G02", "J02") else self.open
                    _, _, artifact = observations.describe(plan["spec"], self.catalog, plan["expected"])
                    item["plan"] = dict(plan, artifact=(artifact or {}).get("sha256"))
                    if arm == base:
                        item["usage"] = dict(calls=1, input_tokens=80, output_tokens=10, errors=0)
                study.write(primary.decision(key, arm), item)
        self.primary = primary
        self.packets = primary.blind()
        if self.origin:
            self.complete_development()

    def primary_review(self):
        for i in (1, 2):
            study.write(self.primary.out / f"review-{i}.json", votes(self.packets))
        self.primary.review()

    def complete_development(self):
        reference = semantic_trial.Study(
            self.group, self.sample, self.reference, self.semantic_lock, self.origin
        )

        def propose(snap, report, *, model):
            plan = {"Example 1": self.plan, "Example 3": self.open}.get(report["title"])
            return dict(plan=plan, usage=dict(calls=int(model is not None), errors=0), reason="done")

        planner = SimpleNamespace(investigate=propose)
        with patch.object(semantic_trial, "import_module", return_value=planner):
            reference.plan()
        self.v7 = reference.blind()
        self.primary_review()
        union = {p["id"]: p for p in self.packets + self.v7}
        for i in (1, 2):
            study.write(self.reference / f"review-{i}.json", votes(union.values()))
        reference.review()
        study.write(self.origin / "target-index.json", self.targets)
        with patch.object(observations, "run", side_effect=measured):
            measurement.measure(self.primary, execute=True)
        next_trial.export(self.primary)
        with patch.object(observations, "run", side_effect=measured):
            reference.measure(execute=True)
        semantic_trial.export(reference)

    def supplement(self):
        return trial.Study(
            self.group, self.sample, self.extra, self.paired_lock, self.reference, self.origin
        )

    def plan_extra(self):
        extra = self.supplement()
        order = []
        engine = Mock()

        def propose(snap, report, *, model):
            self.assertEqual(set(report), {"title", "body"})
            self.assertIn(model, (None, engine))
            order.append(model is engine)
            plan = self.plan if model is engine else self.open if report["title"] == "Example 1" else None
            return dict(plan=plan, usage=dict(errors=0, calls=int(model is engine)), reason="done")

        planner = SimpleNamespace(investigate=propose, PLANNER_VERSION=trial.NEW)
        with (
            patch.object(trial, "import_module", return_value=planner),
            patch.object(study.model, "LocalModel", return_value=engine),
        ):
            extra.plan()
            extra.plan()
        engine.close.assert_called_once()
        self.assertEqual(order, [True, False, False, True] + ([True, False] if self.group == "G" else []))
        self.assertFalse((self.extra / "trees").exists())
        self.assertFalse((self.extra / "target-index.json").exists())
        with self.assertRaisesRegex(ValueError, "indexed reference"):
            extra.stage()
        return extra, extra.blind()

    def measure_extra(self, expected_runs=1):
        with patch.object(observations, "run", side_effect=measured) as probe:
            self.supplement().measure(execute=True)
            self.supplement().measure()
        self.assertEqual(probe.call_count, expected_runs)
        return trial.export(self.supplement())

    def test_k_preserves_reference_reuses_shared_measurements_and_audits_portably(self):
        self.prepare("K")
        extra, blind = self.plan_extra()
        self.primary_review()
        union = {p["id"]: p for p in self.packets + blind}
        study.write(self.extra / "review-1.json", votes(union.values()))
        study.write(self.extra / "review-2.json", votes(blind))
        extra.review()
        with self.assertRaisesRegex(ValueError, "reference measurements first"):
            extra.measure(execute=True)
        study.write(self.reference / "target-index.json", self.targets)
        with patch.object(observations, "run", side_effect=measured):
            measurement.measure(self.primary, execute=True)
        original = transfer_trial.export(self.primary)
        before = pins(self.reference)
        result = self.measure_extra()
        self.assertEqual(pins(self.reference), before)
        self.assertEqual(set(result["arms"]), set(trial.ARMS))
        self.assertEqual(result["arms"][trial.BASE], original["arms"][trial.BASE])
        self.assertEqual(result["arms"][trial.NEW]["success"], 2)
        self.assertEqual(result["paired"][trial.BASE]["gained"], ["K02"])
        self.assertEqual(result["paired"][trial.OFF]["gained"], ["K01", "K02"])
        public = self.root / "portable"
        reference = self.root / "portable-reference"
        shutil.copytree(self.extra / "public", public)
        shutil.copytree(self.reference / "public", reference)
        self.assertEqual(trial.audit(public, reference), result)
        trial.main(["audit", "--group", "K", "--reference", str(reference), "--out", str(public)])
        seals = study.load(public / "seals.json")
        for stage in ("reviews", "runs"):
            seals["stages"][stage]["at"] = "2099-01-01T00:00:00+00:00"
        (public / "seals.json").write_text(json.dumps(seals))
        with self.assertRaisesRegex(ValueError, "not sealed in time"):
            trial.audit(public, reference)
        shutil.copyfile(self.extra / "public/seals.json", public / "seals.json")
        records = study.load(public / "records.json")
        next(r for r in records if r["arm"] == trial.BASE)["decision"] = "f" * 64
        publish(public, "records.json", records)
        with self.assertRaisesRegex(ValueError, "baseline differs"):
            trial.audit(public, reference)

    def test_g_reuses_only_identical_packets_even_when_absent_from_v7(self):
        self.prepare("G")
        before = [pins(path) for path in (self.reference, self.origin)]
        extra, blind = self.plan_extra()
        prior_ids = {p["id"] for p in self.packets + self.v7}
        new = [p for p in blind if p["id"] not in prior_ids]
        self.assertEqual([p["title"] for p in new], ["Example 3"])
        self.assertFalse((self.reference / "trees").exists())
        for i in (1, 2):
            study.write(self.extra / f"review-{i}.json", votes(new))
        self.assertEqual(len(extra.review()), len(blind))
        result = self.measure_extra()
        self.assertEqual(before, [pins(path) for path in (self.reference, self.origin)])
        self.assertEqual(result["paired"][trial.BASE]["gained"], ["G02", "G03"])
        self.assertTrue(all(m["status"]["source_error"] == 1 for m in result["arms"].values()))
        public, reference, origin = (p / "public" for p in (self.extra, self.reference, self.origin))
        self.assertEqual(trial.audit(public, reference, "G", origin), result)
        with self.assertRaisesRegex(ValueError, "origin"):
            trial.audit(public, reference, "G")
        # No summary statistic changes when replacing a receipt. The proposal
        # was last seen in the four-arm archive, so v7 alone cannot catch this.
        records = study.load(public / "records.json")
        next(r for r in records if r["case"] == "G02" and r["arm"] == trial.NEW)["receipt"] = "e" * 64
        publish(public, "records.json", records)
        with self.assertRaisesRegex(ValueError, "different evidence"):
            trial.audit(public, reference, "G", origin)
        cases = study.load(origin / "cases.json")
        cases[-1]["partial"][0] = False
        publish(origin, "cases.json", cases)
        with self.assertRaisesRegex(ValueError, "marked partial"):
            trial.audit(public, reference, "G", origin)

    def test_j_development_after_both_earlier_trials_finished(self):
        self.prepare("J")
        extra, blind = self.plan_extra()
        self.assertTrue({p["id"] for p in blind} <= {p["id"] for p in self.packets + self.v7})
        for i in (1, 2):
            study.write(self.extra / f"review-{i}.json", [])
        self.assertEqual(len(extra.review()), len(blind))
        result = self.measure_extra(expected_runs=0)
        self.assertEqual(result["paired"][trial.BASE]["gained"], ["J02"])
        reference = self.reference / "public"
        policy = study.load(reference / "planner.json")
        policy["policy"]["seconds"] += 1
        publish(reference, "planner.json", policy)
        with self.assertRaisesRegex(ValueError, "scoring changed"):
            trial.audit(self.extra / "public", reference, "J", self.origin / "public")

    def test_k_refuses_early_targets_missing_or_changed_votes_and_late_lock(self):
        self.prepare("K")
        lock = study.load(self.paired_lock)
        self.paired_lock.write_text(json.dumps(dict(lock, sealed_at="2099-01-01T00:00:00+00:00")))
        with self.assertRaisesRegex(ValueError, "before primary decisions"):
            self.supplement()
        self.paired_lock.write_text(json.dumps(lock))
        extra, blind = self.plan_extra()
        with self.assertRaisesRegex(ValueError, "Seal both reviews"):
            extra.measure(execute=True)
        self.primary_review()
        study.write(self.extra / "review-1.json", [])
        with self.assertRaisesRegex(ValueError, "Missing or duplicate"):
            extra.review()
        changed = votes(blind)
        shared = {p["id"] for p in self.packets}
        next(r for r in changed if r["id"] in shared)["operation"] = "no"
        (self.extra / "review-1.json").write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError, "different judgments"):
            extra.review()
        study.write(self.reference / "target-index.json", self.targets)
        for action in (self.supplement, extra.review):
            with self.assertRaisesRegex(ValueError, "before staging targets"):
                action()
        self.assertFalse((self.extra / "reviews.json").exists())
        self.assertFalse((self.extra / "target-index.json").exists())

    def test_rejects_changed_packet_with_same_id_before_vote_reuse(self):
        self.prepare("G")
        extra, blind = self.plan_extra()
        shared = {p["id"] for p in self.packets}
        next(p for p in blind if p["id"] in shared)["body"] = "Different report"
        with patch.object(extra, "blind", return_value=blind):
            with self.assertRaisesRegex(ValueError, "Conflicting blind packets"):
                extra.review()
        self.assertFalse((self.extra / "reviews.json").exists())

    def test_commitment_directory_guards_and_reference_integrity(self):
        self.prepare("K")
        with self.assertRaisesRegex(ValueError, "separate"):
            trial.Study("K", self.sample, self.reference / "overwrite", self.paired_lock, self.reference)
        with patch.object(transfer_trial, "PRECOMMIT", "0" * 64):
            with self.assertRaisesRegex(ValueError, "sampling commitment"):
                self.supplement()
        extra, _ = self.plan_extra()
        self.primary.decision("K01", trial.BASE).write_text("{}")
        with self.assertRaisesRegex(ValueError, "Reference evidence"):
            extra.decisions()

    def test_arm_policy_and_group_guards(self):
        lock = trial.freeze(self.paired_lock, "G")
        self.assertEqual(lock["policy"]["arms"], list(trial.ARMS))
        self.assertEqual(lock["policy"]["reuse"], trial.BASE)
        sources = set(lock["policy"]["sources"])
        for module in (next_trial, semantic_trial, transfer_trial, trial):
            self.assertTrue(set(module.SOURCES) <= sources)
        with patch.object(trial, "SOURCES", trial.SOURCES[:-1]):
            with self.assertRaisesRegex(ValueError, "changed after freeze"):
                trial.freeze(self.paired_lock, "G")
        with self.assertRaisesRegex(ValueError, "Never regenerate"):
            trial.predict(trial.BASE, None, {}, None)
        with self.assertRaisesRegex(ValueError, "Unknown supplemental arm"):
            trial.summary([], [{"arm": "repo-v6"}])
        self.assertEqual(semantic_trial.ARMS, ("repo-v6", "repo-v7", "without-model"))
        self.assertEqual(next_trial.ARMS, ("repo-v4", "repo-v5", "repo-v6", "without-model"))
        for args in (
            ["freeze", "--group", "X", "--lock", str(self.paired_lock)],
            ["audit", "--group", "K", "--out", "p", "--reference", "r", "--origin", "o"],
            ["audit", "--group", "J", "--out", "p", "--reference", "r"],
        ):
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                trial.main(args)
