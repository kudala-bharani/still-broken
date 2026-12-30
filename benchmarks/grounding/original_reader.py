"""Trace the original 16 failures. This diagnostic never awards an extra success.

The original evaluation preserved the route, call origin, tool usage and
number of discarded answers. Recover the discarded values by replaying the
same planner. Only the private audit can check raw model output. Portable
checks bind the coarse results to both ledgers and exact later test hashes.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from workbench import check_privacy, contract, observations

from . import diagnostics
from .outcomes import validate
from .study import HERE, digest, load, write

PACKET = HERE / "setup/original-reader.json"
PIN = "5f159bbde0e3db6229bfbdd08843e4f80e1fafafc23764a950508918ca242c3f"
ORIGINAL = HERE.parent / "followup/G/records.json"
REPEAT = HERE / "G/records.json"
REVISED = HERE / "setup/first-drafts.json"


def events():
    old = {r["case"]: r["arms"]["workbench"] for r in load(ORIGINAL)["rows"]}
    repeated = {r["case"]: r for r in load(REPEAT) if r["arm"] == "repo-v4"}
    validate(
        old.keys() == repeated.keys() == {f"G{i:02d}" for i in range(1, 17)}, "Original cases changed."
    )
    rows = {}
    for key, row in old.items():
        comparison = repeated[key]
        trial = row.get("trial", {})
        source = trial.get("origin")
        usage = row["usage"]
        validate(
            row["status"] == comparison["status"] == "ok"
            and trial.get("receipt") == comparison["receipt"]
            and all(
                usage[k] == comparison["turns" if k == "calls" else k]
                for k in ("calls", "input_tokens", "output_tokens")
            )
            and bool(trial.get("expected")) == bool(comparison["artifact"]),
            "Different original proposal.",
        )
        if source == "literal":
            validate(
                row["route"] == "literal"
                and usage["calls"] == 0
                and comparison["votes"] == [["yes", "no"]] * 2,
                "Expected a disputed literal.",
            )
            cause = "disputed"
        else:
            validate(row["route"] == "model" and not comparison["artifact"], "Unexpected model proposal.")
            if not comparison["proposal"]:
                validate(
                    row["need"] == "input" and usage["calls"] == usage["rejections"] == 2,
                    "Wrong rejection count.",
                )
                cause = "invalid"
            elif source == "selected":
                validate(not usage["dropped_expectations"], "Unexpected removed answer.")
                cause = "selection"
            else:
                validate(
                    source == "model" and usage["dropped_expectations"] == 1, "Missing rejected answer."
                )
                cause = "removed"
        rows[key] = {
            "path": cause,
            "turns": usage["calls"],
            "rejected_calls": usage["rejections"],
            "proposal": comparison["proposal"],
            "stable": comparison["stable"],
        }
    return rows


def summarize(result):
    receipt = result["receipt"]
    measurement = receipt.get("measurement", receipt)
    labels = [diagnostics.label(result[k], measurement["expected"]) for k in ("base", "target")]
    return dict(
        receipt=receipt["sha256"], codes=labels, replays=[s["test"] for s in measurement["snapshots"]]
    )


def regenerate(root, study):
    """Read saved private evidence only. Never execute project code or inference."""
    from benchmarks.followup import final, measure

    from . import measurement

    lock = final.verify("G")
    links = measure.linked("G")
    reference = {r["case"]: r for r in load(REVISED)}
    public = events()
    for row in lock["rows"]:
        key = row["case"]
        entry = public[key]
        log = load(root / "diagnosis/v4" / f"{key}.json")
        original = load(study / "followup/G/trial/proposals" / f"{key}-workbench.json")
        observed = log["before"]
        plan = observed.get("plan") or {}
        old = original.get("plan") or {}
        validate(
            observed["route"] == original["route"]
            and [step["stage"] for step in observed["events"]] == original["steps"]
            and len(log["turns"]) == entry["turns"]
            and all(v == observed["usage"][k] for k, v in original["usage"].items() if k != "model_ms")
            and all(
                contract.wire(old.get(k)) == contract.wire(plan.get(k))
                for k in ("spec", "expected", "origin")
            ),
            "Replay differs from the original planner.",
        )
        if plan:
            answer = contract.format_outcome(plan["expected"]) if plan["expected"] else None
            validate(
                contract.fingerprint([key, plan["call"], answer])[:16] == entry["proposal"], "Call changed."
            )
        if entry["path"] != "removed":
            continue
        response = json.loads(log["turns"][-1])
        validate(response["tool"] == "probe" and "want" in response, "Missing candidate.")
        spec = plan["spec"]
        expected = {"status": "ok", "value": response["want"]}
        check_privacy.operation(spec, expected)
        base = final.tree(root / "G", lock, row)
        target = measure.after(root / "G", "G", links[key])
        call, _, test = observations.describe(spec, contract.Catalog(base), expected)
        raw = load(root / "diagnosis/unfiltered" / f"{key}.json")
        validate(call == plan["call"], "Operation changed.")
        measurement.validate_run(
            dict(call=call, spec=spec, expected=expected, artifact=test["sha256"]), base, target, raw
        )
        entry["recovery"] = dict(
            **summarize(raw),
            artifact=test["sha256"],
            same_answer=contract.matches(expected, reference[key]["receipt"]["expected"]),
        )
        if key == "G14":
            from scripts import replay_assisted
            from workbench import service

            project = replay_assisted.project_for(key)
            extra = load(root / "diagnosis/unfiltered/G14-assisted.json")
            pair = service.inspect_receipt(project, extra["receipt"])
            validate(
                contract.wire(list(pair)) == contract.wire([spec, expected])
                and extra["test"]["sha256"] == test["sha256"]
                and extra["test"]["verified"],
                "Wrong follow-up test.",
            )
            entry["extra"] = summarize(extra)
    return {k: dict(row, explanation=explain(row)) for k, row in public.items()}


def audit():
    validate(digest(PACKET) == PIN, "Original diagnosis changed.")
    rows = load(PACKET)
    reference = {r["case"]: r for r in load(REVISED)}
    history = events()
    validate(rows.keys() == reference.keys() == history.keys(), "Missing original cases.")
    for key, item in rows.items():
        expected = history[key]
        validate(
            {k: v for k, v in item.items() if k not in ("recovery", "extra", "explanation")} == expected
            and item["explanation"] == explain(item),
            "Different original path.",
        )
        validate(
            ("extra" in item) == (key == "G14") and ("recovery" in item) == (item["path"] == "removed"),
            "Different recovery set.",
        )
        if "recovery" not in item:
            continue
        run = item["recovery"]
        matches = run["same_answer"]
        verified = run["replays"] == ["fail", "pass"]
        later = reference[key]
        validate(
            type(matches) is bool
            and all(re.fullmatch("[0-9a-f]{64}", run[f]) for f in ("artifact", "receipt"))
            and (run["receipt"] == later["receipt"]["sha256"])
            == (run["artifact"] == later["test"]["sha256"])
            == matches
            and (
                run["codes"] == [None, None] and matches and later["success"]
                if verified
                else run["codes"] in (["import"] * 2, ["unsupported"] * 2)
                and run["replays"] == [None, None]
            ),
            "Recovered test or replay changed.",
        )
    validate(
        rows["G14"]["extra"]["replays"] == ["fail", "fail"]
        and rows["G14"]["extra"]["codes"] == [None, None],
        "Different assisted replay.",
    )
    return rows


def explain(row):
    """Keep the same wording in the downloadable case and offline tour."""
    if row["path"] == "selection":
        return "The model selected a listed example in one turn. The reader found no expected result for that call."
    if row["path"] == "invalid":
        return "Both proposed calls used a repeated string expression. The original reader required literals, so neither reached execution."
    if row["path"] == "disputed":
        return "The literal reader copied a check that the reporter challenged. It bypassed the model. Both reviewers rejected the answer."
    raw = row["recovery"]
    if raw["replays"] == ["fail", "pass"]:
        return "The model gave the right translation. The reader dropped it because it could not link the text to the input. A later replay confirmed that exact value."
    if raw["codes"] == ["unsupported"] * 2:
        return "The reader dropped a guessed object structure. The worker could not compare the returned parser object with that guess."
    if raw["same_answer"]:
        return (
            "The reader dropped a proposed Boolean. Reinstating it still left the package unable to import."
        )
    return "The reader dropped a string wrapped in extra quotes. After setup, the test with those quotes failed on both revisions."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private", type=Path, nargs=2, metavar=("RECOVERY", "INITIAL"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out and not args.private:
        parser.error("--out requires both private folders")
    if args.private:
        packet = regenerate(*args.private)
        if args.out:
            write(args.out, packet)
            print(digest(args.out))
            return
        validate(packet == load(PACKET), "Original replays differ.")
    rows = audit()
    print("Original planner", dict(Counter(r["path"] for r in rows.values())))
    for key, row in rows.items():
        if recovered := row.get("recovery"):
            print(key, "recovered value", recovered["replays"], recovered["codes"])


if __name__ == "__main__":
    main()
