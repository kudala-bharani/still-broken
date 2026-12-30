"""Retest the revised reader on prior groups and one new project roster.

K, L and M have already been measured. N is an additional comparison specified
during collection, distinct from the original three-arm experiment. Only O
uses a roster and reader locked before any candidate PR or issue retrieval.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from workbench import report_pointer, report_reader
from . import (
    app_trial,
    broader_trial,
    general_trial,
    next_outcomes,
    next_trial,
    profile_trial,
    study,
    transfer_trial,
)
from .outcomes import validate
from .study import HERE, ROOT, digest, load

CURRENT = report_reader.PLANNER_VERSION
BASE, PREVIOUS, OFF = general_trial.BASE, app_trial.CURRENT, app_trial.OFF
ARMS = (BASE, CURRENT, PREVIOUS, OFF)
PRECOMMITS = {
    "K": transfer_trial.PRECOMMIT,
    "L": profile_trial.PRECOMMIT,
    "M": general_trial.PRECOMMIT,
    "N": broader_trial.PRECOMMIT,
    "O": "cc084326e2d39237c47a8046fcf3cabe99495d591c27bfb678598f87c2e62a78",
}
SOURCES = (
    *general_trial.SOURCES,
    "benchmarks/grounding/transfer_trial.py",
    "benchmarks/grounding/profile_trial.py",
    "benchmarks/grounding/broader_trial.py",
    "benchmarks/grounding/revision_trial.py",
    "docs/revision-trial-plan.md",
    "workbench/report_reader.py",
    "workbench/result_path_worker.py",
    "workbench/result_paths.py",
)


class Application:
    @staticmethod
    def investigate(snapshot, report, *, model):
        decision = report_reader.investigate(snapshot, report, model=model)
        report_pointer.attach(decision, report, engine=model, enabled=False)
        return decision


def predict(arm, snapshot, report, engine):
    validate(arm in ARMS, "Unknown reader.")
    if arm == BASE:
        return next_trial.predict(BASE, snapshot, report, engine)
    if arm == PREVIOUS:
        return app_trial.predict(PREVIOUS, snapshot, report, engine)
    with patch.object(study, "grounded", Application):
        return next_trial.predict("repo-v5", snapshot, report, engine if arm == CURRENT else None)


def quota(rows, group):
    limits = {"K": 32, "L": 32, "M": 32, "N": 32, "O": 20}
    validate(0 < len(rows) <= limits[group], "Wrong report count.")
    maximum = 1 if group in ("M", "N") else 2
    validate(max(Counter(r["repo"].casefold() for r in rows).values()) <= maximum, "Too many per project.")
    return rows


def summary(cases, records, group):
    quota(cases, group)
    validate(all(r["arm"] in ARMS for r in records), "Unknown reader.")
    # The sealed four-arm scorer reserves its middle slot for repo-v5.
    # This mapping exists in memory only, never in the exported ledgers.
    slot = "repo-v5"
    data = [dict(r, arm=slot) if r["arm"] == CURRENT else r for r in records]
    with patch.multiple(next_outcomes, ARMS=(BASE, slot, PREVIOUS, OFF), CHALLENGER=slot):
        result = next_outcomes.summary(cases, data)
    result["arms"] = {CURRENT if k == slot else k: v for k, v in result["arms"].items()}
    return result


def policy(group):
    validate(group in PRECOMMITS, "Unregistered sample.")
    prior = app_trial.policy()
    prior.pop("reuse")
    sources = {**prior["sources"], **{k: digest(ROOT / k) for k in SOURCES}}
    return dict(
        prior, arms=list(ARMS), editor=CURRENT, precommit={group: PRECOMMITS[group]}, sources=sources
    )


def destination(group):
    return HERE / group if group == "O" else HERE / "revised" / group


@contextmanager
def using(group):
    # The command-line runner and its worker pool process one study at a time.
    # Restore all module-level bindings immediately after this invocation.
    with patch.multiple(
        general_trial,
        GROUP=group,
        PRECOMMIT=PRECOMMITS[group],
        ARMS=ARMS,
        quota=lambda rows: quota(rows, group),
        summary=lambda cases, records: summary(cases, records, group),
        policy=lambda: policy(group),
        predict=predict,
    ):
        yield


def audit(folder, group):
    with using(group):
        result = general_trial.audit(folder)
    if group != "O":
        initial = HERE / group
        validate(
            load(folder / "cases.json") == load(initial / "cases.json")
            and load(folder / "seals.json")["sample"] == load(initial / "seals.json")["sample"],
            "Changed issue, source revision or checkout between trials.",
        )
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, add_help=False)
    p.add_argument("--group", choices=tuple(PRECOMMITS), required=True)
    args, rest = p.parse_known_args(argv)
    group = args.group
    if "audit" in rest:
        audit_parser = argparse.ArgumentParser()
        audit_parser.add_argument("stage", choices=("audit",))
        audit_parser.add_argument("--out", type=Path, default=destination(group))
        for key in ("sample", "lock"):
            audit_parser.add_argument("--" + key)
        parsed = audit_parser.parse_args(rest)
        result = audit(parsed.out, group)
        print("Audited", result["reports"], "reports.")
        return
    with using(group):
        general_trial.main(rest)


if __name__ == "__main__":
    main()
