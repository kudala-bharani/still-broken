"""Issue-first transfer test. Standalone stages reuse the sealed study's validator and budget."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from . import measurement, next_outcomes, next_trial, semantic_trial, stage_limited, study
from .outcomes import validate
from .study import ROOT, HERE, load, digest

GROUP = "K"
PRECOMMIT = "28101582d1e771b425aa4d38c529505bd2ff264ae3eb28df454f9b52306a7583"
ARMS = ("repo-v4", "repo-v6", "repo-v7", "without-model")
SOURCES = ("docs/transfer-trial-plan.md", "benchmarks/grounding/transfer_trial.py")


def policy():
    original = semantic_trial.policy()
    sources = {**original["sources"], **{key: digest(ROOT / key) for key in SOURCES}}
    original.pop("reuse")
    return dict(original, sources=sources, arms=list(ARMS), precommit={GROUP: PRECOMMIT})


def freeze(path):
    with patch.object(study, "policy", policy):
        return study.freeze(path, GROUP)


def predict(arm, snapshot, report, engine):
    validate(arm in ARMS, "Unknown transfer arm.")
    if arm in (semantic_trial.NEW, semantic_trial.OFF):
        return semantic_trial.predict(arm, snapshot, report, engine)
    return next_trial.predict(arm, snapshot, report, engine)


def summary(cases, records):
    # The original scoring function requires the challenger in its v5 slot.
    # Only the in-memory arm key changes. Every public record retains its name.
    validate(all(r["arm"] in ARMS for r in records), "Unknown arm.")
    slot = "repo-v5"
    rename = {semantic_trial.NEW: slot}
    rows = [dict(r, arm=rename.get(r["arm"], r["arm"])) for r in records]
    names = tuple(rename.get(a, a) for a in ARMS)
    with patch.multiple(next_outcomes, ARMS=names, CHALLENGER=slot):
        result = next_outcomes.summary(cases, rows)
    result["arms"] = {
        semantic_trial.NEW if arm == slot else arm: metrics for arm, metrics in result["arms"].items()
    }
    return result


def quota(rows):
    validate(
        0 < len(rows) <= 32 and max(Counter(r["repo"] for r in rows).values()) <= 2,
        "The sample exceeds the registered quota.",
    )
    return rows


class Transfer(next_trial.Study):
    def __init__(self, sample, out, lock):
        pre = sample / "precommit.json"
        validate(
            not pre.is_symlink()
            and pre.is_file()
            and digest(pre) == PRECOMMIT
            and load(sample / "freeze.json")["sha256"]["precommit.json"] == PRECOMMIT,
            "Unexpected sampling commitment.",
        )
        with patch.object(next_trial, "policy", policy):
            super().__init__(GROUP, sample, out, lock)
        quota(self.rows)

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
    quota(load(folder / "cases.json"))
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
    trial = Transfer(args.sample, args.out, args.lock)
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
