"""Fresh paired comparison of the shipping editor and its model-off control.

This uses the original stage ordering, prediction validation, blind ballots and
execution harness. Only the planner and the immediate reference arm change.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from unittest.mock import patch

from workbench import editor, report_pointer
from . import claim_trial, editor_trial, next_trial, semantic_trial, stage_limited, study
from .outcomes import validate
from .study import HERE, ROOT, digest, load

BASE = claim_trial.NEW
CURRENT = editor.PLANNER_VERSION
OFF = claim_trial.OFF
ARMS = (BASE, CURRENT, OFF)
SAMPLES = ("K", "L")
SOURCES = (
    "workbench/editor.py",
    "workbench/result_citations.py",
    "benchmarks/grounding/app_trial.py",
    "docs/app-trial-plan.md",
)


def policy():
    prior = editor_trial.policy()
    return dict(
        prior,
        arms=list(ARMS),
        reuse=BASE,
        editor=CURRENT,
        sources={**prior["sources"], **{key: digest(ROOT / key) for key in SOURCES}},
    )


def freeze(path, group):
    validate(group in SAMPLES, "Only prospectively selected samples are eligible.")
    with patch.object(study, "policy", policy):
        return study.freeze(path, group)


class Application:
    """Default reader plus the editor's independent conflict check."""

    @staticmethod
    def investigate(snapshot, report, *, model):
        decision = editor.investigate(snapshot, report, model=model)
        report_pointer.attach(decision, report, engine=model, enabled=False)
        return decision


def predict(arm, snap, report, engine):
    validate(arm in (CURRENT, OFF), "Never regenerate a stored baseline.")
    with patch.object(study, "grounded", Application):
        return next_trial.predict("repo-v5", snap, report, engine if arm == CURRENT else None)


def _method():
    return patch.multiple(semantic_trial, BASE=BASE, NEW=CURRENT, ARMS=ARMS, predict=predict)


def summary(cases, records):
    with _method():
        return semantic_trial.summary(cases, records)


class Study(claim_trial.Study):
    def __init__(self, group, sample, out, lock, reference, trees):
        validate(group in SAMPLES, "Choose a registered sample.")
        pinned = policy()
        with patch.object(claim_trial, "policy", return_value=pinned):
            super().__init__(group, sample, out, lock, reference, trees)

    def plan(self):
        with _method():
            semantic_trial.Study.plan(self)

    def decisions(self):
        with _method():
            return semantic_trial.Study.decisions(self)


def original(group):
    ref = HERE / "claims" / group
    claim_trial.audit(ref, group)
    return ref


def audit(folder, group):
    validate(group in SAMPLES, "Unknown sample.")
    ref = original(group)
    with patch.multiple(next_trial, policy=policy, summary=summary):
        stage_limited.verify(folder, group)
    claim_trial.check_order(folder, ref)
    claim_trial.check_order(folder, HERE / group)
    if group == "K":
        claim_trial.check_order(folder, HERE / "paired/K")
    result = load(folder / "summary.json")
    with _method():
        semantic_trial._compare(load(folder / "cases.json"), load(folder / "records.json"), result, ref)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "stage", choices=("freeze", "plan", "blind", "review", "run", "verify", "export", "audit")
    )
    p.add_argument("--group", choices=SAMPLES, required=True)
    for key in ("sample", "out", "lock", "reference", "trees"):
        p.add_argument("--" + key, type=Path)
    options = p.parse_args()
    group = options.group
    step = options.stage
    if step == "audit":
        print("Checked", audit(options.out or HERE / "app" / group, group)["reports"], "reports.")
        return
    if not options.lock:
        p.error("Supply --lock.")
    if step == "freeze":
        print(freeze(options.lock, group)["sealed_at"], digest(options.lock))
        return
    if not all((options.sample, options.out, options.reference, options.trees)):
        p.error("Supply --sample, --out, --reference and --trees.")
    trial = Study(group, options.sample, options.out, options.lock, options.reference, options.trees)
    if step == "plan":
        trial.plan()
    elif step == "blind":
        print(len(trial.blind()), "proposals.")
    elif step == "review":
        print(len(trial.review()), "judgments.")
    elif step in ("run", "verify"):
        trial.measure(execute=step == "run")
    else:
        with patch.object(next_trial, "summary", summary):
            next_trial.export(trial)
        print("Checked", audit(trial.out / "public", group)["reports"], "reports.")


if __name__ == "__main__":
    main()
