"""Post-hoc simulation on all G inputs. This never alters a forecast or score."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from benchmarks.repository.trial import get, digest, save, require
from benchmarks.followup import final, measure
from stillbroken.intake import report_text
from workbench import contract, guide, model, projections, result_review, service

G = final.folder("G")
CARD = Path(__file__).with_name("editor-recheck.json")
NOTE = "Development replay after seeing the results. Automatically try every suggestion in the lab. No human decisions, new votes or forecast credit."


def _original():
    return {row["case"]: row["arms"]["workbench"] for row in get(G / "records.json")["rows"]}


def _plan(key, proposal, finding):
    if proposal is None:
        require(finding is None, "Unexpected suggestion after abstention.")
        return None
    plan = dict(proposal)
    if finding:
        require(finding["call"] == guide._name(plan["spec"]), "Changed operation.")
        if finding["conflict"]:
            plan["expected"] = None
        if finding["state"] == "offered":
            require(plan["expected"] is None, "Cannot replace an existing prediction.")
            plan["expected"] = service.requested(finding["candidate"])
    return plan


def prepare(root):
    cases = final.records(root, "G")
    reports = final.provider("G").reports(root)
    where = root / "assist-recheck"
    require(not (where / "choices.json").exists(), "Suggestions already saved.")
    engine = model.LocalModel()
    choices = {}
    try:
        for key in _original():
            path = where / "inputs" / (key + ".json")
            if not path.exists():
                plan = cases[key, "workbench"]["plan"]
                if plan:
                    info, usage = result_review.suggest(
                        report_text(reports[key]),
                        guide._name(plan["spec"]),
                        engine=engine,
                        prior=plan["expected"],
                    )
                else:
                    info, usage = None, {}
                save(path, {"info": info, "usage": usage})
            choices[key] = digest(path)
    finally:
        engine.close()
    save(where / "choices.json", choices)


def run(root, execute=False):
    where = root / "assist-recheck"
    decisions = get(where / "choices.json")
    forecasts = final.records(root, "G")
    links = measure.linked("G")
    lock = final.verify("G")
    baseline = _original()
    rows = []
    for row in lock["rows"]:
        key = row["case"]
        path = where / "inputs" / (key + ".json")
        require(digest(path) == decisions[key], "Edited suggestion.")
        saved = get(path)
        finding = saved["info"]
        candidate = (finding or {}).get("candidate")
        plan = _plan(key, forecasts[key, "workbench"]["plan"], finding)
        result = {}
        if plan:
            before = final.tree(root, lock, row)
            after = measure.after(root, "G", links[key])
            output = where / "runs" / (key + ".json")
            if execute and not output.exists():
                save(
                    output, projections.run(before, after, plan["spec"], plan["expected"], backend="macos")
                )
            result = get(output)
            measure.verify(result, plan, before, after)
        test = result.get("test") or {}
        if test:
            require(test["verified"], "Unverified test.")
        record = baseline[key].get("trial") or {}
        receipt = result.get("receipt", {}).get("sha256")
        rows.append(
            {
                "id": key,
                "action": baseline[key]["proposal"],
                "suggested": bool(candidate),
                "call_count": saved["usage"].get("calls", 0),
                "expected": contract.fingerprint(plan["expected"]) if plan and plan["expected"] else None,
                "lines": [candidate["line"], candidate["end"]] if candidate else None,
                "result": result.get("verdict", "abstained"),
                "receipt": receipt,
                "matches_characterization": bool(
                    receipt and receipt == (record.get("post") or {}).get("receipt")
                ),
                "tests": [test["replays"][s]["result"] for s in ("base", "target")] if test else [],
            }
        )
        print("Rechecked", key, flush=True)
    return {
        "scope": NOTE,
        "input": digest(G / "records.json"),
        "component": result_review.VERSION,
        "rows": rows,
    }


def check():
    card = get(CARD)
    require(
        card["scope"] == NOTE
        and card["input"] == digest(G / "records.json")
        and card["component"] == result_review.VERSION,
        "Recheck context changed.",
    )
    base = _original()
    require([r["id"] for r in card["rows"]] == list(base), "Case selection changed.")
    for row in card["rows"]:
        old = base[row["id"]]
        require(
            row["action"] == old["proposal"] and bool(row["receipt"]) == bool(old.get("trial")),
            "Different input.",
        )
        post = ((old.get("trial") or {}).get("post") or {}).get("receipt")
        require(
            row["matches_characterization"] == bool(post and post == row["receipt"]),
            "Incorrect post-hoc match.",
        )
        require(
            bool(row["lines"]) == row["suggested"] and (not row["suggested"] or row["expected"]),
            "Missing line evidence.",
        )
        if row["result"] == "changed_to_expected":
            require(row["tests"] == ["fail", "pass"] and row["expected"], "Invalid replay direction.")
        elif row["result"] == "abstained":
            require(not old.get("trial") and not row["tests"], "Invalid abstention.")
    rows = card["rows"]
    return {
        "reports": len(rows),
        "proposed": sum(bool(r["receipt"]) for r in rows),
        "offered": sum(r["suggested"] for r in rows),
        "fail_then_pass": sum(r["result"] == "changed_to_expected" for r in rows),
        "same_receipt_as_characterization": sum(r["matches_characterization"] for r in rows),
    }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["prepare", "run", "private", "check"])
    parser.add_argument("--workspace", type=Path, default=final.DEFAULT)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare(args.workspace)
        return
    if args.phase == "run":
        save(CARD, run(args.workspace, True))
    if args.phase == "private":
        require(run(args.workspace) == get(CARD), "Recorded evidence differs.")
    print("Development only", check())


if __name__ == "__main__":
    main()
