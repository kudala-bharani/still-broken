"""Score sealed suggestions. Use separate denominators for synthetic and real reports."""

from __future__ import annotations

import argparse
from collections import Counter
import os
from pathlib import Path
import re

from benchmarks.repository.trial import digest, get, require, save
from workbench import contract, service
from . import predict as p

LEDGER = p.HERE / "records.json"
REPORT = p.HERE / "summary.json"


def _quote(source, text):
    n, end = source["line"], source["end"]
    lines = text.split("\n")
    require(type(n) is int and type(end) is int and 1 <= n <= end <= len(lines), "Bad line evidence.")
    require(
        0 < len(source["quote"]) <= 1200 and "\n".join(lines[n - 1 : end]) == source["quote"],
        "Wrong quotation.",
    )
    return [n, end]


def _typed(value):
    if value is None:
        return None
    require(value["kind"] in ("value", "exception"), "Unsupported outcome kind.")
    result = service.requested(value)
    return contract.fingerprint(result)


def _answer(record, text, call, arm):
    info = record["info"]
    usage = record["usage"]
    if info:
        require(
            info["call"] == call and info["route"] == ("rules" if arm == "rules" else "model"),
            "Call or route differs.",
        )
        require(info["state"] in ("offered", "unclear", "unavailable"), "Unknown suggestion state.")
    offered = info and info.get("candidate")
    require(bool(offered) == bool(info and info["state"] == "offered"), "Inconsistent suggestion.")
    return {
        "guess": _typed(offered),
        "lines": _quote(offered, text) if offered else None,
        "ms": info["elapsed_ms"] if info else None,
        **{k: usage.get(k, 0) for k in ("calls", "input_tokens", "output_tokens", "errors", "rejections")},
    }


def build(root):
    seal = p.sealed(root)
    rows = []
    where = root / "assistance"
    for kind in seal["groups"]:
        labels = p.packet(root, kind, "labels.json")
        truth = {r["id"]: r["expected"] for r in labels}
        require(len(labels) == len(truth) and set(truth) == set(p.ids(kind)), "Label mismatch.")
        for key, text, call in p.cases(root, kind):
            label = truth[key]
            try:
                target = _typed(label)
                resolved = True
            except (ValueError, TypeError, RecursionError, OverflowError):
                target = None
                resolved = False
            results = {arm: _answer(get(where / f"{key}-{arm}.json"), text, call, arm) for arm in p.ARMS}
            rows.append(
                {
                    "id": key,
                    "set": kind,
                    "call": contract.fingerprint(call),
                    "target": target,
                    "resolved": resolved,
                    "arms": results,
                }
            )
    return {
        "plan": digest(p.LOCK),
        "seal": contract.fingerprint(seal),
        "at": seal["at"],
        "groups": seal["groups"],
        "rows": rows,
    }


def _hash(value):
    return type(value) is str and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def decision(row, mode):
    gold, arm = row["target"], row["arms"][mode]
    guess = arm["guess"]
    for stamp in (gold, guess):
        require(stamp is None or _hash(stamp), "Result identity malformed.")
    require((arm["lines"] is None) == (guess is None), "Missing quotation coordinates.")
    if guess:
        start, end = arm["lines"]
        require(type(start) is int and type(end) is int and 1 <= start <= end, "Invalid coordinates.")
    require(
        all(
            type(arm[x]) is int and arm[x] >= 0
            for x in ("calls", "input_tokens", "output_tokens", "errors", "rejections")
        ),
        "Invalid usage.",
    )
    require(
        arm["calls"] <= int(mode == "local")
        and arm["output_tokens"] <= arm["calls"] * p.intent_review.LIMIT,
        "Unexpected inference.",
    )
    if not row["resolved"]:
        return "unresolved"
    if gold is None:
        return "overreach" if guess else "blank"
    if guess is None:
        return "missed"
    return "exact" if guess == gold else "wrong_value"


def summarize(ledger):
    lock = p.verify()
    groups = ledger["groups"]
    require(groups in (list(p.SETS), ["synthetic"]), "Unexpected samples.")
    require(
        ledger["plan"] == digest(p.LOCK) and _hash(ledger["seal"]) and ledger["at"] >= lock["frozen"],
        "Invalid source seal.",
    )
    rows = ledger["rows"]
    require([r["id"] for r in rows] == [key for k in groups for key in p.ids(k)], "Missing study inputs.")
    summary = {"ledger": contract.fingerprint(ledger), "sets": {}}
    for kind in groups:
        group = [r for r in rows if r["set"] == kind]
        require(
            [r["id"] for r in group] == p.ids(kind)
            and all(
                set(r["arms"]) == set(p.ARMS) and _hash(r["call"]) and type(r["resolved"]) is bool
                for r in group
            ),
            "Incomplete comparisons.",
        )
        panel = {
            "n": len(group),
            "positive": sum(r["target"] is not None for r in group),
            "abstain": sum(r["target"] is None and r["resolved"] for r in group),
        }
        flags = [{m: decision(r, m) for m in p.ARMS} for r in group]
        for mode in p.ARMS:
            outcomes = Counter(r[mode] for r in flags)
            metrics = {
                k: outcomes[k]
                for k in ("exact", "wrong_value", "overreach", "blank", "missed", "unresolved")
            }
            metrics["offered"] = sum(r["arms"][mode]["guess"] is not None for r in group)
            metrics["wrong"] = metrics["overreach"] + metrics["wrong_value"]
            for key in ("calls", "input_tokens", "output_tokens", "errors", "rejections"):
                metrics[key] = sum(r["arms"][mode][key] for r in group)
            panel[mode] = metrics
        good = ("exact", "blank")
        outcomes = Counter(
            {0: "tie", 1: "win", -1: "loss"}[(r["local"] in good) - (r["rules"] in good)] for r in flags
        )
        panel["paired"] = {k: outcomes[k] for k in ("win", "tie", "loss")}
        summary["sets"][kind] = panel
    return summary


def check():
    for name, stamp in p.PINS["synthetic"].items():
        require(digest(p.HERE / "synthetic" / name) == stamp, "Synthetic packet changed.")
    require(digest(p.HERE / "issues.json") == p.PINS["reports"]["manifest.json"], "Issue list changed.")
    rows = get(LEDGER)["rows"]
    labels = {r["id"]: _typed(r["expected"]) for r in get(p.HERE / "synthetic" / "labels.json")}
    inputs = get(p.HERE / "synthetic" / "reports.json")
    for row, item in zip((r for r in rows if r["set"] == "synthetic"), inputs, strict=True):
        key = item["id"]
        require(
            row["id"] == key
            and row["target"] == labels[key]
            and row["resolved"]
            and row["call"] == contract.fingerprint(item["call"]),
            "Labels or calls changed.",
        )
    report = summarize(get(LEDGER))
    require(report == get(REPORT) and set(report["sets"]) == set(p.SETS), "Published summary differs.")
    return report


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("build", "private", "check", "synthetic"))
    parser.add_argument("--workspace", type=Path, default=p.DEFAULT)
    args = parser.parse_args()
    if args.phase == "build":
        ledger = build(args.workspace)
        report = summarize(ledger)
        save(LEDGER, ledger)
        save(REPORT, report)
    elif args.phase == "private":
        require(get(LEDGER) == build(args.workspace), "Sealed decisions differ.")
    elif args.phase == "synthetic":
        report = summarize(build(args.workspace))
        print(report["sets"]["synthetic"])
        return
    for group, table in check()["sets"].items():
        print(group, table["n"], "reports", table["paired"])
        for arm in p.ARMS:
            score = table[arm]
            print(
                arm,
                score["exact"],
                "exact,",
                score["wrong"],
                "wrong,",
                score["blank"],
                "correctly blank,",
                score["missed"],
                "missed,",
                score["unresolved"],
                "unresolved.",
            )


if __name__ == "__main__":
    main()
