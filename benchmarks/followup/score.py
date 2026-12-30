"""Recompute five-way paired results from a compact per-issue record."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform

from benchmarks.repository import audit, outcomes, review, score
from benchmarks.repository.trial import digest, get, require
from workbench.contract import fingerprint
from . import measure, final as p


def _links(group):
    return p.folder(group) / "linked.json"


def build(root, group):
    where = p.directory(root, group)
    lock = p.verify(group)
    pred = p.records(root, group)
    relevant = review.ballots(where, "relevance")
    visible = review.ballots(where, "symptom")
    upstream = audit.answers(where)
    readings = measure.measurements(root, group, validate=True)
    post = measure.measurements(root, group, post=True, validate=True)
    require(set(relevant) == set(upstream) == set(readings), "Reviews cover different operations.")
    rows = []
    for row in lock["rows"]:
        key = row["case"]
        items = {
            a: score.record((key, a), pred, readings, relevant, visible, post, upstream)
            for a in p.arms(group)
        }
        rows.append({"case": key, "arms": items})

    def path(name):
        return where / "trial" / name

    clocks = {name: {"at": get(path(name))["at"], "sha256": digest(path(name))} for name in score.LOCKS}
    trees = get(path("measurements.lock.json"))["trees"]
    require(trees == get(path("characterization.lock.json"))["trees"], "A later revision changed.")
    return {
        "schema": 1,
        "group": group,
        "plan": digest(p.folder(group) / "plan.json"),
        "references": digest(_links(group)),
        "execution": {
            "python": platform.python_version(),
            "backend": "macos",
            "model": lock["policy"]["model"],
            "revision": lock["policy"]["revision"],
        },
        "locks": clocks,
        "trees": trees,
        "rows": rows,
        "reviews": {
            phase: len(get(path("review/" + phase + "/key.json"))["groups"])
            for phase in (*review.PHASES, "upstream")
        },
    }


def decision(record):
    # Retain the same calculations as the original trial, while making
    # a verified red/green assertion the primary endpoint for this trial.
    flags = outcomes.decision(record, True)
    flags["relevant_change"] = flags["primary"]
    flags["primary"] = flags["red_green"]
    if flags["relevant_change"] and not flags["primary"]:
        flags["reason"] = "no_prediction" if not flags["expectation"] else "direction"
    return flags


def counts(items, group="D"):
    arms = {}
    flags = [{a: decision(row["arms"][a]) for a in p.arms(group)} for row in items]
    for arm in p.arms(group):
        scores = [entry[arm] for entry in flags]
        arm_info = outcomes.arm_stats([r["arms"][arm] for r in items], scores)
        arm_info.update(
            relevant_change=sum(int(s["relevant_change"]) for s in scores),
            primary_visible=sum(int(s["primary"] and s["visible"]) for s in scores),
            primary_exact=sum(int(s["primary"] and s["upstream_exact"]) for s in scores),
        )
        arms[arm] = arm_info
    return {
        "n": len(items),
        "arms": arms,
        "paired": {a: outcomes.paired(flags, a) for a in p.arms(group) if a != "workbench"},
    }


def summarize(group, record):
    lock = p.verify(group)
    require(
        record["schema"] == 1
        and record["group"] == group
        and record["plan"] == digest(p.folder(group) / "plan.json")
        and record["references"] == digest(_links(group)),
        "Different inputs.",
    )
    require(
        record["execution"]
        == {
            "python": lock["python"],
            "backend": "macos",
            "model": lock["policy"]["model"],
            "revision": lock["policy"]["revision"],
        },
        "Different runner.",
    )
    clocks = record["locks"]
    require(
        set(clocks) == set(score.LOCKS) and all(outcomes.is_hash(r["sha256"]) for r in clocks.values()),
        "Missing lock digests.",
    )
    order = [lock["frozen_at"], *(clocks[n]["at"] for n in score.LOCKS[:4])]
    require(
        order == sorted(order) and all(clocks[n]["at"] >= order[-1] for n in score.LOCKS[4:]),
        "Trial stages out of order.",
    )
    links = measure.linked(group)
    require(set(links) == set(record["trees"]), "Missing revision.")
    cases = []
    checks = {}
    for info, item in zip(lock["rows"], record["rows"], strict=True):
        key = info["case"]
        link = links[key]
        target = record["trees"][key]
        require(item["case"] == key and set(item["arms"]) == set(p.arms(group)), "Missing paired arm.")
        require(link["merge"] == target["commit"] and outcomes.is_hash(target["digest"]), "Wrong target.")
        details = {}
        for arm, entry in item["arms"].items():
            flags = decision(entry)
            require(outcomes.is_hash(entry["proposal"]), "No first record.")
            require(
                entry["status"]
                in (
                    "ok",
                    "model_error",
                    "timeout",
                    "agent_error",
                    "protocol_error",
                    "unavailable",
                    "step_limit",
                    "worker_error",
                    "withheld",
                    "invalid",
                ),
                "Unrecognized planning status.",
            )
            card = {
                "status": entry["status"],
                "reason": flags["reason"],
                "need": entry.get("need"),
                "elapsed_ms": entry["elapsed_ms"],
            }
            trial = entry.get("trial")
            if trial:
                ident = trial["execution"]
                data = {k: v for k, v in trial.items() if k != "origin"}
                require(
                    checks.setdefault(ident, data) == data, "Equivalent submissions treated differently."
                )
                card.update(
                    {
                        k: trial[k]
                        for k in ("api", "origin", "tests", "direct", "endorsement", "symptom", "upstream")
                    }
                )
                card.update(
                    {
                        k: flags[k]
                        for k in (
                            "stable",
                            "changed",
                            "relevant_change",
                            "red_green",
                            "visible",
                            "characterized",
                            "supported",
                        )
                    }
                )
            details[arm] = card
        cases.append(
            {
                "case": key,
                "url": info["url"],
                "repo": info["repo"],
                "number": info["number"],
                "created": info["created_at"][:10],
                "revision": info["base"],
                "merge": link["merge"],
                "pr": link["pr"],
                "assertion": link["assertions"][0],
                "partial": lock["trees"][key]["truncated"] or target["truncated"],
                "arms": details,
            }
        )
    return {
        "schema": 1,
        "group": group,
        "plan": record["plan"],
        "record_digest": fingerprint(record),
        "frozen": lock["frozen_at"],
        "paired_at": order[1],
        "execution": record["execution"],
        "reviews": record["reviews"],
        "distinct_runs": len(checks),
        "summary": counts(record["rows"], group),
        "cases": cases,
    }


def verify(group, folder=None):
    folder = folder or p.folder(group)
    summary = summarize(group, get(folder / "records.json"))
    require(
        fingerprint(summary) == fingerprint(get(folder / "public.json")),
        "Public totals differ from decisions.",
    )
    return summary


def table(summary):
    group = summary["group"]
    panel = summary["summary"]
    print("Verified group", summary["group"], "with", panel["n"], "paired reports.")
    names = (
        "proposed",
        "stable",
        "relevant_change",
        "visible",
        "primary",
        "primary_visible",
        "primary_exact",
        "planner_errors",
    )
    print(" " * 10, *names)
    for arm in p.arms(group):
        print(f"{arm:10}", *(panel["arms"][arm][name] for name in names))
    print(
        "Paired wins / ties / losses",
        {a: (row["win"], row["tie"], row["loss"]) for a, row in panel["paired"].items()},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("group", choices=p.STUDIES)
    parser.add_argument("mode", choices=["build", "private", "check"])
    parser.add_argument("--workspace", type=Path, default=p.DEFAULT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    destination = args.output or p.folder(args.group)
    if args.mode != "check":
        record = build(args.workspace, args.group)
        public = summarize(args.group, record)
        ledger = destination / "records.json"
        summary = destination / "public.json"
        if args.mode == "build":
            require(
                not ledger.exists() and not summary.exists(),
                "Refusing to replace results. Choose a new --output directory.",
            )
            destination.mkdir(mode=0o700, parents=True, exist_ok=True)
            for file, data in ((ledger, record), (summary, public)):
                with file.open("x", encoding="utf-8") as stream:
                    json.dump(data, stream, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
                    stream.write("\n")
        else:
            require(fingerprint(record) == fingerprint(get(ledger)), "Private data no longer matches.")
    table(verify(args.group, destination))


if __name__ == "__main__":
    main()
