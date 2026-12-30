"""Pair the frozen v7 decision with v8 and v8 without inference on G–K."""

from __future__ import annotations

import argparse
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from . import measurement, next_trial, semantic_trial, stage_limited, study, transfer_trial
from .outcomes import validate
from .study import ROOT, digest, load, write

BASE = "repo-v7"
NEW = "repo-v8"
OFF = "without-model"
ARMS = (BASE, NEW, OFF)
GROUPS = ("G", "H", "I", "J", transfer_trial.GROUP)
SOURCES = (
    "docs/paired-trial-plan.md",
    "benchmarks/grounding/paired_trial.py",
    "workbench/paired_planner.py",
    "workbench/paired_worker.py",
    "workbench/paired_evidence.py",
    "workbench/paired_language.py",
)


def policy():
    baseline = transfer_trial.policy()
    sources = {**baseline["sources"], **{name: digest(ROOT / name) for name in SOURCES}}
    commits = {"I": next_trial.PRECOMMIT, "J": next_trial.REPLICATION, **baseline["precommit"]}
    return dict(baseline, arms=list(ARMS), sources=sources, reuse=BASE, precommit=commits)


def freeze(path, group):
    validate(group in GROUPS, "Unknown paired group.")
    with patch.object(study, "policy", policy):
        return study.freeze(path, group)


def summary(cases, records):
    # Preserve the three-way scorer, including strict success and both paired tests.
    with patch.multiple(semantic_trial, BASE=BASE, NEW=NEW, ARMS=ARMS):
        return semantic_trial.summary(cases, records)


def predict(arm, snap, report, engine):
    validate(arm in (NEW, OFF), "Never regenerate the reference decision.")
    planner = import_module("workbench.paired_planner")
    validate(planner.PLANNER_VERSION == NEW, "Wrong paired planner.")
    with patch.object(study, "grounded", planner):
        return next_trial.predict("repo-v5", snap, report, engine if arm == NEW else None)


def _group(group, origin):
    validate(group in GROUPS, "Unknown paired group.")
    validate((group == "K") == (origin is None), "G–J require --origin. K uses only its reference.")


def _before_targets(reference, out):
    if any(
        (root / "target-index.json").exists()
        or (root / "runs.json").exists()
        or any((root / "measurements").glob("*.json"))
        for root in (reference, out)
    ):
        validate(
            all((root / "reviews.json").is_file() for root in (reference, out)),
            "Seal both K reviews before staging targets or running either study.",
        )


def _ordered(lock, original, extra):
    """Compare UTC stage times across both studies, including ties within a second."""
    stages = (original, extra)
    validate(
        lock["sealed_at"] <= original["decisions"] <= extra["decisions"]
        and max(s["blinding"] for s in stages) <= min(s["reviews"] for s in stages)
        and max(s["reviews"] for s in stages) <= min(s["runs"] for s in stages if "runs" in s),
        "K planning and reviews were not sealed in time.",
    )


def _stage_times(root):
    return {
        stage: load(root / f"{stage}.json")["sealed_at"]
        for stage in next_trial.STAGES
        if stage != "runs" or (root / "runs.json").is_file()
    }


class Study(semantic_trial.Study):
    def __init__(self, group, sample, out, lock, reference, origin=None):
        _group(group, origin)
        self.reference = reference.resolve()
        self.origin = origin.resolve() if origin else None
        self.priors = {"origin": self.origin} if origin else {}
        self.priors["reference"] = self.reference
        for folder in (*self.priors.values(), sample.resolve()):
            validate(
                not out.resolve().is_relative_to(folder) and not folder.is_relative_to(out.resolve()),
                "Use a separate supplemental directory.",
            )
        validate(
            all(not (out / name).is_symlink() for name in ("decisions", "measurements", "public")),
            "Unexpected supplemental directory link.",
        )
        if group == "K":
            _before_targets(self.reference, out)
            pre = sample / "precommit.json"
            validate(
                not pre.is_symlink()
                and pre.is_file()
                and digest(pre) == transfer_trial.PRECOMMIT
                and load(sample / "freeze.json")["sha256"]["precommit.json"] == transfer_trial.PRECOMMIT,
                "Unexpected sampling commitment.",
            )
            validate(
                load(lock)["sealed_at"] <= load(self.reference / "decisions.json")["sealed_at"],
                "Freeze the K supplement before primary decisions.",
            )
        else:
            # J was an independent trial for v7. It is development data for v8.
            semantic_trial.audit(
                semantic_trial._primary_archive(self.reference),
                semantic_trial._primary_archive(self.origin),
                group,
            )
        with patch.object(next_trial, "policy", policy):
            next_trial.Study.__init__(self, group, sample, out, lock)
        if group == "K":
            transfer_trial.quota(self.rows)
        for prior in self.priors:
            inputs = self._sealed("decisions", "inputs.json", prior)
            validate(
                inputs["rows"] == self.rows and inputs["sample"] == digest(sample / "freeze.json"),
                "These are not the same reports and first parents.",
            )
            self.index = self._sealed("decisions", "base-index.json", prior)
            validate(set(self.index) == {r["case"] for r in self.rows}, "Wrong first-parent index.")
            write(out / "base-index.json", self.index)

    def _sealed(self, stage, name, prior="reference"):
        root = self.priors[prior]
        path = root / name
        seal = root / f"{stage}.json"
        pins = load(seal)["sha256"]
        validate(
            name in pins
            and not path.parent.is_symlink()
            and not path.is_symlink()
            and digest(path) == pins[name],
            "Reference evidence changed or was not sealed.",
        )
        write(self.out / f"{prior}-{stage}.json", {"sha256": digest(seal)})
        return load(path)

    def _commit(self, name, paths, previous):
        if name == "reviews" and self.group == "K":
            _before_targets(self.reference, self.out)
        if self.origin and name in ("decisions", "reviews", "runs"):
            previous = [*previous, self.out / f"origin-{name}.json"]
        super()._commit(name, paths, previous)

    def location(self, root, repo, sha):
        return study.Study.location(self, self.origin or self.reference, repo, sha)

    def _baseline(self, key):
        with patch.object(semantic_trial, "BASE", BASE):
            return super()._baseline(key)

    def plan(self):
        # Alternate only the two new arms, preserving the reference bytes and costs.
        if self.group == "K":
            _before_targets(self.reference, self.out)
        with patch.multiple(semantic_trial, BASE=BASE, NEW=NEW, ARMS=ARMS, predict=predict):
            super().plan()

    def decisions(self):
        for row in self.rows:
            key = row["case"]
            original = self._baseline(key)
            validate(
                digest(self.decision(key, BASE))
                == digest(self.reference / "decisions" / f"{key}-{BASE}.json"),
                "Changed v7 decision.",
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
            return next_trial.Study.decisions(self)

    def review(self):
        validate((self.out / "blinding.json").is_file(), "Seal the neutral packet first.")
        if self.group == "K":
            _before_targets(self.reference, self.out)
            validate(
                (self.reference / "reviews.json").is_file()
                and load(self.out / "blinding.json")["sealed_at"]
                <= load(self.reference / "reviews.json")["sealed_at"],
                "Blind both K packets before sealing primary reviews.",
            )
        packets = {p["id"]: p for p in self.blind()}
        prior_packets = {}
        previous = {"review-1.json": {}, "review-2.json": {}}
        for prior in self.priors:
            self._sealed("blinding", "decisions.json", prior)
            items = self._sealed("blinding", "blind.json", prior)
            self._sealed("reviews", "blinding.json", prior)
            for item in items:
                key = item["id"]
                validate(
                    prior_packets.setdefault(key, item) == item == packets.get(key, item),
                    "Conflicting blind packets.",
                )
            # The older v7 run may have sealed the full union of its two studies.
            for name, known in previous.items():
                rows = self._sealed("reviews", name, prior)
                votes = {r["id"]: r for r in rows}
                validate(
                    len(votes) == len(rows)
                    and set(votes) in ({p["id"] for p in items}, set(prior_packets)),
                    "Missing or duplicate reference vote.",
                )
                _same_votes(known, votes)
                known.update(votes)

        split = {}
        for name, known in previous.items():
            items = load(self.out / name)
            votes = {r["id"]: r for r in items}
            allowed = [set(packets), set(packets) | set(prior_packets)]
            if self.origin:
                # Known development packets can use their sealed votes. K always
                # needs the two new review files covering its entire packet.
                allowed.append(set(packets) - set(prior_packets))
            validate(len(items) == len(votes) and set(votes) in allowed, "Missing or duplicate vote.")
            _same_votes(known, votes)
            merged = {**known, **votes}
            split[self.out / name] = [merged[k] for k in packets]
        with patch.object(study, "load", lambda p: split[p] if p in split else load(p)):
            return study.Study.review(self)

    def measure(self, *, execute=False):
        validate((self.out / "reviews.json").is_file(), "Seal both reviews before measurement.")
        self.review()
        validate((self.reference / "runs.json").is_file(), "Seal the reference measurements first.")
        if self.group == "K":
            _ordered(self.seal, _stage_times(self.reference), _stage_times(self.out))
        packets = self.blind()
        for prior in self.priors:
            self._sealed("runs", "reviews.json", prior)
            write(self.out / "target-index.json", self._sealed("runs", "target-index.json", prior))
            shared = {p["id"] for p in self._sealed("blinding", "blind.json", prior)}
            for packet in packets:
                if packet["id"] in shared:
                    name = f"measurements/{packet['id']}.json"
                    write(self.out / name, self._sealed("runs", name, prior))
        measurement.measure(self, execute=execute)


def _same_votes(existing, votes):
    validate(
        all(
            votes[k][field] == existing[k][field]
            for k in votes.keys() & existing.keys()
            for field in ("operation", "expectation")
        ),
        "Shared proposal received different judgments.",
    )


def _compare(cases, records, result, reference, origin):
    validate(cases == load(reference / "cases.json"), "Different issues, revisions or source snapshots.")
    original = load(reference / "records.json")
    validate(
        [r for r in records if r["arm"] == BASE] == [r for r in original if r["arm"] == BASE]
        and result["arms"][BASE] == load(reference / "summary.json")["arms"][BASE],
        "The supplemental v7 baseline differs from the reference.",
    )
    if origin:
        original.extend(load(origin / "records.json"))
    shared = {r["proposal"]: r for r in original if r["proposal"]}
    fields = (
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
    for row in records:
        if previous := shared.get(row["proposal"]):
            validate(
                all(row[k] == previous[k] for k in fields),
                "A shared proposal received different evidence.",
            )


def _audit_reference(reference, group, origin):
    if group == "K":
        transfer_trial.audit(reference)
    else:
        semantic_trial.audit(reference, origin, group)


def audit(folder, reference, group=None, origin=None):
    """Recompute both comparisons from portable public archives and frozen code."""
    lock = load(folder / "planner.json")
    group = group or lock["group"]
    _group(group, origin)
    reference = semantic_trial._public(reference)
    origin = semantic_trial._public(origin) if origin else None
    _audit_reference(reference, group, origin)
    with patch.multiple(next_trial, policy=policy, summary=summary):
        stage_limited.verify(folder, group)
    original = load(reference / "seals.json")
    extra = load(folder / "seals.json")
    validate(
        original["sample"] == extra["sample"]
        and lock["python"] == load(reference / "planner.json")["python"],
        "Different sampling archive or Python version.",
    )
    if group == "K":
        _ordered(lock, *({k: s["at"] for k, s in seal["stages"].items()} for seal in (original, extra)))
    result = load(folder / "summary.json")
    _compare(load(folder / "cases.json"), load(folder / "records.json"), result, reference, origin)
    return result


def export(trial):
    reference = semantic_trial._primary_archive(trial.reference)
    origin = semantic_trial._primary_archive(trial.origin) if trial.origin else None
    _audit_reference(reference, trial.group, origin)

    def checked(cases, records):
        result = summary(cases, records)
        _compare(cases, records, result, reference, origin)
        return result

    with patch.object(next_trial, "summary", checked):
        next_trial.export(trial)
    return audit(trial.out / "public", reference, trial.group, origin)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage", choices=("freeze", "plan", "blind", "review", "run", "verify", "export", "audit")
    )
    parser.add_argument("--group", choices=GROUPS, required=True)
    parser.add_argument("--sample", type=Path, help="Sealed sampling archive")
    parser.add_argument("--out", type=Path, help="Paired run, or its public folder for audit")
    parser.add_argument("--reference", type=Path, help="Frozen v7 run, or its public folder for audit")
    parser.add_argument("--origin", type=Path, help="G–J original four-arm run or its public folder")
    parser.add_argument("--lock", type=Path, help="Paired planner and scoring lock")
    args = parser.parse_args(argv)
    if args.group == "K" and args.origin:
        parser.error("K uses only its transfer reference.")
    if args.stage != "audit" and not args.lock:
        parser.error("Supply --lock.")
    if args.stage == "freeze":
        record = freeze(args.lock, args.group)
        print("Paired supplement frozen", record["sealed_at"], digest(args.lock))
        return
    if not args.reference or not args.out:
        parser.error("Supply --reference and --out.")
    if args.group != "K" and not args.origin:
        parser.error("Supply --origin for G–J.")
    if args.stage == "audit":
        result = audit(args.out, args.reference, args.group, args.origin)
        print("Verified paired scores for", result["reports"], "reports.")
        return
    if not args.sample:
        parser.error("Supply --sample.")
    trial = Study(args.group, args.sample, args.out, args.lock, args.reference, args.origin)
    if args.stage == "plan":
        trial.plan()
    elif args.stage == "blind":
        print(len(trial.blind()), "distinct proposals.")
    elif args.stage == "review":
        print(len(trial.review()), "paired judgments sealed.")
    elif args.stage in ("run", "verify"):
        trial.measure(execute=args.stage == "run")
    else:
        print("Wrote paired scores for", export(trial)["reports"], "reports.")


if __name__ == "__main__":
    main()
