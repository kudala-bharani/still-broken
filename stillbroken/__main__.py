"""Command line interface for people and CI jobs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .server import serve
from .related import related
from .retrieval import CURRENT, MODES
from .json_input import read_object
from .service import DEFAULT_MODE, analyze, bootstrap, investigate, replay
from .review import ReviewUnavailable
from .scope import measurements


def _emit(value: dict | list) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m stillbroken")
    commands = parser.add_subparsers(dest="command", required=True)
    app = commands.add_parser("serve", help="Start the local workbench")
    app.add_argument("--port", type=int, help="Default 8477, or a fresh port with --project")
    app.add_argument("--open", action="store_true", help="Open the default browser")
    app.add_argument(
        "--project", type=Path, help="Prepare an in-memory test index for this local Python checkout"
    )
    commands.add_parser("catalog", help="Print available tests and releases")
    plan = commands.add_parser("plan", help="Propose a test using a report from stdin")
    plan.add_argument("--package", choices=["jsonpath-ng", "click", "pydash"])
    plan.add_argument(
        "--mode", choices=["claim", "guard", "local", "rules", "device"], default=DEFAULT_MODE
    )
    find = commands.add_parser("related", help="Locate related upstream tests for a report from stdin")
    source = find.add_mutually_exclusive_group(required=True)
    source.add_argument("--package", choices=sorted(CURRENT))
    source.add_argument("--project", type=Path, help="Index a local Python checkout without importing it")
    find.add_argument("--title", default="", help="Optional issue title, weighted above the body")
    find.add_argument("--method", choices=MODES, help="Return just this ranking (default: all three)")
    run = commands.add_parser("run", help="Run a reviewed test and print its evidence")
    run.add_argument("probe")
    run.add_argument("--params", default="{}", help="JSON object of bounded inputs")
    run.add_argument("--versions", nargs="+", help="Pinned release numbers")
    run.add_argument("--reported", help="The reporter's release")
    run.add_argument("--target-python", help="Filter advice using Requires-Python metadata")
    run.add_argument(
        "--measurements-only", action="store_true", help="Withhold release advice pending a scope review"
    )
    verify = commands.add_parser("replay", help="Rerun a JSON evidence export and check for drift")
    verify.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "serve":
            if args.port is not None and not 0 <= args.port <= 65535:
                parser.error("Port must be in 0–65535.")
            if args.project is not None:
                from .project import load_project

                # Start on a fresh loopback port unless a port was explicitly requested.
                port = args.port if args.port is not None else 0
                serve(port, launch=args.open, project=load_project(args.project))
            else:
                serve(8477 if args.port is None else args.port, launch=args.open)
        elif args.command == "catalog":
            _emit(bootstrap())
        elif args.command == "plan":
            _emit(
                analyze(
                    {"report": {"body": sys.stdin.read(32001)}, "package": args.package, "mode": args.mode}
                )
            )
        elif args.command == "related":
            project = None
            if args.project is not None:
                from .project import load_project

                project = load_project(args.project)
            results = related(
                {
                    "report": {"title": args.title, "body": sys.stdin.read(32001)},
                    "package": args.package or "project",
                },
                project=project,
            )
            if args.method:
                results["results"] = {args.method: results["results"][args.method]}
            _emit(results)
        elif args.command == "run":
            evidence = investigate(
                {
                    "probe_id": args.probe,
                    "params": read_object(args.params),
                    "versions": args.versions,
                    "reported": args.reported,
                    "target_python": args.target_python,
                }
            )
            if args.measurements_only:
                evidence = measurements(evidence, "needs_review")
            _emit(evidence)
            return int(any(row["status"] == "error" for row in evidence["decision"]["versions"]))
        else:
            if args.file.stat().st_size > 2_000_000:
                parser.error("Expected a JSON export under 2 MB.")
            same, evidence = replay(read_object(args.file.read_text(encoding="utf-8")))
            # Matching setup failures are consistent, but never a successful CI verification.
            complete = not any(row["status"] == "error" for row in evidence["decision"]["versions"])
            _emit(
                {
                    "matches": same,
                    "complete": complete,
                    "fingerprint": evidence["fingerprint"],
                    "decision": evidence["decision"],
                }
            )
            return int(not same or not complete)
    except (ValueError, OSError, ReviewUnavailable, RecursionError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
