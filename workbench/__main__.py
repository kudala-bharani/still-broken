"""Local, read-only repository workflows for Still Broken?"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from stillbroken.intake import MAX_TEXT
from stillbroken.json_input import read_object

from . import check_privacy, examples, report_pointer, isolate, model, server, service
from . import report_reader as guide
from .contract import Catalog
from .observations import parse_call


def _directory(value):
    if not value:
        raise argparse.ArgumentTypeError("Select a project directory.")
    try:
        return Path(value).expanduser()
    except RuntimeError as exc:
        raise argparse.ArgumentTypeError("Select a project directory.") from exc


def _parser():
    parser = argparse.ArgumentParser(prog="python -m workbench", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(required=True, dest="command")
    for action, description in {
        "serve": "Open the local workbench",
        "analyze": "Plan from report text on stdin. No checkout code runs.",
        "check": "Run one explicitly specified call in isolation",
        "verify": "Recheck a saved receipt against the same snapshots",
        "doctor": "Check local capabilities",
    }.items():
        # In particular, unambiguous prefixes cannot silently approve --run.
        command = commands.add_parser(action, help=description, allow_abbrev=False)
        if action != "doctor":
            command.add_argument(
                "--project", type=_directory, help="Local pure Python checkout. Omit to use the sample."
            )
            command.add_argument(
                "--literal-table",
                metavar="PACKAGE/FILE.py",
                action="append",
                default=[],
                help="Exploratory only. Include an oversized literal Python dictionary from each checkout. Repeat for up to three files.",
            )
            command.add_argument(
                "--render-tables",
                action="store_true",
                help="Exploratory only. Replace --literal-table data with smaller generated modules for constrained workers. Changes source bytes.",
            )
            command.add_argument(
                "--distribution-metadata",
                metavar="NAME",
                help="Exploratory only. Provide synthetic installed version 0+unknown for one eligible local package.",
            )
            command.add_argument(
                "--version-files",
                action="store_true",
                help="Exploratory only. Support an eligible missing version export with 0+unknown.",
            )
            command.add_argument(
                "--wheel-modules-only",
                action="store_true",
                help="Allow verified local wheels with supported launchers or credits, leaving those files out of the worker.",
            )
            command.add_argument(
                "--dependency-wheel",
                action="append",
                type=Path,
                default=[],
                metavar="PATH",
                help="Add a local pure Python wheel to both isolated workers. Repeat per dependency.",
            )
            group = command.add_mutually_exclusive_group()
            group.add_argument("--against", type=_directory, help="Optional second checkout")
            group.add_argument(
                "--base-ref", help="Compare a local Git commit with the current working tree"
            )
        if action in ("serve", "analyze"):
            command.add_argument(
                "--literal-only", action="store_true", help="Disable optional on-device generation"
            )
        if action == "serve":
            command.add_argument("--port", type=int, help="Default 8477, or a fresh port with --project")
            command.add_argument("--open", action="store_true", help="Open the default browser")
        if action != "analyze":
            command.add_argument("--backend", default="auto", choices=("auto", "macos", "docker", "podman"))
        if action == "analyze":
            command.add_argument(
                "--find-evidence",
                "--suggest",
                dest="suggest",
                action="store_true",
                help="Find a nearby report line about intended behavior. Leaves missing answers blank. Requires the local model.",
            )
            command.add_argument("--example", type=int, choices=range(1, len(examples.REPORTS) + 1))
        if action == "check":
            command.add_argument(
                "--call",
                required=True,
                help="One literal call, e.g. shiftlog.elapsed_minutes('23:45','00:15')",
            )
            oracle = command.add_mutually_exclusive_group()
            oracle.add_argument("--want", help="Expected return value as a Python literal")
            oracle.add_argument("--raises", help="Expected exception type name")
            command.add_argument("--test", type=Path, help="Write verified unittest to a new file")
            command.add_argument("--receipt", type=Path, help="Write receipt to a new JSON file")
        if action == "verify":
            command.add_argument("file", type=Path)
            command.add_argument(
                "--run",
                action="store_true",
                help="After inspection, explicitly approve isolated re-execution.",
            )
    return parser


def _save(path, body):
    if path:
        # Literal arguments and outputs can contain private information.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(body)


def invoke(args):
    if args.command == "doctor":
        return {
            "runner": isolate.available(backend=args.backend),
            "local_model": model.LOCK["model"] if model.installed() else None,
            "python": sys.version.split()[0],
        }, 0
    if args.base_ref == "":
        raise ValueError("Specify a local Git commit, branch or tag with --base-ref.")
    project = service.open_project(
        args.project,
        args.against,
        args.base_ref,
        version_files=args.version_files,
        dependency_wheels=args.dependency_wheel,
        wheel_modules_only=args.wheel_modules_only,
        distribution_name=args.distribution_metadata,
        table_paths=args.literal_table,
        render_tables=args.render_tables,
    )
    if args.command == "serve":
        port = args.port if args.port is not None else (8477 if project.example else 0)
        if not 0 <= port <= 65535:
            raise ValueError("Choose a valid port.")
        server.serve(
            project,
            port=port,
            launch=args.open,
            folder=args.project,
            backend=args.backend,
            with_model=not args.literal_only,
        )
        return None, 0
    if args.command == "analyze":
        if args.example is not None and not project.example:
            raise ValueError("Omit --project to use the built-in examples.")
        if args.example:
            source = examples.REPORTS[args.example - 1]
        else:
            body = sys.stdin.read(MAX_TEXT + 1)
            if len(body) > MAX_TEXT:
                raise ValueError(f"Shorten the report to {MAX_TEXT:,} characters.")
            source = {"body": body}
        engine = model.LocalModel() if not args.literal_only and model.installed() else None
        try:
            if args.suggest and not engine:
                raise ValueError("Finding expected-result evidence requires the local model.")
            answer = guide.investigate(project.base, source, model=engine)
            report_pointer.attach(answer, source, engine=engine, enabled=args.suggest)
            if project.support:
                answer["support"] = project.support
            return answer, 0
        finally:
            if engine:
                engine.close()
    cat = Catalog(project.base)
    if args.command == "verify":
        with args.file.open("rb") as file:
            body = file.read(256 * 1024 + 1)
        if len(body) > 256 * 1024:
            raise ValueError("Receipt too large.")
        receipt = read_object(body.decode())
        spec, expected = service.inspect_receipt(project, receipt)
        if not args.run:
            return {
                "stage": "preview",
                "draft": service.draft(cat, spec, expected),
                "support": project.support,
            }, 0
    else:
        spec = parse_call(check_privacy.text(args.call), cat)
        kind = "value" if args.want is not None else "exception" if args.raises is not None else "observe"
        expected = service.requested(
            {"kind": kind, "literal": args.want if args.want is not None else args.raises}
        )
        if args.test and not expected:
            raise ValueError("Specify --want or --raises to create a regression test.")
        for path in (args.test, args.receipt):
            if path and (path.exists() or path.is_symlink()):
                raise ValueError("Choose a new file. Existing files are never overwritten.")
        if args.test and args.receipt and args.test.resolve() == args.receipt.resolve():
            raise ValueError("Use separate paths for the test and receipt.")
    result = service.execute(project, spec, expected, backend=args.backend)
    conclusive = result["verdict"] != "inconclusive"
    if args.command == "verify":
        confirmed = conclusive and result["receipt"]["sha256"] == receipt["sha256"]
        return {"replayed": confirmed, "result": result}, 0 if confirmed else 1
    if args.test and result["test"] and result["test"]["verified"]:
        _save(args.test, result["test"]["source"])
    _save(
        args.receipt,
        json.dumps(result["receipt"], ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n",
    )
    return result, 0 if conclusive else 1


def main():
    parser = _parser()
    try:
        result, status = invoke(parser.parse_args())
    except (ValueError, OSError, OverflowError, RecursionError) as exc:
        parser.error(str(exc))
    if result is not None:
        print(json.dumps(result, indent=2, allow_nan=False))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
