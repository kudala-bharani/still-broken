"""Frozen inputs, one pass and a sealed ledger for the separate editor field check."""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import os
from pathlib import Path
import platform
import sys

from benchmarks.repository.trial import digest, get, save, now, require
from stillbroken.intake import report_text
from workbench import contract, model
from . import predict as p, score, transfer as t
from .transfer_score import _answer, GOOD

BASE = p.HERE / "field"
PLAN, RECORDS, SUMMARY = (BASE / f"{k}.json" for k in ("plan", "records", "summary"))
INPUT = "editor-field"
OUTPUT = "field-predictions"
FILES = ("method.md", "counts.json", "manifest.json")
PRIVATE = ("reports.json", "labels.json", "precommit.json", "lock.json")


def policy():
    t.verify()
    names = (
        "benchmarks/assistance/field.py",
        "benchmarks/assistance/score.py",
        "benchmarks/assistance/transfer_score.py",
        "docs/editor-field-plan.md",
    )
    return {"transfer_plan": digest(t.LOCK), "sources": {k: digest(p.ROOT / k) for k in names}}


def _packet(root):
    source = root / INPUT
    return {
        **{k: digest(source / k) for k in FILES + PRIVATE},
        "second": digest(root / "editor-second/labels.json"),
    }


def _ids(n):
    require(type(n) is int and 1 <= n <= 40, "Unexpected sample size.")
    return [f"W{i:02}" for i in range(1, n + 1)]


def verify(root=None):
    plan = get(PLAN)
    require(plan["policy"] == policy(), "Field check sources changed.")
    require(all(digest(BASE / k) == plan["pins"][k] for k in FILES), "Public files changed.")
    if root:
        require(_packet(root) == plan["pins"], "Private packet changed.")
    rows = get(BASE / "manifest.json")
    keys = _ids(plan["n"])
    require([r["id"] for r in rows] == keys, "Field sample differs.")
    cases = [(r["repo"].lower(), r["number"]) for r in rows]
    previous = get(p.HERE / "issues.json")
    for path in [
        p.ROOT / "benchmarks/repository/public.json",
        *(p.ROOT / f"benchmarks/followup/{k}/public.json" for k in "DEFG"),
    ]:
        previous.extend(get(path)["cases"])
    require(
        len(set(cases)) == len(keys)
        and max(Counter(repo for repo, _ in cases).values()) <= 4
        and not set(cases).intersection((r["repo"].lower(), r["number"]) for r in previous),
        "Prior or duplicate issue or cap exceeded.",
    )
    require(
        len({r["sha256"] for r in rows}) == len(keys) and all(score._hash(r["sha256"]) for r in rows),
        "Missing or duplicate report hash.",
    )
    return plan


def _cases(root):
    rows = get(root / INPUT / "reports.json")
    for row, source in zip(rows, get(BASE / "manifest.json"), strict=True):
        require(
            set(row) == {"id", "title", "body", "call"}
            and row["id"] == source["id"]
            and all(type(v) is str for v in row.values()),
            "Unexpected field input.",
        )
        text = report_text({k: row[k] for k in ("title", "body")})
        require(sha256(text.encode()).hexdigest() == source["sha256"], "Issue text changed.")
        yield row["id"], text.replace("\r\n", "\n").replace("\r", "\n"), row["call"]


def predict(root):
    plan = verify(root)
    where = root / OUTPUT
    require(
        sys.platform == "darwin" and platform.python_version() == plan["python"] and model.installed(),
        "Use the pinned local runtime.",
    )
    require(not (where / "sealed.json").exists(), "Already sealed.")
    engine = model.LocalModel()
    hashes = {}
    try:
        engine.complete([{"role": "user", "content": "Reply with {}."}], tokens=12)
        for key, text, call in _cases(root):
            for arm in t.ARMS:
                path = where / f"{key}-{arm}.json"
                if not path.exists():
                    save(path, t._one(arm, text, call, engine))
                hashes[path.name] = digest(path)
    finally:
        engine.close()
    verify(root)
    save(where / "sealed.json", {"plan": digest(PLAN), "at": now(), "records": hashes})
    print("Sealed", len(hashes), "first decisions.")


def _label(row):
    try:
        return score._typed(row["expected"])
    except (RecursionError, ValueError, TypeError, OverflowError):
        return "unrepresentable"


def consensus(votes):
    if len(votes) != 2 or any(
        v is not None and v != "unrepresentable" and not score._hash(v) for v in votes
    ):
        raise ValueError("Invalid vote identity.")
    return votes[0] == votes[1] and "unrepresentable" not in votes


def build(root):
    plan = verify(root)
    where = root / OUTPUT
    seal = get(where / "sealed.json")
    keys = _ids(plan["n"])
    names = {f"{k}-{arm}.json" for k in keys for arm in t.ARMS}
    require(
        seal["plan"] == digest(PLAN)
        and seal["at"] >= plan["frozen"]
        and set(seal["records"]) == names
        and all(seal["records"][k] == digest(where / k) for k in names),
        "Decisions changed.",
    )
    readers = []
    for folder in (INPUT, "editor-second"):
        labels = get(root / folder / "labels.json")
        require([r["id"] for r in labels] == keys, "Invalid reviewer packet.")
        readers.append({r["id"]: _label(r) for r in labels})
    rows = []
    for key, text, call in _cases(root):
        votes = [reader[key] for reader in readers]
        target = votes[0] if consensus(votes) else None
        arms = {}
        for arm in t.ARMS:
            item = _answer(get(where / f"{key}-{arm}.json"), text, call, arm, target)
            del item["decision"]
            arms[arm] = item
        rows.append({"id": key, "call": contract.fingerprint(call), "votes": votes, "arms": arms})
    return {"plan": digest(PLAN), "seal": contract.fingerprint(seal), "at": seal["at"], "rows": rows}


def summarize(ledger):
    plan = verify()
    rows = ledger["rows"]
    require(
        ledger["plan"] == digest(PLAN)
        and score._hash(ledger["seal"])
        and ledger["at"] >= plan["frozen"]
        and [r["id"] for r in rows] == _ids(plan["n"]),
        "Invalid record seal.",
    )
    flags = []
    for row in rows:
        require(set(row["arms"]) == set(t.ARMS) and score._hash(row["call"]), "Incomplete comparisons.")
        votes = row["votes"]
        resolved = consensus(votes)
        results = {}
        for arm, data in row["arms"].items():
            mode = "rules" if arm == "rules" else "local"
            results[arm] = score.decision(
                {"resolved": resolved, "target": votes[0] if resolved else None, "arms": {mode: data}}, mode
            )
        flags.append(results)
    support = [row for row in rows if consensus(row["votes"])]
    totals = {}
    for arm in t.ARMS:
        counts = Counter(item[arm] for item in flags)
        numbers = {
            k: counts[k] for k in ("exact", "wrong_value", "missed", "blank", "overreach", "unresolved")
        }
        numbers["offered"] = sum(row["arms"][arm]["guess"] is not None for row in rows)
        numbers["unverified"] = (
            numbers["offered"] - numbers["exact"] - numbers["wrong_value"] - numbers["overreach"]
        )
        for k in ("calls", "input_tokens", "output_tokens", "errors", "rejections"):
            numbers[k] = sum(r["arms"][arm][k] for r in rows)
        totals[arm] = numbers
    paired = {}
    for other in t.ARMS[:-1]:
        count = Counter(
            (item["local"] in GOOD) - (item[other] in GOOD)
            for item in flags
            if item["local"] != "unresolved"
        )
        paired[other] = {"win": count[1], "tie": count[0], "loss": count[-1]}
    return {
        "ledger": contract.fingerprint(ledger),
        "n": len(rows),
        "resolved": len(support),
        "positive": sum(row["votes"][0] is not None for row in support),
        "unrepresentable": sum("unrepresentable" in row["votes"] for row in rows),
        "totals": totals,
        "paired": paired,
    }


def check():
    table = summarize(get(RECORDS))
    require(table == get(SUMMARY), "Published field results differ.")
    return table


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("phase", choices=("freeze", "run", "build", "private", "check"))
    cli.add_argument("--workspace", type=Path, default=p.DEFAULT)
    args = cli.parse_args()
    root = args.workspace
    if args.phase == "freeze":
        for key in FILES:
            require(digest(BASE / key) == digest(root / INPUT / key), "Copy only the sealed public files.")
        n = len(get(BASE / "manifest.json"))
        save(
            PLAN,
            {
                "policy": policy(),
                "pins": _packet(root),
                "n": n,
                "python": platform.python_version(),
                "frozen": now(),
            },
        )
        print("Locked", verify(root)["n"], "reports.")
        return
    if args.phase == "run":
        predict(root)
        return
    if args.phase == "build":
        ledger = build(root)
        table = summarize(ledger)
        save(RECORDS, ledger)
        save(SUMMARY, table)
    elif args.phase == "private":
        require(get(RECORDS) == build(root), "Private records differ.")
    print(check())


if __name__ == "__main__":
    main()
