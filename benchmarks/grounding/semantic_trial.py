"""Supplementary v7 trial. The primary four-arm run is always read-only."""

from __future__ import annotations

import argparse
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from . import measurement, next_outcomes, next_trial, stage_limited, study
from .next_trial import policy as primary_policy
from .outcomes import validate
from .study import ROOT, digest, load, write

BASE = "repo-v6"
NEW = "repo-v7"
OFF = "without-model"
ARMS = (BASE, NEW, OFF)
SOURCES = (
    "docs/semantic-trial-plan.md",
    "benchmarks/grounding/stage_limited.py",
    "benchmarks/grounding/semantic_trial.py",
    "workbench/semantic_planner.py",
    "workbench/semantic_worker.py",
    "workbench/semantic_evidence.py",
)


def policy():
    baseline = primary_policy()
    sources = {**baseline["sources"], **{name: digest(ROOT / name) for name in SOURCES}}
    return dict(baseline, arms=list(ARMS), sources=sources, reuse=BASE)


def freeze(path, group):
    with patch.object(study, "policy", policy):
        return study.freeze(path, group)


def summary(cases, records):
    """Use the exact three-way scorer. H names its middle arm v5 internally."""
    validate(all(r["arm"] in ARMS for r in records), "Unknown supplemental arm.")
    adapter = "repo-v5"
    rows = [dict(r, arm=adapter) if r["arm"] == NEW else r for r in records]
    with patch.multiple(next_outcomes, ARMS=(BASE, adapter, OFF), CHALLENGER=adapter):
        result = next_outcomes.summary(cases, rows)
    result["arms"] = {NEW if arm == adapter else arm: metrics for arm, metrics in result["arms"].items()}
    return result


def predict(arm, snap, report, engine):
    validate(arm in (NEW, OFF), "Never regenerate the reference decision.")
    planner = import_module("workbench.semantic_planner")
    # Use the model-enabled branch of the frozen validator with an explicit
    # engine choice, including the same elapsed-time and accounting checks.
    with patch.object(study, "grounded", planner):
        return next_trial.predict("repo-v5", snap, report, engine if arm == NEW else None)


def _primary_archive(reference):
    """Check completion using seals only. Never pass primary outcomes into planning."""
    public = reference / "public"
    validate((public / "seals.json").is_file(), "Complete and export the primary trial first.")
    seals = load(public / "seals.json")
    validate(
        seals["planner"] == load(reference / "inputs.json")["lock"] == digest(public / "planner.json")
        and all(
            seals["stages"][stage]["sha256"] == digest(reference / f"{stage}.json")
            for stage in next_trial.STAGES
        )
        and all((public / name).is_file() for name in next_trial.PUBLIC),
        "The primary public archive does not describe this run.",
    )
    return public


class Study(next_trial.Study):
    def __init__(self, group, sample, out, lock, reference):
        self.reference = reference.resolve()
        for folder in (self.reference, sample.resolve()):
            validate(
                not out.resolve().is_relative_to(folder) and not folder.is_relative_to(out.resolve()),
                "Use a separate supplemental directory.",
            )
        validate(
            all(not (out / name).is_symlink() for name in ("decisions", "measurements", "public")),
            "Unexpected supplemental directory link.",
        )
        if group == "I":
            _primary_archive(self.reference)
        if group == "J" and (self.reference / "runs.json").exists():
            validate(
                (out / "reviews.json").is_file()
                and load(out / "reviews.json")["sealed_at"]
                <= load(self.reference / "runs.json")["sealed_at"],
                "The independent supplement must be reviewed before the primary run.",
            )
        with patch.object(next_trial, "policy", policy):
            super().__init__(group, sample, out, lock)
        primary = self._sealed("decisions", "inputs.json")
        validate(
            primary["rows"] == self.rows and primary["sample"] == digest(sample / "freeze.json"),
            "These are not the same reports and first parents.",
        )
        self.index = self._sealed("decisions", "base-index.json")
        validate(set(self.index) == {r["case"] for r in self.rows}, "Wrong first-parent index.")
        write(out / "base-index.json", self.index)

    def _sealed(self, stage, name):
        """Never follow an untrusted filename from a primary seal."""
        path = self.reference / name
        seal = self.reference / f"{stage}.json"
        pins = load(seal)["sha256"]
        validate(
            name in pins and not path.is_symlink() and digest(path) == pins[name],
            "Reference evidence changed or was not sealed.",
        )
        write(self.out / f"reference-{stage}.json", {"sha256": digest(seal)})
        return load(path)

    def _commit(self, name, paths, previous):
        if name in ("decisions", "reviews", "runs"):
            previous = [*previous, self.out / f"reference-{name}.json"]
        super()._commit(name, paths, previous)

    def location(self, root, repo, sha):
        return super().location(self.reference, repo, sha)

    def stage(self, **kwargs):
        raise ValueError("The supplement can only use indexed reference snapshots.")

    def _baseline(self, key):
        name = f"decisions/{key}-{BASE}.json"
        row = self._sealed("decisions", name)
        info = self.index[key]
        absent = info["snapshot"] == stage_limited.ABSENT
        validate(
            (row["case"], row["arm"]) == (key, BASE)
            and absent == (row["status"] == "source_error") == bool(info.get("unavailable")),
            "Wrong reference decision or source status.",
        )
        if absent:
            validate(
                info["unavailable"] in stage_limited.LIMITS.values()
                and info["stats"]["truncated"]
                and row["issue"] == info["unavailable"]
                and row["ms"] == 0
                and row["usage"] == {}
                and row["plan"] is row["trace"] is None,
                "Invalid source-limit decision.",
            )
        return row

    def plan(self):
        reports = self.reports()
        engine = None
        try:
            for n, row in enumerate(self.rows):
                key = row["case"]
                original = self._baseline(key)
                write(self.decision(key, BASE), original)
                if original["status"] == "source_error":
                    for arm in (NEW, OFF):
                        write(self.decision(key, arm), dict(original, arm=arm))
                    continue
                # Alternate only the two new arms. The original time and
                # token accounting belong to the original invocation.
                order = (NEW, OFF) if n % 2 == 0 else (OFF, NEW)
                todo = [arm for arm in order if not self.decision(key, arm).exists()]
                if not todo:
                    continue
                if engine is None:
                    validate(study.model.installed(), "The pinned local model must be installed.")
                    engine = study.model.LocalModel()
                snap = self.snapshot(row)
                for arm in todo:
                    pick = predict(arm, snap, reports[key], engine)
                    write(self.decision(key, arm), dict(case=key, arm=arm, **pick))
                    print(key, arm, pick["status"], pick["ms"], flush=True)
        finally:
            if engine is not None:
                engine.close()
        self.decisions()

    def decisions(self):
        for row in self.rows:
            key = row["case"]
            original = self._baseline(key)
            validate(
                digest(self.decision(key, BASE))
                == digest(self.reference / "decisions" / f"{key}-{BASE}.json"),
                "Changed v6 decision.",
            )
            for arm in (NEW, OFF):
                decision = load(self.decision(key, arm))
                validate(
                    decision == dict(original, arm=arm)
                    if original["status"] == "source_error"
                    else decision["status"] != "source_error",
                    "Inconsistent source error.",
                )
        with patch.object(next_trial, "ARMS", ARMS):
            return super().decisions()

    def review(self):
        validate((self.out / "blinding.json").is_file(), "Seal the neutral packet first.")
        packets = {p["id"]: p for p in self.blind()}
        self._sealed("blinding", "decisions.json")
        reference = {p["id"]: p for p in self._sealed("blinding", "blind.json")}
        self._sealed("reviews", "blinding.json")
        shared = packets.keys() & reference.keys()
        validate(all(packets[k] == reference[k] for k in shared), "Conflicting blind packets.")
        # Accept either a split file or the full blinded union. Apply the H
        # reviewer checks to this study's rows and seal the actual input files.
        split = {}
        for reviewer in (1, 2):
            name = f"review-{reviewer}.json"
            existing = {r["id"]: r for r in self._sealed("reviews", name)}
            items = load(self.out / name)
            votes = {r["id"]: r for r in items}
            validate(
                len(items) == len(votes)
                and set(votes) in (set(packets), set(packets) | set(reference))
                and set(existing) == set(reference),
                "Missing or duplicate vote.",
            )
            validate(
                all(
                    votes[k][field] == existing[k][field]
                    for k in votes.keys() & existing.keys()
                    for field in ("operation", "expectation")
                ),
                "Shared proposal received different judgments.",
            )
            split[self.out / name] = [votes[k] for k in packets]
        with patch.object(study, "load", lambda p: split[p] if p in split else load(p)):
            return super().review()

    def measure(self, *, execute=False):
        validate((self.out / "reviews.json").is_file(), "Seal both reviews before measurement.")
        self.review()
        self._sealed("runs", "reviews.json")
        target = self._sealed("runs", "target-index.json")
        write(self.out / "target-index.json", target)
        shared = {p["id"] for p in self._sealed("blinding", "blind.json")}
        for packet in self.blind():
            token = packet["id"]
            if token in shared:
                # Only matching sealed measurements are reused, including
                # those originally proposed by v4, v5 or the non-model arm.
                name = f"measurements/{token}.json"
                write(self.out / name, self._sealed("runs", name))
        measurement.measure(self, execute=execute)


def _public(reference):
    return (
        reference
        if (reference / "planner.json").is_file() and (reference / "records.json").is_file()
        else reference / "public"
    )


def _compare(cases, records, result, reference):
    validate(cases == load(reference / "cases.json"), "Different issues, revisions or source snapshots.")
    original = load(reference / "records.json")
    validate(
        [r for r in records if r["arm"] == BASE] == [r for r in original if r["arm"] == BASE]
        and result["arms"][BASE] == load(reference / "summary.json")["arms"][BASE],
        "The supplemental v6 baseline differs from the primary trial.",
    )
    shared = {r["proposal"]: r for r in original if r["proposal"]}
    for row in records:
        if previous := shared.get(row["proposal"]):
            validate(
                all(
                    row[k] == previous[k]
                    for k in (
                        "case",
                        "votes",
                        "scope",
                        "stable",
                        "matches",
                        "verdict",
                        "replay",
                        "verified",
                        "artifact",
                        "receipt",
                    )
                ),
                "A primary proposal received different evidence.",
            )


def audit(folder, reference, group=None):
    reference = _public(reference)
    group = group or load(folder / "planner.json")["group"]
    stage_limited.verify(reference, group)
    with patch.multiple(next_trial, policy=policy, summary=summary):
        stage_limited.verify(folder, group)
    original = load(reference / "seals.json")
    extra = load(folder / "seals.json")
    lock = load(folder / "planner.json")
    validate(
        original["sample"] == extra["sample"]
        and lock["python"] == load(reference / "planner.json")["python"],
        "Different sampling archive or Python version.",
    )
    if group == "J":
        stages = [original["stages"], extra["stages"]]
        validate(
            lock["sealed_at"] <= original["stages"]["decisions"]["at"]
            and max(s["decisions"]["at"] for s in stages) <= min(s["reviews"]["at"] for s in stages)
            and max(s["reviews"]["at"] for s in stages) <= min(s["runs"]["at"] for s in stages),
            "The independent supplemental trial was not sealed in time.",
        )
    result = load(folder / "summary.json")
    _compare(load(folder / "cases.json"), load(folder / "records.json"), result, reference)
    return result


def export(trial):
    reference = _primary_archive(trial.reference)
    stage_limited.verify(reference, trial.group)

    def checked(cases, records):
        result = summary(cases, records)
        _compare(cases, records, result, reference)
        return result

    with patch.object(next_trial, "summary", checked):
        next_trial.export(trial)
    return audit(trial.out / "public", reference, trial.group)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage", choices=("freeze", "plan", "blind", "review", "run", "verify", "export", "audit")
    )
    parser.add_argument("--group", choices=("I", "J"), required=True)
    parser.add_argument("--sample", type=Path, help="The same sealed sampling archive")
    parser.add_argument(
        "--out", type=Path, help="Separate supplemental run or its public folder for audit"
    )
    parser.add_argument("--reference", type=Path, help="Primary run, or primary public folder for audit")
    parser.add_argument("--lock", type=Path, help="Supplemental planner and scoring lock")
    args = parser.parse_args(argv)
    if args.stage != "audit" and not args.lock:
        parser.error("Supply --lock.")
    if args.stage == "freeze":
        record = freeze(args.lock, args.group)
        print("Supplement frozen", record["sealed_at"], digest(args.lock))
        return
    if not args.reference or not args.out:
        parser.error("Supply --reference and --out.")
    if args.stage == "audit":
        result = audit(args.out, args.reference, args.group)
        print("Verified supplemental scores for", result["reports"], "reports.")
        return
    if not args.sample:
        parser.error("Supply --sample.")
    trial = Study(args.group, args.sample, args.out, args.lock, args.reference)
    if args.stage == "plan":
        trial.plan()
    elif args.stage == "blind":
        print(len(trial.blind()), "distinct proposals.")
    elif args.stage == "review":
        print(len(trial.review()), "paired judgments sealed.")
    elif args.stage in ("run", "verify"):
        trial.measure(execute=args.stage == "run")
    else:
        print("Wrote supplemental scores for", export(trial)["reports"], "reports.")


if __name__ == "__main__":
    main()
