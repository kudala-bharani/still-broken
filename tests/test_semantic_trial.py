"""Exercise the supplemental trial using invented reports, sources and worker replies."""

from __future__ import annotations

from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from benchmarks.grounding import measurement, next_trial, semantic_trial as trial, stage_limited, study
from tests import test_evidence_trial as first
from workbench import contract, isolate, observations


def votes(packets):
    return [
        dict(id=p["id"], operation="yes", expectation="yes" if p["expected"] else "open", reason="Example")
        for p in packets
    ]


run = observations.run


def measured(before, after, spec, expected, *, backend):
    replies = [dict(status="ok", value=i, backend="macos") for i in (1, 2, 1, 2)]
    if expected:
        replies += [
            dict(status="exception", exception="AssertionError", backend="macos"),
            dict(status="ok", value=None, backend="macos"),
        ]
    with patch.object(isolate, "run", side_effect=replies) as worker:
        result = run(before, after, spec, expected, backend=backend)
    assert backend == "macos" and worker.call_count == len(replies)
    return result


class Supplement(unittest.TestCase):
    def setUp(self):
        first.TrialStages.setUp(self)
        self.primary = first.TrialStages.trial(self)
        self.extra = self.root / "supplement"
        self.new_lock = self.root / "supplement.json"
        self.locked = trial.freeze(self.new_lock, "X")
        cat = contract.Catalog(self.primary.snapshot(self.primary.rows[0]))
        spec = observations.parse_call("api.fix(1)", cat)
        self.plan = dict(spec=spec, expected=dict(status="ok", value=2), call=contract.call_text(spec))
        path = self.out / "base-index.json"
        index = study.load(path)
        index["X04"] = stage_limited._unavailable("python_tree")
        path.write_text(json.dumps(index))
        for row in self.primary.rows:
            key = row["case"]
            for arm in next_trial.ARMS:
                item = dict(
                    case=key, arm=arm, plan=None, trace=None, issue=None, usage={}, status="ok", ms=315
                )
                if key == "X04":
                    item.update(status="source_error", issue="python_tree", ms=0)
                elif key in ("X01", "X02"):
                    expected = (
                        None
                        if (key, arm) in (("X01", "repo-v5"), ("X02", trial.BASE))
                        else self.plan["expected"]
                    )
                    _, _, artifact = observations.describe(spec, cat, expected)
                    item["plan"] = dict(
                        self.plan, expected=expected, artifact=(artifact or {}).get("sha256")
                    )
                    if arm == trial.BASE:
                        item["usage"] = dict(calls=2, input_tokens=100, output_tokens=8, errors=0)
                study.write(self.primary.decision(key, arm), item)
        self.primary_packets = self.primary.blind()

    def supplement(self):
        return trial.Study("X", self.sample, self.extra, self.new_lock, self.out)

    def prepare(self):
        extra, model, order = self.supplement(), Mock(), []

        def propose(snap, report, *, model):
            self.assertEqual(set(report), {"title", "body"})
            self.assertEqual(snap.digest, extra.index["X01"]["snapshot"])
            order.append((report["title"], model is not None))
            plan = self.plan if model is not None or report["title"] != "Example 3" else None
            return dict(plan=plan, reason="done", usage=dict(errors=0, calls=int(model is not None)))

        with (
            patch.object(study.model, "installed", return_value=True),
            patch.object(study.model, "LocalModel", return_value=model),
            patch.object(trial, "import_module", return_value=SimpleNamespace(investigate=propose)),
            patch.object(isolate, "run", side_effect=AssertionError("No execution before reviews")),
        ):
            extra.plan()
            extra.plan()
            blind = extra.blind()
        model.close.assert_called_once()
        self.assertEqual(
            order,
            [
                ("Example 1", True),
                ("Example 1", False),
                ("Example 2", False),
                ("Example 2", True),
                ("Example 3", True),
                ("Example 3", False),
            ],
        )
        self.assertFalse((self.extra / "trees").exists())
        self.assertFalse((self.extra / "target-index.json").exists())
        self.assertEqual(len(blind), 4)
        self.assertTrue(all(set(p) == {"id", "title", "body", "call", "expected"} for p in blind))
        return extra, blind

    def judge(self, extra, packets):
        union = {p["id"]: p for p in self.primary_packets + packets}
        self.assertEqual(len(union), 5)
        for name in ("review-1.json", "review-2.json"):
            study.write(self.out / name, votes(self.primary_packets))
        self.primary.review()
        study.write(self.extra / "review-1.json", votes(union.values()))
        study.write(self.extra / "review-2.json", votes(packets))
        self.assertEqual(len(extra.review()), 4)

    def test_supplement_reuses_all_shared_measurements_and_original_costs(self):
        extra, blind = self.prepare()
        self.judge(extra, blind)
        with patch.object(observations, "run", side_effect=measured) as probe:
            measurement.measure(self.primary, execute=True)
            self.assertEqual(probe.call_count, 4)
        primary_score = next_trial.export(self.primary)

        def pins():
            return {p: study.digest(p) for p in self.out.rglob("*") if p.is_file()}

        original = pins()
        with patch.object(observations, "run", side_effect=measured) as probe:
            self.supplement().measure(execute=True)
            self.supplement().measure(execute=False)
            self.assertEqual(probe.call_count, 1)
        result = trial.export(self.supplement())
        self.assertEqual(pins(), original)
        self.assertEqual(result["arms"][trial.BASE], primary_score["arms"][trial.BASE])
        self.assertEqual(result["reports"], 4)
        self.assertEqual(result["arms"][trial.NEW]["success"], 3)
        self.assertEqual(result["paired"][trial.BASE]["gained"], ["X02", "X03"])
        self.assertEqual(result["paired"][trial.OFF]["gained"], ["X03"])
        self.assertEqual(result["paired"][trial.BASE]["sign_p"], 0.5)
        self.assertEqual(set(result["arms"]), set(trial.ARMS))
        for score in result["arms"].values():
            self.assertEqual(score["status"]["source_error"], 1)
        public = self.extra / "public"
        self.assertEqual(trial.audit(public, self.out / "public"), result)
        # A plausible replacement digest changes no summary. It still must
        # fail the exact cross-trial baseline comparison after resealing.
        rows = study.load(public / "records.json")
        next(r for r in rows if r["arm"] == trial.BASE)["decision"] = "f" * 64
        (public / "records.json").write_text(json.dumps(rows))
        seals = study.load(public / "seals.json")
        seals["files"]["records.json"] = study.digest(public / "records.json")
        (public / "seals.json").write_text(json.dumps(seals))
        with self.assertRaisesRegex(ValueError, "baseline differs"):
            trial.audit(public, self.out / "public")

    def test_measurement_cannot_read_targets_before_shared_votes_are_sealed(self):
        extra, packets = self.prepare()
        with self.assertRaisesRegex(ValueError, "Seal both reviews"):
            extra.measure(execute=True)
        for file in ("review-1.json", "review-2.json"):
            study.write(self.out / file, votes(self.primary_packets))
        self.primary.review()
        changed = deepcopy(votes(packets))
        common = {r["id"] for r in self.primary_packets}
        next(row for row in changed if row["id"] in common)["operation"] = "no"
        study.write(self.extra / "review-1.json", changed)
        with self.assertRaisesRegex(ValueError, "different judgments"):
            extra.review()
        self.assertFalse((self.extra / "reviews.json").exists())
        self.assertFalse((self.extra / "target-index.json").exists())

    def test_primary_mutation_source_limit_and_directory_guards(self):
        with self.assertRaisesRegex(ValueError, "separate"):
            trial.Study("X", self.sample, self.out / "other", self.new_lock, self.out)
        extra, _ = self.prepare()
        path = extra.decision("X04", trial.NEW)
        path.write_text(json.dumps(dict(study.load(path), ms=1)))
        with self.assertRaisesRegex(ValueError, "source error"):
            extra.decisions()
        self.primary.decision("X01", trial.BASE).write_text("{}")
        with self.assertRaisesRegex(ValueError, "Reference evidence"):
            extra.decisions()

    def test_development_requires_primary_export_and_replication_requires_order(self):
        # All paths refer to the same synthetic fixture. Fail before any
        # sampling inputs are loaded when the preceding seals are missing.
        with self.assertRaisesRegex(ValueError, "export the primary"):
            trial.Study("I", self.sample, self.extra, self.new_lock, self.out)
        study.write(self.out / "runs.json", {"sealed_at": study.now()})
        with self.assertRaisesRegex(ValueError, "before the primary run"):
            trial.Study("J", self.sample, self.extra, self.new_lock, self.out)
        self.assertFalse(self.extra.exists())

    def test_source_freeze_and_arm_isolation(self):
        sources = self.locked["policy"]["sources"]
        self.assertTrue(set(next_trial.SOURCES) | set(trial.SOURCES) <= set(sources))
        self.assertEqual(self.locked["policy"]["arms"], list(trial.ARMS))
        with patch.object(trial, "SOURCES", trial.SOURCES[:-1]):
            with self.assertRaisesRegex(ValueError, "changed after freeze"):
                trial.freeze(self.new_lock, "X")
        with self.assertRaisesRegex(ValueError, "Never regenerate"):
            trial.predict(trial.BASE, None, {}, None)
        with self.assertRaisesRegex(ValueError, "Unknown supplemental arm"):
            trial.summary([], [{"arm": "repo-v5"}])
        self.assertIs(next_trial.policy, trial.primary_policy)
        self.assertEqual(next_trial.ARMS, ("repo-v4", "repo-v5", "repo-v6", "without-model"))
