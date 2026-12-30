#!/usr/bin/env python3
"""Record or recheck the original shiftlog demonstration for the portable case study."""

from __future__ import annotations

import argparse
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from workbench import agent, examples, experiment, isolate, model, regression, service  # noqa: E402
from workbench.contract import Catalog, call_text, format_outcome  # noqa: E402
from benchmarks.repository.trial import get, save, require  # noqa: E402

DATA = ROOT / "benchmarks/repository/walkthrough.json"
ORDER = (1, 0, 3, 2)


def subject():
    return service.open_project()


def record(file):
    require(model.installed(), "Recording requires the local model.")
    require(isolate.available(backend="macos")["available"], "A local macOS worker is required.")
    project = subject()
    engine = model.LocalModel()
    rows = []
    try:
        for i in ORDER:
            report = examples.REPORTS[i]
            proposal = agent.investigate(project.base, report, model=engine)
            plan = proposal["plan"]
            data = {
                "report": report,
                "usage": proposal["usage"],
                "elapsed_ms": proposal["elapsed_ms"],
                "route": proposal["route"],
                "question": proposal["question"],
                "events": proposal["events"],
            }
            require(not data["usage"]["errors"], "Model unavailable during the recording.")
            if plan is not None:
                observed = experiment.run(
                    project.base, project.target, plan["spec"], plan["expected"], backend="macos"
                )
                data.update(
                    {
                        "call": plan["call"],
                        "evidence": plan["evidence"],
                        "at": plan["symbol"],
                        "receipt": observed["receipt"],
                        "probes": observed["probes"],
                        "execution_ms": observed["elapsed_ms"],
                    }
                )
            rows.append(data)
    finally:
        engine.close()
    packet = {
        "model": model.LOCK["model"],
        "revision": model.LOCK["revision"],
        "python": platform.python_version(),
        "rows": rows,
    }
    validate(packet, rerun=False)
    save(file, packet)
    print("Recorded the four original demonstration reports.")


def validate(packet, rerun):
    project = subject()
    catalog = Catalog(project.base)
    require(
        packet["model"] == model.LOCK["model"] and packet["revision"] == model.LOCK["revision"],
        "Model differs from the pinned demonstration.",
    )
    require(len(packet["rows"]) == len(ORDER), "Incomplete demonstration.")
    outputs = {
        1: ("0", "225", "225", "changed_to_expected"),
        0: ("-1410", "30", "30", "changed_to_expected"),
        3: ("'1:15'", "'1:15'", "'2:15'", "missed"),
    }
    for i, item in zip(ORDER, packet["rows"], strict=True):
        require(item["report"] == examples.REPORTS[i], "The source report changed.")
        if i in (1, 2):
            require(item["usage"]["calls"] > 0 and item["route"] == "model", "Expected a real model call.")
        if i == 2:
            require("receipt" not in item and item["question"], "Vague report should require details.")
            continue
        receipt = item["receipt"]
        spec, expected = experiment.inspect_receipt(receipt, project.base, project.target)
        values = tuple(format_outcome(r["outcome"]) for r in receipt["snapshots"])
        require(
            (*values, format_outcome(expected), receipt["verdict"]) == outputs[i],
            "Recorded outputs differ from the original exercise.",
        )
        artifact = regression.artifact(spec, expected)
        require(
            item["call"] == call_text(spec)
            and item["at"]["path"] == catalog.validate(spec)["path"]
            and artifact["sha256"] == receipt["test_sha256"]
            and item["probes"] == 6,
            "Unexpected generated artifact.",
        )
        for r, value in zip(receipt["snapshots"], values, strict=True):
            require(
                r["stable"]
                and r["runs"] == 2
                and r["test"] == ("pass" if value == format_outcome(expected) else "fail"),
                "Unverified result.",
            )
        if rerun:
            result = experiment.run(project.base, project.target, spec, expected, backend="macos")
            require(result["receipt"]["sha256"] == receipt["sha256"], "Recording no longer replays.")
        item.update(test=artifact, outputs=values, expected=format_outcome(expected))
    return packet


def walkthrough():
    return validate(get(DATA), False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--record", type=Path, help="Create a new recording with local MLX and macOS workers."
    )
    parser.add_argument("--rerun", action="store_true", help="Replay all three generated tests on macOS.")
    args = parser.parse_args()
    if args.record:
        record(args.record)
    else:
        validate(get(DATA), args.rerun)
        print("Verified recorded proposals, three tests, six outcomes and an abstention.")


if __name__ == "__main__":
    main()
