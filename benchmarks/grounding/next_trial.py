"""Run the four-arm evidence trial or audit its portable, text-free results."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from importlib import import_module
import json
from pathlib import Path
import re
from unittest.mock import patch

from . import measurement, study
from .next_outcomes import ARMS, summary
from .outcomes import validate
from .study import HERE, ROOT, digest, load, sampling
from .study import policy as previous_policy
from .study import predict as previous_predict

PRECOMMIT = "b22795ea5b592ceab33dfc9c8c04a682e0f31352fa97ebf2b76474f8063f28f5"
REPLICATION = "86c4f39a32cba8cf0a5a1e07d7c0fb4c422b43ec03796b84be568e91ef931b24"
I_SAMPLE = "531e524a17201baedcf64e59270420dc94f0aa9d8919fcda4e668e7e0b40789d"
SOURCES = (
    "benchmarks/followup/G/plan.json",
    "benchmarks/grounding/H/planner.json",
    "docs/evidence-trial-plan.md",
    "docs/evidence-replication.md",
    "workbench/report_inputs.py",
    "workbench/answer_evidence.py",
    "workbench/reading_worker.py",
    "workbench/evidence_planner.py",
    "benchmarks/grounding/next_trial.py",
    "benchmarks/grounding/next_outcomes.py",
)
STAGES = ("decisions", "blinding", "reviews", "runs")
PUBLIC = ("cases.json", "records.json", "summary.json")


def policy():
    baseline = previous_policy()
    validate(baseline == load(HERE / "H/planner.json")["policy"], "The H implementation changed.")
    sources = {**baseline["sources"], **{name: digest(ROOT / name) for name in SOURCES}}
    return dict(baseline, sources=sources, arms=list(ARMS), precommit={"I": PRECOMMIT, "J": REPLICATION})


def freeze(path, group):
    with patch.object(study, "policy", policy):
        return study.freeze(path, group)


def predict(arm, snap, report, engine):
    """Route v6 through the same draft validation and clock as its predecessors."""
    validate(arm in ARMS, "Unknown arm.")
    if arm in ("repo-v4", "repo-v5"):
        pick = previous_predict(arm, snap, report, engine)
    else:
        planner = import_module("workbench.evidence_planner")
        # Use the frozen scorer's model-enabled path, passing None explicitly
        # for the fourth arm. The original v5 module remains unchanged.
        with patch.object(study, "grounded", planner):
            pick = previous_predict("repo-v5", snap, report, None if arm == "without-model" else engine)
    usage = pick["usage"]
    if type(usage) is not dict or any(
        type(usage.get(key, 0)) is not int or usage.get(key, 0) < 0
        for key in ("calls", "input_tokens", "output_tokens", "errors")
    ):
        # Preserve the raw trace, but never publish a plan with malformed accounting.
        return dict(pick, usage={}, status="invalid", plan=None)
    calls = usage.get("calls", 0)
    if pick["status"] == "ok" and (
        calls > study.tools.MAX_STEPS
        or usage.get("input_tokens", 0) > calls * 12288
        or usage.get("output_tokens", 0) > calls * study.tools.MAX_TOKENS
    ):
        pick["status"] = "step_limit"
    return pick


def _commitment(sample, group):
    expected = PRECOMMIT if group == "I" else REPLICATION
    path = sample / "precommit.json"
    validate(
        not path.is_symlink() and path.is_file() and digest(path) == expected,
        "Unexpected sampling commitment.",
    )
    pins = load(sample / "freeze.json")["sha256"]
    validate(pins.get("precommit.json", expected) == expected, "Inconsistent sampling seal.")
    if group == "I":
        validate(digest(sample / "freeze.json") == I_SAMPLE, "Unexpected sampling archive.")


class Study(study.Study):
    """Adapt only the serial planning loop, keeping the H stage seals and blind packets."""

    def __init__(self, group, sample, out, lock):
        if group in ("I", "J"):
            _commitment(sample, group)
        with patch.object(study, "policy", policy):
            super().__init__(group, sample, out, lock)
        _cohort(self.rows, group)

    def decisions(self):
        with patch.object(study, "ARMS", ARMS):
            records = super().decisions()
        validate(
            [(r["case"], r["arm"]) for r in records]
            == [(r["case"], arm) for r in self.rows for arm in ARMS],
            "A decision has the wrong case or arm.",
        )
        return records

    def plan(self):
        with patch.multiple(study, ARMS=ARMS, predict=predict):
            super().plan()


def _cohort(rows, group):
    validate(
        len(rows)
        == len({r["sha256"] for r in rows})
        == len({(r["repo"], r["number"]) for r in rows})
        > 0,
        "Empty or repeated issue.",
    )
    if group in ("I", "J"):
        validate(
            len(rows) <= 32 and max(Counter(r["repo"] for r in rows).values()) <= 2,
            "The sample exceeds the registered quota.",
        )
    for i, row in enumerate(rows, 1):
        number, repo = row["number"], row["repo"]
        validate(
            row["case"] == f"{group}{i:02}"
            and row["skip"] is False
            and type(number) is int
            and number > 0
            and re.fullmatch(sampling.SLUG, repo)
            and all(part not in (".", "..") for part in repo.split("/"))
            and row["url"].lower() == f"https://github.com/{repo}/issues/{number}"
            and re.fullmatch("[0-9a-f]{40}", row["base"])
            and re.fullmatch("[0-9a-f]{64}", row["sha256"]),
            "Invalid issue metadata.",
        )
        sampling.utc(row["created_at"])


def _public_cases(cases, group):
    _cohort(cases, group)
    keys = {"case", *measurement.KEYS}
    fields = keys | sampling.FIELDS | {"partial", "before_digest", "after_digest"}
    for row in cases:
        validate(
            set(row) == fields
            and all(re.fullmatch("[0-9a-f]{64}", row[k]) for k in ("before_digest", "after_digest"))
            and type(row["partial"]) is list
            and len(row["partial"]) == 2
            and all(type(item) is bool for item in row["partial"]),
            "Unexpected public case metadata.",
        )
    measurement.validate_links(cases, [{k: row[k] for k in keys} for row in cases])


def export(trial):
    def score(cases, records):
        _public_cases(cases, trial.group)
        return summary(cases, records)

    with patch.object(measurement, "summary", score):
        return measurement.export(trial)


def _time(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S+00:00")


def audit(folder, group=None):
    """Check only the public ledger and the pinned source tree, without model or private inputs."""
    try:
        return _audit(folder, group)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Malformed public archive.") from exc


def _audit(folder, group):
    seals = load(folder / "seals.json")
    lock = load(folder / "planner.json")
    validate(
        set(seals) == {"planner", "sample", "stages", "files"}
        and set(seals["files"]) == set(PUBLIC)
        and set(seals["stages"]) == set(STAGES)
        and re.fullmatch("[0-9a-f]{64}", seals["sample"]),
        "Incomplete public seals.",
    )
    for name in PUBLIC:
        validate(digest(folder / name) == seals["files"][name], "Published file changed.")
    validate(
        set(lock) == {"group", "sealed_at", "python", "policy"}
        and re.fullmatch("[A-Z]", lock["group"])
        and (group is None or lock["group"] == group)
        and re.fullmatch(r"\d+\.\d+\.\d+", lock["python"])
        and digest(folder / "planner.json") == seals["planner"]
        and lock["policy"] == policy(),
        "Planner or scoring changed.",
    )
    if lock["group"] == "I":
        validate(seals["sample"] == I_SAMPLE, "Different sample seal.")
    previous = _time(lock["sealed_at"])
    for stage in STAGES:
        item = seals["stages"][stage]
        validate(
            set(item) == {"at", "sha256"} and re.fullmatch("[0-9a-f]{64}", item["sha256"]),
            "Invalid stage seal.",
        )
        current = _time(item["at"])
        validate(previous <= current, "Wrong stage order.")
        previous = current
    cases = load(folder / "cases.json")
    _public_cases(cases, lock["group"])
    result = summary(cases, load(folder / "records.json"))
    validate(
        json.dumps(load(folder / "summary.json"), sort_keys=True) == json.dumps(result, sort_keys=True),
        "Incorrect summary.",
    )
    return result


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
    p.add_argument("--group", default="I")
    p.add_argument("--sample", type=Path, help="Sealed sampling archive, including private reports")
    p.add_argument("--out", type=Path, help="Private working directory or public directory for audit")
    p.add_argument("--lock", type=Path, help="Frozen planner and scoring record")
    p.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=2)
    args = p.parse_args(argv)
    if not re.fullmatch("[A-Z]", args.group):
        p.error("Choose a single uppercase group letter.")
    if args.stage == "audit":
        result = audit(args.out or HERE / args.group, args.group)
        print("Verified paired scores for", result["reports"], "reports.")
        return
    if not args.lock:
        p.error("Supply --lock.")
    if args.stage == "freeze":
        record = freeze(args.lock, args.group)
        print("Planner and scoring policy frozen", record["sealed_at"], digest(args.lock))
        return
    if not args.sample or not args.out:
        p.error("Supply --sample and --out.")
    trial = Study(args.group, args.sample, args.out, args.lock)
    if args.stage == "base":
        trial.stage(workers=args.workers)
    elif args.stage == "plan":
        trial.plan()
    elif args.stage == "blind":
        print(len(trial.blind()), "distinct proposals.")
    elif args.stage == "review":
        print(len(trial.review()), "paired judgments sealed.")
    elif args.stage == "target":
        trial.stage(later=measurement.references(trial), workers=args.workers)
    elif args.stage in ("run", "verify"):
        measurement.measure(trial, execute=args.stage == "run")
    else:
        result = export(trial)
        print("Wrote paired records for", result["reports"], "reports.")


if __name__ == "__main__":
    main()
