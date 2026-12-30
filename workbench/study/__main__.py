"""Local launcher and offline aggregate command."""

from __future__ import annotations

import argparse
import json
import webbrowser

from .. import contract, evidence, experiment, isolate, model
from .cases import CASES, LETTERS, snapshots
from .scoring import PROTOCOL, aggregate, read_record
from .server import StudyServer, Visit
from .session import _evidence


def verify(backend):
    """Check frozen fixtures on the actual local runtime, without a participant."""
    controls, actionable = 0, 0
    for case in CASES:
        pair = snapshots(case)
        examples, parsed = evidence.report_examples("assert " + case.example, contract.Catalog(pair[0]))
        if not parsed or len(examples) != 1:
            raise ValueError
        control = examples[0]
        result = experiment.run(*pair, control["spec"], control["expected"], backend=backend)
        if result["verdict"] != "matched" or not result["test"]["verified"]:
            raise ValueError
        controls += 1
        if case.key:
            result = experiment.run(*pair, **case.key, backend=backend)
            if _evidence(case, case.key, result) != case.answer:
                raise ValueError
            actionable += 1
    return {
        "protocol": PROTOCOL,
        "backend": backend,
        "fixture_checks": controls,
        "report_replays": actionable,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m workbench.study", description="Run a voluntary, private local developer study."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    host = commands.add_parser("serve", help="Serve one loopback-only study visit.")
    host.add_argument("--port", type=int, default=0)
    host.add_argument("--open", action="store_true")
    host.add_argument("--schedule", choices=(*LETTERS, "practice"), help="Lock the assigned schedule.")
    host.add_argument("--assistant", choices=("auto", "model", "rules"), default="auto")
    check = commands.add_parser(
        "verify", help="Exercise the synthetic tasks without a participant or model."
    )
    for command in (host, check):
        command.add_argument("--backend", choices=("auto", "macos", "docker", "podman"), default="auto")
    score = commands.add_parser(
        "aggregate", help="Validate private exports and print a paired summary locally."
    )
    score.add_argument("records", nargs="+")
    args = parser.parse_args(argv)
    if args.command == "aggregate":
        try:
            report = aggregate(read_record(path) for path in args.records)
        except (OSError, ValueError, TypeError, RecursionError, OverflowError):
            parser.error("Use complete, distinct exports from one study build, backend and assistant mode.")
        print(json.dumps(report, indent=2, allow_nan=False))
        return
    box = isolate.available(backend=args.backend)
    if args.command == "verify":
        if not box["available"]:
            parser.error("A verified local isolation backend is required.")
        try:
            print(json.dumps(verify(box["backend"]), indent=2))
        except (ValueError, TypeError, RuntimeError, OSError, KeyError):
            parser.error("A synthetic control or reference replay did not verify. Do not start a session.")
        return
    if not 0 <= args.port <= 65535:
        parser.error("Choose a port from 0 through 65535.")
    if args.assistant == "model" and not model.installed():
        parser.error("The local model is unavailable. No download was attempted.")
    local = model.LocalModel() if args.assistant != "rules" and model.installed() else None
    try:
        with StudyServer(args.port, Visit(box, local, args.schedule)) as server:
            print(f"Open this private link on this computer only.\n{server.url}", flush=True)
            if args.open:
                webbrowser.open(server.url, new=2)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError:
        parser.error("Could not start the local server. Try --port 0.")
    finally:
        if local:
            local.close()


if __name__ == "__main__":
    main()
