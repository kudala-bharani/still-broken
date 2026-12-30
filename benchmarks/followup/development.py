"""Audit selected, previously inspected misses. Never add them to a blinded score."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import tempfile

from benchmarks.repository.trial import digest, get, require, save
from workbench import contract, guided, model, projections
from . import final, measure

CASES = "D08 D09 D14 D20 E01 E03 E04 E11 F02 F03 F21 F22 F31".split()
HERE = Path(__file__).resolve().parent
CARD = HERE / "development.json"
PURPOSE = "Selected after unblinding. A mechanical replay audit only. No prospective score or new review."


def inputs():
    for key in CASES:
        group = key[0]

        def lookup(rows):
            return next(r for r in rows if r["case"] == key)

        plan = get(HERE / group / "plan.json")
        row = lookup(plan["rows"])
        end = get(HERE / group / "records.json")["trees"][key]
        link = lookup(get(HERE / group / "linked.json"))
        require(row["base"] == link["base"] and end["commit"] == link["merge"], "Revision mismatch.")
        evidence = {
            "case": key,
            "issue": row["url"],
            "report": row["sha256"],
            "before": plan["trees"][key]["digest"],
            "after": end["digest"],
        }
        yield key, row, link, evidence


def _summary(rows):
    return {
        "scope": PURPOSE,
        "planner": guided.PLANNER_VERSION,
        "policy": digest(HERE / "G/plan.json"),
        "verified_fail_pass": sum(row["outcome"] == "changed_to_expected" for row in rows),
        "rows": rows,
    }


def check(doc):
    rows = doc["rows"]
    require(
        [row["case"] for row in rows] == CASES and _summary(rows) == doc, "Development selection changed."
    )
    for (_, _, _, evidence), row in zip(inputs(), rows, strict=True):
        require({k: row[k] for k in evidence} == evidence, "Development sources differ.")
        fields = {"outcome", "attempts", "replays", "test", "receipt", "route", "operation", "prediction"}
        require(
            set(row) == set(evidence) | fields and row["route"] in ("literal", "model", "fallback"),
            "Unexpected fields.",
        )
        require(
            row["outcome"] in ("changed_to_expected", "inconclusive", "abstained"),
            "Unrecognized development result.",
        )
        changed = row["outcome"] == "changed_to_expected"
        ran = row["outcome"] != "abstained"
        require(row["attempts"] == (6 if changed else 4 if ran else 0), "Wrong attempt count.")
        require(row["replays"] == (["fail", "pass"] if changed else []), "Test direction changed.")
        for field, needed in (
            ("test", changed),
            ("receipt", ran),
            ("operation", ran),
            ("prediction", changed),
        ):
            value = row[field]
            require(
                (type(value) is str and re.fullmatch("[a-f0-9]{64}", value)) if needed else value is None,
                "Missing or unexpected evidence digest.",
            )
    return doc


def audit(root, folder, engine=None):
    """Verify the original private runs, or repeat them with the pinned local model."""
    reports = {}
    for group in "DEF":
        staged = final.directory(root, group) / "reports.json"
        reports.update(final.provider(group).reports(root, staged if staged.exists() else None))
    rows = []
    for key, row, link, base in inputs():
        group = key[0]
        path = folder / (key + ".json")
        before = final.tree(root, get(HERE / group / "plan.json"), row)
        require(before.digest == base["before"], "Earlier source changed.")
        if engine:
            draft = guided.investigate(before, reports[key], model=engine)
        else:
            draft = get(path)["draft"]
        require(
            draft["version"] == guided.PLANNER_VERSION and draft["snapshot"] == before.digest,
            "Different planner or source.",
        )
        choice = draft["plan"]
        after = measure.after(root, group, link)
        require(after.digest == base["after"], "Later source changed.")
        if engine:
            measured = (
                projections.run(before, after, choice["spec"], choice["expected"], backend="macos")
                if choice
                else {}
            )
            save(path, {"draft": draft, "observed": measured})
        else:
            measured = get(path)["observed"]
        if choice:
            measure.verify(measured, choice, before, after)
        else:
            require(not measured, "Unexpected measurement after abstention.")
        test = measured.get("test") or {}
        if test:
            require(test["verified"], "Unverified artifact.")
        stages = [test["replays"][name]["result"] for name in ("base", "target")] if test else []
        rows.append(
            {
                **base,
                "route": draft["route"],
                "outcome": measured.get("verdict", "abstained"),
                "attempts": measured.get("probes", 0),
                "replays": stages,
                "operation": contract.fingerprint(choice["spec"]) if choice else None,
                "prediction": contract.fingerprint(choice["expected"])
                if choice and choice["expected"]
                else None,
                "test": test.get("sha256"),
                "receipt": measured.get("receipt", {}).get("sha256"),
            }
        )
    return check(_summary(rows))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "private", "repeat"))
    parser.add_argument("--workspace", type=Path, default=final.DEFAULT)
    args = parser.parse_args()
    known = check(get(CARD))
    if args.mode == "private":
        require(audit(args.workspace, args.workspace / "dev4-verify") == known, "Private evidence differs.")
    if args.mode == "repeat":
        engine = model.LocalModel()
        try:
            with tempfile.TemporaryDirectory(dir=args.workspace) as scratch:
                result = audit(args.workspace, Path(scratch), engine)
            require(result == known, "New development behavior differs from the recorded run.")
        finally:
            engine.close()
    print(
        f"Checked {len(CASES)} previously inspected development cases and {known['verified_fail_pass']} fail-to-pass records."
    )


if __name__ == "__main__":
    main()
