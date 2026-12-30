"""Recompute complete-pair accuracy, including the decisions and cited evidence."""

from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json

from benchmarks.repository.trial import get, save, require, digest
from workbench import contract
from . import score, transfer as t

HERE = t.first.HERE
LEDGER = HERE / "transfer-records.json"
REPORT = HERE / "transfer-summary.json"
GOOD = {"exact", "blank"}


def _collect(root):
    seal = t.sealed(root)
    return {"seal": seal, "records": {name: get(root / "transfer" / name) for name in seal["records"]}}


def _stamp(value):
    text = json.dumps(value, allow_nan=False, ensure_ascii=False, indent=2) + "\n"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _labels(source):
    labels = get(source / "labels.json")
    truth = {r["id"]: r for r in labels}
    require(len(truth) == len(labels) and set(truth) == set(t.IDS), "Unexpected labels.")
    counts = Counter(row["expected"]["kind"] if row["expected"] else None for row in labels)
    require(counts == {"value": 31, "exception": 9, None: 40}, "Unexpected mix.")
    pairs = defaultdict(list)
    for r in labels:
        pairs[r["pair"]].append(r["expected"] is None)
    require(
        len(pairs) == 40 and all(sorted(p) == [False, True] for p in pairs.values()),
        "Each pair needs one positive and one negative.",
    )
    return truth


def _answer(raw, text, call, arm, target):
    info = raw["info"]
    route = (info or {}).get("route")
    require(
        not info or (route in {"model", "rules"} and (route == "rules" or arm != "rules")),
        "Unexpected model use.",
    )
    mode = "rules" if arm == "rules" or route == "rules" else "local"
    answer = score._answer(raw, text, call, mode)
    result = score.decision({"target": target, "resolved": True, "arms": {mode: answer}}, mode)
    return {**answer, "decision": result}


def summarize(ledger, source):
    lock = t.verify()
    t.packet(source)
    seal, records = ledger["seal"], ledger["records"]
    expected = {f"{key}-{arm}.json" for key in t.IDS for arm in t.ARMS}
    require(
        seal["at"] >= lock["frozen"]
        and seal["plan"] == digest(t.LOCK)
        and set(records) == set(seal["records"]) == expected
        and all(_stamp(value) == seal["records"][k] for k, value in records.items()),
        "Incomplete or edited decisions.",
    )
    truth = _labels(source)
    grouped = defaultdict(dict)
    answers = defaultdict(list)
    rows = []
    for key, text, call in t.cases(source):
        pair = truth[key]["pair"]
        target = score._typed(truth[key]["expected"])
        decisions = {}
        for arm in t.ARMS:
            answer = _answer(records[f"{key}-{arm}.json"], text, call, arm, target)
            answers[arm].append(answer)
            decisions[arm] = answer["decision"]
        grouped[pair][key] = decisions
        rows.append(decisions)
    pairs = {
        p: {arm: all(r[arm] in GOOD for r in cases.values()) for arm in t.ARMS}
        for p, cases in sorted(grouped.items())
    }
    totals = {}
    for arm, items in answers.items():
        counts = Counter(a["decision"] for a in items)
        table = {k: counts[k] for k in ("exact", "wrong_value", "overreach", "blank", "missed")}
        table["offered"] = sum(a["guess"] is not None for a in items)
        table["complete_pairs"] = sum(p[arm] for p in pairs.values())
        for k in ("calls", "input_tokens", "output_tokens", "errors", "rejections"):
            table[k] = sum(a[k] for a in items)
        totals[arm] = table
    vs = {}
    for other in t.ARMS[:-1]:
        votes = Counter((row["local"] in GOOD) - (row[other] in GOOD) for row in rows)
        vs[other] = {"win": votes[1], "tie": votes[0], "loss": votes[-1]}
    return {
        "ledger": contract.fingerprint(ledger),
        "samples": len(rows),
        "pairs": len(pairs),
        "totals": totals,
        "local_vs": vs,
        "decisions": dict(sorted(grouped.items())),
        "complete": pairs,
    }


def check():
    table = summarize(get(LEDGER), HERE / "pairs")
    require(table == get(REPORT), "Published results differ.")
    return table


def report(phase, root, source):
    if phase in ("build", "score"):
        ledger = _collect(root)
        table = summarize(ledger, source)
        if phase == "build":
            save(LEDGER, ledger)
            save(REPORT, table)
    else:
        if phase == "private":
            require(get(LEDGER) == _collect(root), "Original decisions differ.")
        table = check()
    for arm, values in table["totals"].items():
        print(arm, values)
    print("Local vs", table["local_vs"])
