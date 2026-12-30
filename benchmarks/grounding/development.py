"""Re-evaluate v7 on G or H using their v6 development run as the locked comparator."""

import argparse
from pathlib import Path

from . import semantic_trial as trial


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=("G", "H"), required=True)
    parser.add_argument("--sample", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--lock", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "stage", choices=("freeze", "plan", "blind", "review", "run", "verify", "export", "audit")
    )
    args = parser.parse_args(argv)
    if args.stage != "audit" and not args.lock:
        parser.error("Supply --lock.")
    if args.stage == "freeze":
        lock = trial.freeze(args.lock, args.group)
        print("Development planner sealed", lock["sealed_at"])
        return
    if not args.out or not args.reference:
        parser.error("Supply --reference and --out.")
    if args.stage == "audit":
        print(
            "Verified development records for",
            trial.audit(args.out, args.reference, args.group)["reports"],
            "reports.",
        )
        return
    if not args.sample:
        parser.error("Supply --sample.")
    checked = trial.Study(args.group, args.sample, args.out, args.lock, args.reference)
    if args.stage == "plan":
        checked.plan()
    elif args.stage == "blind":
        print(len(checked.blind()), "distinct proposals.")
    elif args.stage == "review":
        print(len(checked.review()), "judgments sealed.")
    elif args.stage in ("run", "verify"):
        checked.measure(execute=args.stage == "run")
    else:
        print("Scored", trial.export(checked)["reports"], "known cases.")


if __name__ == "__main__":
    main()
