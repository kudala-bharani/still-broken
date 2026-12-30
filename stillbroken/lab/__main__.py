"""Inspect examples, confirm a specific plan or rerun a receipt. JSON comes from stdin."""

from __future__ import annotations

import argparse
import json
import sys

from ..json_input import read_object
from .service import investigate, plan, verify
from .check import check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run", "replay", "check"))
    parser.add_argument("--id", help="Full example ID from plan, required to confirm run.")
    parser.add_argument("--version", action="append", help="Restrict run to these pinned versions.")
    parser.add_argument("--receipt", action="store_true", help="Write only the replayable record.")
    parser.add_argument(
        "--reference", help="For check, select a measured release whose exact output you expect."
    )
    args = parser.parse_args()
    if args.action != "check" and args.reference:
        parser.error("--reference requires check")
    if args.version and args.action not in ("run", "check"):
        parser.error("--version requires run or check")
    try:
        raw = sys.stdin.buffer.read(262145)
        if len(raw) > 262144:
            raise ValueError("Shorten the report or receipt.")
        text = raw.decode("utf-8")
        if args.action == "check":
            if args.receipt or args.id or not args.reference or not args.version:
                parser.error("check requires a receipt on stdin, --reference VERSION and --version VERSION")
            code, result = check(text, args.reference, args.version)
            print(json.dumps(result, allow_nan=False, indent=2))
            return code
        if args.action == "replay":
            result = verify({"receipt": text, "confirmed": True})
        elif args.action == "plan":
            result = plan(read_object(text))
        else:
            if not args.id:
                parser.error("run requires --id from plan")
            result = investigate(
                {**read_object(text), "versions": args.version, "id": args.id, "confirmed": True}
            )
        if args.receipt and args.action != "plan":
            print(result["receipt"])
        else:
            print(json.dumps(result, allow_nan=False, indent=2))
    except (RecursionError, ValueError, OverflowError, TypeError) as exc:
        parser.error(str(exc)[:200])


if __name__ == "__main__":
    raise SystemExit(main())
