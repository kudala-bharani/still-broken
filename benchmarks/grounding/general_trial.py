"""Broader sample: confirmed public Python fixes, without a report-format screen."""

from __future__ import annotations

import argparse
from pathlib import Path
from unittest.mock import patch

from . import app_trial, measurement, next_trial, semantic_trial, stage_limited, study
from .outcomes import validate
from .study import ROOT, HERE, digest, load

GROUP = "M"
PRECOMMIT = "caa133bf17bf3177eba34444b7a8b98c8b931dc1623bc64a3a34143d41e217ee"
BASE = "repo-v4"
CURRENT = app_trial.CURRENT
ARMS = (BASE, CURRENT, app_trial.OFF)
SOURCES = ("docs/general-trial-plan.md", "benchmarks/grounding/general_trial.py")


def policy():
    original = app_trial.policy()
    original.pop("reuse")
    sources = {**original["sources"], **{k: digest(ROOT / k) for k in SOURCES}}
    return dict(original, sources=sources, arms=list(ARMS), precommit={GROUP: PRECOMMIT})


def freeze(path):
    with patch.object(study, "policy", policy):
        return study.freeze(path, GROUP)


def quota(rows):
    validate(
        0 < len(rows) == len({r["repo"].lower() for r in rows}) <= 32, "Choose one report per project."
    )
    return rows


def predict(arm, snapshot, report, engine):
    validate(arm in ARMS, "Unexpected arm.")
    if arm == BASE:
        return next_trial.predict(BASE, snapshot, report, engine)
    return app_trial.predict(arm, snapshot, report, engine)


def summary(cases, records):
    quota(cases)
    with patch.multiple(semantic_trial, BASE=BASE, NEW=CURRENT, ARMS=ARMS):
        return semantic_trial.summary(cases, records)


class Trial(next_trial.Study):
    def __init__(self, sample, out, lock):
        pre = sample / "precommit.json"
        validate(
            pre.is_file()
            and not pre.is_symlink()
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
    return load(folder / "summary.json")


def export(trial):
    with patch.object(next_trial, "summary", summary):
        return next_trial.export(trial)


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
    for key in ("sample", "out", "lock"):
        p.add_argument("--" + key, type=Path)
    p.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=2)
    a = p.parse_args(argv)
    if a.stage == "audit":
        print("Audited", audit(a.out or HERE / GROUP)["reports"], "reports.")
        return
    if not a.lock:
        p.error("Supply --lock.")
    if a.stage == "freeze":
        print(freeze(a.lock)["sealed_at"], digest(a.lock))
        return
    if not a.sample or not a.out:
        p.error("Supply --sample and --out.")
    trial = Trial(a.sample, a.out, a.lock)
    if a.stage in ("base", "target"):
        later = measurement.references(trial) if a.stage == "target" else None
        trial.stage(later=later, workers=a.workers)
    elif a.stage == "plan":
        trial.plan()
    elif a.stage == "blind":
        print(len(trial.blind()), "proposals.")
    elif a.stage == "review":
        print(len(trial.review()), "reviews.")
    elif a.stage in ("run", "verify"):
        measurement.measure(trial, execute=a.stage == "run")
    else:
        print("Checked", export(trial)["reports"], "reports.")


if __name__ == "__main__":
    main()
