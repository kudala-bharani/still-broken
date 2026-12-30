"""Run the paired evaluation or audit just its portable, text-free results."""

from __future__ import annotations

import argparse
from pathlib import Path
from . import measurement
from .outcomes import summary, validate
from .study import HERE, Study, digest, freeze, load, policy


def audit(folder):
    seals = load(folder / "seals.json")
    for key, pin in seals["files"].items():
        validate(
            key in {"cases.json", "records.json", "summary.json"} and digest(folder / key) == pin,
            "Published file changed.",
        )
    validate(
        digest(folder / "planner.json") == seals["planner"]
        and load(folder / "planner.json")["policy"] == policy(),
        "Planner or scoring changed.",
    )
    stages = [seals["stages"][k]["at"] for k in ("decisions", "blinding", "reviews", "runs")]
    validate(
        stages == sorted(stages) and stages[0] >= load(folder / "planner.json")["sealed_at"],
        "Wrong stage order.",
    )
    result = summary(load(folder / "cases.json"), load(folder / "records.json"))
    validate(load(folder / "summary.json") == result, "Incorrect summary.")
    return result


def main():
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
    p.add_argument("--group", default="H")
    p.add_argument(
        "--sample", type=Path, help="Sealed sampling archive, including private ordinary reports"
    )
    p.add_argument("--out", type=Path, help="Private working directory")
    p.add_argument("--lock", type=Path, help="Frozen planner and scoring record")
    p.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=2)
    args = p.parse_args()
    if len(args.group) != 1 or not "A" <= args.group <= "Z":
        p.error("Choose a single uppercase group letter.")
    if args.stage == "audit":
        result = audit(args.out or HERE / args.group)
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
    study = Study(args.group, args.sample, args.out, args.lock)
    if args.stage == "base":
        study.stage(workers=args.workers)
    elif args.stage == "plan":
        study.plan()
    elif args.stage == "blind":
        print(len(study.blind()), "distinct proposals.")
    elif args.stage == "review":
        print(len(study.review()), "paired judgments sealed.")
    elif args.stage == "target":
        study.stage(later=measurement.references(study), workers=args.workers)
    elif args.stage in ("run", "verify"):
        measurement.measure(study, execute=args.stage == "run")
    else:
        result = measurement.export(study)
        print("Wrote paired records for", result["reports"], "reports.")


if __name__ == "__main__":
    main()
