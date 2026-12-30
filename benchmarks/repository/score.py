"""Create the local, metadata-only results and verify all published denominators offline."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform

from workbench import experiment, probe_worker
from workbench.contract import identity, fingerprint

from . import audit, localize, measure, outcomes, review, trial
from .trial import ARMS, HERE, ROOT, digest, get, metadata, require

LEDGER = HERE / "records.json"
SUMMARY = HERE / "public.json"
LOCKS = (
    "predictions.lock.json",
    "review/relevance/labels.lock.json",
    "measurements.lock.json",
    "review/symptom/labels.lock.json",
    "characterization.lock.json",
    "review/upstream/labels.lock.json",
)
DETAIL = {
    probe_worker.UNSUPPORTED: "unsupported",
    probe_worker.IMPORT: "import",
    probe_worker.SYMBOL: "api",
    probe_worker.METHOD: "api",
    probe_worker.ARGUMENTS: "arguments",
    probe_worker.RUNTIME: "runtime",
    probe_worker.CONSTRUCTOR: "constructor",
    probe_worker.UNAVAILABLE: "unavailable",
    "The indexed call is unavailable on the comparison.": "api",
    "Invalid request.": "invalid",
    "Invalid snapshot.": "invalid",
}


def opaque(value):
    return hashlib.sha256(identity(value)).hexdigest() if value is not None else None


def attempt(row):
    observed = experiment._outcome(row)
    if observed:
        return opaque(observed)
    if row["status"] in ("cancelled", "timeout", "unavailable"):
        return row["status"]
    return DETAIL.get(row.get("detail"), "unobserved")


def projection(item):
    sides = ["base", "target"] if item["target"] is not None else ["base"]
    return {
        "expected": opaque(item["receipt"]["expected"]),
        "observations": [[attempt(r) for r in item[name]["attempts"]] for name in sides],
        "tests": [item["test"]["replays"][s]["result"] for s in sides] if item["test"] else [],
        "receipt": item["receipt"]["sha256"],
    }


def record(key, pred, readings, direct, visible, post, upstream):
    obj = pred[key]
    usage = obj.get("usage", {})
    require(usage.get("api_fee_usd", 0) == 0, "Unexpected external charge.")
    result = {
        "status": obj["status"],
        "need": obj.get("need"),
        "route": obj.get("route"),
        "elapsed_ms": obj.get("elapsed_ms"),
        "usage": {k: usage.get(k, 0) for k in outcomes.USAGE},
        "proposal": fingerprint(obj),
    }
    plan = obj["plan"]
    if plan:
        item = readings[key]
        result["trial"] = {
            "execution": review.unique_id(key[0], plan),
            "api": plan["name"],
            "origin": plan["origin"],
            **projection(item),
            "probes": item["probes"],
            "elapsed_ms": item["elapsed_ms"],
            "direct": [v["direct"] for v in direct[key]],
            "endorsement": [v["expectation"] for v in direct[key]],
            "symptom": [v["visible"] for v in visible.get(key, [])],
            "post": projection(post[key]) if key in post else None,
            "upstream": upstream.get(key, []),
        }
        require(item["receipt"]["expected"] == plan["expected"], "Expectation changed.")
    return result


def inputs(root):
    """Build only from sealed input layers, ignoring any exploratory work in the same checkout."""
    lock = trial.verify()
    pred = review.proposals(root)
    readings = measure.measurements_for(root)
    direct = review.ballots(root, "relevance")
    visible = review.ballots(root, "symptom")
    post = measure.characterize(root)
    upstream = audit.answers(root)
    pairs = measure.link_index()
    rows = []
    for row in lock["rows"]:
        case = row["case"]
        arms = {a: record((case, a), pred, readings, direct, visible, post, upstream) for a in ARMS}
        data = {"case": case, "arms": arms}
        if case in pairs:
            link = pairs[case]
            before = trial.open_tree(root, lock, row)
            after = measure.merged(root, link)
            data["locations"] = localize.rank_evidence(root, case, link, before, after)
        rows.append(data)
    stamps = {}
    for name in LOCKS:
        path = root / "trial" / name
        obj = get(path)
        stamps[name] = {"sha256": digest(path), "at": obj.get("at", obj.get("sealed_at"))}
    out = {
        "schema": 1,
        "trial": digest(trial.LOCK),
        "links": digest(measure.LINKS),
        "locks": stamps,
        "execution": {
            "python": platform.python_version(),
            "backend": "macos",
            "model": lock["model"],
            "revision": lock["revision"],
        },
        "measurements": get(root / "trial/measurements.lock.json")["targets"],
        "votes": {
            phase: len(get(root / "trial/review" / phase / "key.json")["groups"])
            for phase in (*review.PHASES, "upstream")
        },
        "rows": rows,
    }
    return out


def summarize(ledger):
    lock = trial.verify()
    require(ledger["schema"] == 1 and ledger["trial"] == digest(trial.LOCK), "Unexpected protocol.")
    require(ledger["links"] == digest(measure.LINKS), "Unexpected references.")
    require(
        ledger["execution"]
        == {
            "python": lock["python"],
            "backend": "macos",
            "model": lock["model"],
            "revision": lock["revision"],
        },
        "Execution environment differs.",
    )
    stamps = ledger["locks"]
    require(
        set(stamps) == set(LOCKS) and all(outcomes.is_hash(x["sha256"]) for x in stamps.values()),
        "Missing seals.",
    )
    order = [lock["frozen_at"], *[stamps[name]["at"] for name in LOCKS[:4]]]
    require(
        order == sorted(order) and all(stamps[f]["at"] >= order[-1] for f in LOCKS[4:]),
        "Review phases out of order.",
    )
    pairs = measure.link_index()
    require(set(pairs) == set(ledger["measurements"]), "Incomplete merge snapshot coverage.")
    for case, link in pairs.items():
        target = ledger["measurements"][case]
        require(link["merge"] == target["commit"] and outcomes.is_hash(target["digest"]), "Changed target.")
    rows = ledger["rows"]
    groups = outcomes.aggregate(rows, pairs)
    details = []
    repeats = {}
    for row, input_row, (case, info) in zip(rows, lock["rows"], metadata(), strict=True):
        require(row["case"] == case, "Changed case order.")
        link = pairs.get(case)
        cards = {}
        for arm, obj in row["arms"].items():
            require(outcomes.is_hash(obj["proposal"]), "Bad prediction digest.")
            if info["skip"]:
                require(obj["status"] == "withheld" and not obj.get("trial"), "Withheld item ran.")
            score = outcomes.decision(obj, link is not None)
            item = obj.get("trial")
            card = {
                "reason": score["reason"],
                "need": obj["need"],
                "status": obj["status"],
                "elapsed_ms": obj["elapsed_ms"],
            }
            if item:
                key = (case, item["execution"])
                require(
                    item == repeats.setdefault(key, item)
                    or {k: v for k, v in item.items() if k != "origin"}
                    == {k: v for k, v in repeats[key].items() if k != "origin"},
                    "Identical submissions received inconsistent treatment.",
                )
                card.update(
                    api=item["api"],
                    origin=item["origin"],
                    tests=item["tests"],
                    direct=item["direct"],
                    endorsement=item["endorsement"],
                    symptom=item["symptom"],
                    stable=score["stable"],
                    changed=score["changed"],
                    visible=score["visible"],
                    red_green=score["red_green"],
                    characterized=score["characterized"],
                    upstream=item["upstream"],
                )
            cards[arm] = card
        details.append(
            {
                "case": case,
                "url": info["url"],
                "repo": info["repo"],
                "number": info["number"],
                "created": info["created_at"][:10],
                "revision": input_row["revision"],
                **(
                    {"pr": link["pr"], "merge": link["merge"], "assertion": link["assertions"][0]}
                    if link
                    else {}
                ),
                "arms": cards,
            }
        )
    return {
        "schema": 1,
        "record_digest": fingerprint(ledger),
        "trial": ledger["trial"],
        "frozen": lock["frozen_at"],
        "paired_at": stamps[LOCKS[0]]["at"],
        "execution": ledger["execution"],
        "versions": lock["versions"],
        "reviews": ledger["votes"],
        "distinct_runs": len(repeats),
        "groups": groups,
        "cases": details,
    }


def verify(ledger_path=None, summary_path=None):
    summary = summarize(get(ledger_path or LEDGER))
    require(
        fingerprint(summary) == fingerprint(get(summary_path or SUMMARY)), "Summary does not reproduce."
    )
    return summary


def print_table(summary):
    print("Verified 107 rows, four arms and separate denominators.")
    for key, group in summary["groups"].items():
        print(key, group["n"], "reports")
        for arm, row in group["arms"].items():
            print(
                f"{arm:10}",
                ", ".join(
                    f"{k} {row[k]}"
                    for k in (
                        "proposed",
                        "stable",
                        "primary",
                        "visible",
                        "red_green",
                        "characterized",
                        "upstream_exact",
                        "planner_errors",
                    )
                ),
            )
        print(
            "Paired wins / ties / losses",
            {arm: (row["win"], row["tie"], row["loss"]) for arm, row in group["paired"].items()},
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "build", "private"), default="check", nargs="?")
    parser.add_argument("--workspace", type=Path, default=ROOT / ".work/flagship")
    parser.add_argument(
        "--output", type=Path, help="Separate result folder for an independent replication."
    )
    args = parser.parse_args()
    ledger_path = args.output / LEDGER.name if args.output else LEDGER
    summary_path = args.output / SUMMARY.name if args.output else SUMMARY
    if args.mode != "check":
        measure.recheck(args.workspace)
        ledger = inputs(args.workspace)
        summary = summarize(ledger)
        if args.mode == "build":
            require(
                not ledger_path.exists() and not summary_path.exists(),
                "Refusing to overwrite an existing trial. Choose a fresh --output folder.",
            )
            ledger_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            for file, obj in ((ledger_path, ledger), (summary_path, summary)):
                payload = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
                with file.open("x", encoding="utf-8") as stream:
                    stream.write(payload)
        else:
            require(fingerprint(ledger) == fingerprint(get(ledger_path)), "Private records differ.")
    print_table(verify(ledger_path, summary_path))


if __name__ == "__main__":
    main()
