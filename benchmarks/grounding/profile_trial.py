"""Paired comparisons within the preregistered, pure-Python package roster."""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import (
    measurement,
    next_outcomes,
    next_trial,
    paired_trial,
    semantic_trial,
    stage_limited,
    study,
    transfer_trial,
)
from .outcomes import validate
from .study import ROOT, HERE, load, digest

GROUP = "L"
PRECOMMIT = "a9a169a08e24c5dec12a4c8f883095da246205963b138c4007446a16c7638e08"
ARMS = ("repo-v4", "repo-v7", "repo-v8", "without-model")
ROSTER = "benchmarks/grounding/profile/roster-hashes.json"
ROSTER_SHA = "12f93d3f82a4c93851b478e4913e298faccbca0d23e0c53c7206e4088a6f7a21"
SOURCES = ("docs/profile-trial-plan.md", "benchmarks/grounding/profile_trial.py", ROSTER)


def policy():
    original = paired_trial.policy()
    sources = {**original["sources"], **{key: digest(ROOT / key) for key in SOURCES}}
    validate(sources[ROSTER] == ROSTER_SHA, "Changed project roster.")
    original.pop("reuse")
    return dict(original, sources=sources, arms=list(ARMS), precommit={GROUP: PRECOMMIT})


def freeze(path):
    with patch.object(study, "policy", policy):
        return study.freeze(path, GROUP)


def predict(arm, snapshot, report, engine):
    validate(arm in ARMS, "Unknown profile trial arm.")
    if arm == "repo-v4":
        return next_trial.predict(arm, snapshot, report, engine)
    if arm == "repo-v7":
        return semantic_trial.predict(arm, snapshot, report, engine)
    return paired_trial.predict(arm, snapshot, report, engine)


def strata(cases):
    roster = load(ROOT / ROSTER)
    transfer_trial.quota(cases)
    result = {}
    for case in cases:
        key = sha256(case["repo"].casefold().encode()).hexdigest()
        validate(roster.get(key) in ("new", "returning"), "Outside preregistered project roster.")
        result[case["case"]] = roster[key]
    validate(
        len(result) == len(cases) and max(Counter(result.values()).values()) <= 16,
        "Duplicate or excessive cohort.",
    )
    return result


def _score(cases, records):
    # Use the original four-arm aggregation, including the independent
    # replay, vote consistency and budget checks. Its challenger slot is v5.
    validate(all(r["arm"] in ARMS for r in records), "Unknown arm.")
    slot = "repo-v5"
    rename = {paired_trial.NEW: slot}
    rows = [dict(r, arm=rename.get(r["arm"], r["arm"])) for r in records]
    names = tuple(rename.get(a, a) for a in ARMS)
    with patch.multiple(next_outcomes, ARMS=names, CHALLENGER=slot):
        result = next_outcomes.summary(cases, rows)
    result["arms"] = {
        paired_trial.NEW if arm == slot else arm: metrics for arm, metrics in result["arms"].items()
    }
    return result


def summary(cases, records):
    membership = strata(cases)
    result = _score(cases, records)
    result["membership"] = membership
    result["strata"] = {}
    for kind in ("new", "returning"):
        subset = [r for r in cases if membership[r["case"]] == kind]
        res = [r for r in records if membership[r["case"]] == kind]
        result["strata"][kind] = _score(subset, res) if subset else None
    return result


class Study(next_trial.Study):
    def __init__(self, sample, out, lock):
        pre = sample / "precommit.json"
        validate(
            not pre.is_symlink()
            and pre.is_file()
            and digest(pre) == PRECOMMIT
            and load(sample / "freeze.json")["sha256"]["precommit.json"] == PRECOMMIT,
            "Unexpected sampling commitment.",
        )
        pins = load(sample / "freeze.json")["sha256"]
        for name in ("bound.json", "strata.json", "roster-hashes.json"):
            file = sample / name
            validate(
                file.is_file() and not file.is_symlink() and digest(file) == pins.get(name),
                "Changed sample support file.",
            )
        validate(pins["roster-hashes.json"] == ROSTER_SHA, "Wrong roster.")
        with patch.object(next_trial, "policy", policy):
            super().__init__(GROUP, sample, out, lock)
        expected = strata(self.rows)
        validate(expected == load(sample / "strata.json"), "Inconsistent project assignment.")

    def stage(self, *, later=None, workers=2):
        with patch.object(next_trial, "ARMS", ARMS):
            return stage_limited.stage(self, later=later, workers=workers)

    def decisions(self):
        with patch.object(next_trial, "ARMS", ARMS):
            return super().decisions()

    def plan(self):
        with patch.multiple(study, ARMS=ARMS, predict=predict):
            study.Study.plan(self)


def audit(folder):
    with patch.multiple(next_trial, policy=policy, summary=summary):
        stage_limited.verify(folder, GROUP)
    return load(folder / "summary.json")


def export(trial):
    with patch.object(next_trial, "summary", summary):
        next_trial.export(trial)
    return audit(trial.out / "public")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "stage",
        choices=(
            "freeze",
            "base",
            "plan",
            "blind",
            "review",
            "target",
            "run",
            "verify",
            "export",
            "audit",
        ),
    )
    p.add_argument("--sample", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--lock", type=Path)
    p.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=2)
    args = p.parse_args(argv)
    if args.stage == "audit":
        scores = audit(args.out or HERE / GROUP)
        print("Audited", scores["reports"], "reports.")
        return
    if not args.lock:
        p.error("Supply --lock.")
    if args.stage == "freeze":
        record = freeze(args.lock)
        print(record["sealed_at"], digest(args.lock))
        return
    if not args.sample or not args.out:
        p.error("Supply --sample and --out.")
    trial = Study(args.sample, args.out, args.lock)
    if args.stage in ("base", "target"):
        later = measurement.references(trial) if args.stage == "target" else None
        trial.stage(later=later, workers=args.workers)
    elif args.stage == "plan":
        trial.plan()
    elif args.stage == "blind":
        print(len(trial.blind()), "distinct proposals.")
    elif args.stage == "review":
        print(len(trial.review()), "judgments sealed.")
    elif args.stage in ("run", "verify"):
        measurement.measure(trial, execute=args.stage == "run")
    else:
        print("Wrote", export(trial)["reports"], "paired results.")


if __name__ == "__main__":
    main()
