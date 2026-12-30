"""A frozen comparison of the paired reader and the guarded, claim-aware reader."""

from __future__ import annotations

import argparse
from pathlib import Path
from unittest.mock import patch

from workbench import claim_planner
from . import (
    next_trial,
    paired_trial,
    profile_trial,
    semantic_trial,
    stage_limited,
    study,
    transfer_trial,
)
from .outcomes import validate
from .study import HERE, ROOT, digest, load, write

BASE = "repo-v8"
NEW = "repo-v9"
OFF = "without-model"
ARMS = (BASE, NEW, OFF)
FRESH = {"K": transfer_trial.PRECOMMIT, "L": profile_trial.PRECOMMIT}
GROUPS = (*paired_trial.GROUPS, "L")
SOURCES = (
    "docs/claim-trial-plan.md",
    "benchmarks/grounding/claim_trial.py",
    "benchmarks/grounding/control_trial.py",
    "benchmarks/grounding/claim_controls.py",
    "workbench/answer_clauses.py",
    "workbench/claim_planner.py",
    "workbench/state_guard.py",
    "workbench/state_guard_worker.py",
)


def policy():
    prior = profile_trial.policy()
    sources = {**prior["sources"], **{name: digest(ROOT / name) for name in SOURCES}}
    return dict(prior, arms=list(ARMS), sources=sources, reuse=BASE, precommit=FRESH)


def freeze(path, group):
    validate(group in GROUPS, "Unknown supplementary group.")
    with patch.object(study, "policy", policy):
        return study.freeze(path, group)


def predict(arm, snap, report, engine):
    validate(arm in (NEW, OFF) and claim_planner.PLANNER_VERSION == NEW, "Unknown reader.")
    with patch.object(study, "grounded", claim_planner):
        return next_trial.predict("repo-v5", snap, report, engine if arm == NEW else None)


def _method():
    # Preserve the exact original row, vote, timing and scoring logic.
    return patch.multiple(semantic_trial, BASE=BASE, NEW=NEW, ARMS=ARMS, predict=predict)


def summary(cases, records):
    with _method():
        return semantic_trial.summary(cases, records)


def compare(cases, records, result, reference):
    with _method():
        semantic_trial._compare(cases, records, result, reference)


class Study(semantic_trial.Study):
    def __init__(self, group, sample, out, lock, reference, trees):
        validate(group in GROUPS, "Unexpected group.")
        self.reference = reference.resolve()
        self.trees = trees.resolve()
        for folder in (self.reference, self.trees, sample.resolve()):
            validate(
                not out.resolve().is_relative_to(folder) and not folder.is_relative_to(out.resolve()),
                "Use a separate trial directory.",
            )
        validate(
            all(not (out / p).is_symlink() for p in ("decisions", "measurements", "public")),
            "Unexpected study link.",
        )
        if group in FRESH:
            for folder in (self.trees, self.reference):
                paired_trial._before_targets(folder, out)
                validate(
                    load(lock)["sealed_at"] <= load(folder / "decisions.json")["sealed_at"],
                    "Seal the supplemental method before any primary decisions.",
                )
            validate(
                digest(sample / "precommit.json") == FRESH[group]
                and load(sample / "freeze.json")["sha256"]["precommit.json"] == FRESH[group],
                "Unexpected sampling commitment.",
            )
        with patch.object(next_trial, "policy", policy):
            next_trial.Study.__init__(self, group, sample, out, lock)
        if group == "K":
            transfer_trial.quota(self.rows)
        if group == "L":
            validate(
                profile_trial.strata(self.rows) == self._pinned("strata.json"),
                "Inconsistent project membership.",
            )
        inputs = self._sealed("decisions", "inputs.json")
        validate(
            inputs["rows"] == self.rows and inputs["sample"] == digest(sample / "freeze.json"),
            "Mismatched reports or first parents.",
        )
        self.index = self._sealed("decisions", "base-index.json")
        validate(set(self.index) == {r["case"] for r in self.rows}, "Changed base index.")
        write(out / "base-index.json", self.index)

    def location(self, root, repo, sha):
        return study.Study.location(self, self.trees, repo, sha)

    def plan(self):
        with _method():
            super().plan()

    def decisions(self):
        with _method():
            return super().decisions()

    def review(self):
        if self.group in FRESH:
            for folder in (self.reference, self.trees):
                paired_trial._before_targets(folder, self.out)
                validate(
                    load(self.out / "blinding.json")["sealed_at"]
                    <= load(folder / "reviews.json")["sealed_at"],
                    "Blind all supplementary predictions before primary review.",
                )
        return super().review()

    def measure(self, *, execute=False):
        if self.group in FRESH:
            for folder in (self.reference, self.trees):
                paired_trial._ordered(
                    self.seal, paired_trial._stage_times(folder), paired_trial._stage_times(self.out)
                )
        return super().measure(execute=execute)


def original(group):
    if group == "L":
        profile_trial.audit(HERE / group)
        return HERE / group
    ref = HERE / "paired" / group
    if group == "K":
        paired_trial.audit(ref, HERE / group, group)
    else:
        origin = HERE / "dev" / group if group in ("G", "H") else HERE / group
        paired_trial.audit(ref, HERE / "semantic" / group, group, origin)
    return ref


def check_order(folder, ref):
    a, b = load(ref / "seals.json"), load(folder / "seals.json")
    lock = load(folder / "planner.json")
    validate(
        a["sample"] == b["sample"] and lock["python"] == load(ref / "planner.json")["python"],
        "Different sample or runtime.",
    )
    if lock["group"] in FRESH:
        paired_trial._ordered(lock, *({k: v["at"] for k, v in doc["stages"].items()} for doc in (a, b)))


def audit(folder, group):
    validate(group in GROUPS, "Unexpected claim study.")
    ref = original(group)
    with patch.multiple(next_trial, policy=policy, summary=summary):
        stage_limited.verify(folder, group)
    check_order(folder, ref)
    if group == "K":
        check_order(folder, HERE / "K")
    result = load(folder / "summary.json")
    compare(load(folder / "cases.json"), load(folder / "records.json"), result, ref)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "stage", choices=("freeze", "plan", "blind", "review", "run", "verify", "export", "audit")
    )
    p.add_argument("--group", choices=GROUPS, required=True)
    for arg in ("sample", "out", "lock", "reference", "trees"):
        p.add_argument("--" + arg, type=Path)
    args = p.parse_args()
    if args.stage == "audit":
        print(
            "Verified", audit(args.out or HERE / "claims" / args.group, args.group)["reports"], "cases."
        )
        return
    if not args.lock:
        p.error("Supply --lock.")
    if args.stage == "freeze":
        print(freeze(args.lock, args.group)["sealed_at"], digest(args.lock))
        return
    if not all((args.sample, args.out, args.reference, args.trees)):
        p.error("Supply --sample, --out, --reference and --trees.")
    trial = Study(args.group, args.sample, args.out, args.lock, args.reference, args.trees)
    if args.stage == "plan":
        trial.plan()
    elif args.stage == "blind":
        print(len(trial.blind()), "proposals.")
    elif args.stage == "review":
        print(len(trial.review()), "judgments.")
    elif args.stage in ("verify", "run"):
        trial.measure(execute=args.stage == "run")
    else:
        with patch.object(next_trial, "summary", summary):
            next_trial.export(trial)
        print("Verified", audit(trial.out / "public", args.group)["reports"], "cases.")


if __name__ == "__main__":
    main()
