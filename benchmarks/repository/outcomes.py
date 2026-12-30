"""Public scoring rules. No inference, networking, checkout or API key required."""

from __future__ import annotations

from collections import Counter
import math
import re
from statistics import median

from . import localize
from .trial import ARMS, require

USAGE = (
    "calls",
    "input_tokens",
    "output_tokens",
    "model_ms",
    "errors",
    "rejections",
    "dropped_expectations",
)
VOTES = {"yes", "no", "unclear"}
INVALID = {
    "unavailable",
    "import",
    "arguments",
    "api",
    "constructor",
    "runtime",
    "unsupported",
    "timeout",
    "invalid",
    "cancelled",
    "unobserved",
}
METRICS = (
    "proposed",
    "executed",
    "endorsed",
    "stable",
    "changed",
    "relevant",
    "relevant_stable",
    "primary",
    "visible",
    "expectation",
    "supported",
    "verified",
    "red_green",
    "characterized",
    "upstream_input",
    "upstream_exact",
    "relevance_split",
    "expectation_split",
    "symptom_split",
)
NORMAL = {"ok", "step_limit", "withheld"}


def is_hash(text):
    return type(text) is str and bool(re.fullmatch("[a-f0-9]{64}", text))


def observed(attempts):
    require(len(attempts) == 2 and all(is_hash(s) or s in INVALID for s in attempts), "Bad attempts.")
    if attempts[0] == attempts[1] and is_hash(attempts[0]):
        return attempts[0]
    return None


def failure(attempts):
    return next((s for s in attempts if s in INVALID), "unstable")


def check_votes(votes, allowed):
    require(type(votes) is list and len(votes) == 2 and all(v in allowed for v in votes), "Missing votes.")
    return votes == ["yes", "yes"]


def decision(record, linked):
    """Compute every success from the first proposal, votes and independent worker receipts."""
    score = {key: False for key in METRICS}
    trial = record.get("trial")
    if trial is None:
        if record["status"] == "withheld":
            reason = "withheld"
        elif record["status"] == "step_limit":
            reason = "budget"
        elif record["status"] != "ok":
            reason = "planner_error"
        else:
            reason = "abstained"
        return {**score, "reason": reason}
    require(record["status"] != "withheld", "Withheld report has a candidate.")
    require(is_hash(trial["execution"]) and is_hash(trial["receipt"]), "Missing audit identity.")
    proposed = trial["expected"]
    require(proposed is None or is_hash(proposed), "Bad expectation.")
    direct = check_votes(trial["direct"], VOTES)
    supported = check_votes(trial["endorsement"], VOTES if proposed else {"absent"})
    endorsed = direct and (not proposed or supported)
    readings = trial["observations"]
    require(len(readings) == (2 if linked else 1), "Incorrect snapshot count.")
    values = list(map(observed, readings))
    measured = all(values)
    verified = False
    if proposed and measured:
        replays = trial["tests"]
        require(len(replays) == len(values), "Missing test results.")
        for replay, val in zip(replays, values, strict=True):
            require(
                replay in ("inconclusive", "pass" if val == proposed else "fail"),
                "Generated test and typed measurements disagree.",
            )
        verified = "inconclusive" not in replays
    else:
        require(not trial["tests"], "Unexpected test.")
    stable = bool(measured and (not proposed or verified))
    changed = bool(stable and linked and values[0] != values[1])
    visible = False
    if stable:
        visible = check_votes(trial["symptom"], VOTES)
    else:
        require(not trial["symptom"], "Inconclusive candidate has a symptom vote.")
    primary = bool(endorsed and (changed if linked else stable))
    exact = upstream = False
    if linked:
        inputs, expected = trial["upstream"]
        require(inputs in VOTES and expected in (VOTES if proposed else {"absent"}), "Bad upstream audit.")
        upstream = inputs == "yes"
        exact = upstream and expected == "yes"
    else:
        require(not trial["upstream"], "Unexpected link.")
    secondary = trial["post"]
    if changed and not supported:
        require(secondary and len(secondary["observations"]) == 2, "Missing post-selected replay.")
        post_values = list(map(observed, secondary["observations"]))
        require(secondary["expected"] == values[1], "Characterization must use the later observed output.")
        characterized = bool(direct and post_values == values and secondary["tests"] == ["fail", "pass"])
    else:
        require(secondary is None, "Unexpected characterization.")
        characterized = False

    if primary:
        reason = "success"
    elif not direct:
        reason = "relevance"
    elif proposed and not supported:
        reason = "expectation"
    elif not measured:
        reason = failure(next(a for a, v in zip(readings, values, strict=True) if not v))
    elif not stable:
        reason = "replay"
    else:
        reason = "unchanged"
    return {
        "proposed": True,
        "executed": any(s != "api" for pair in readings for s in pair),
        "relevant": direct,
        "endorsed": endorsed,
        "stable": stable,
        "changed": changed,
        "relevant_stable": stable and endorsed,
        "primary": primary,
        "visible": stable and endorsed and visible,
        "expectation": bool(proposed),
        "supported": supported,
        "verified": verified,
        "red_green": primary and supported and verified and trial["tests"] == ["fail", "pass"],
        "characterized": characterized,
        "upstream_input": upstream,
        "upstream_exact": exact,
        "relevance_split": len(set(trial["direct"])) > 1,
        "expectation_split": len(set(trial["endorsement"])) > 1,
        "symptom_split": len(set(trial["symptom"])) > 1,
        "reason": reason,
    }


def timing(values):
    if not values:
        return {"n": 0, "total": 0, "median": None, "p95": None}
    return {
        "n": len(values),
        "total": sum(values),
        "median": median(values),
        "p95": sorted(values)[math.ceil(len(values) * 0.95) - 1],
    }


def paired(scores, control):
    counts = {"win": 0, "both": 0, "neither": 0, "loss": 0}
    for row in scores:
        left, right = row["workbench"]["primary"], row[control]["primary"]
        counts["both" if left and right else "win" if left else "loss" if right else "neither"] += 1
    return {**counts, "tie": counts["both"] + counts["neither"]}


def arm_stats(records, scored):
    usage = Counter()
    failures = Counter()
    needs = Counter()
    decisions = Counter()
    planner = []
    probes = 0
    runner = []
    statuses = Counter()
    roots = Counter()
    routes = Counter()
    coverage = Counter()
    for r, s in zip(records, scored, strict=True):
        require(
            r["route"] in ("literal", "model", "fallback", "mini", "aider", None), "Unrecognized route."
        )
        if r["route"]:
            routes[r["route"]] += 1
        if r.get("need"):
            needs[r["need"]] += 1
        statuses[r["status"]] += 1
        require(
            set(r["usage"]) == set(USAGE) and all(type(v) is int and v >= 0 for v in r["usage"].values()),
            "Invalid usage.",
        )
        usage.update(r["usage"])
        if r["elapsed_ms"] is not None:
            require(type(r["elapsed_ms"]) is int and r["elapsed_ms"] >= 0, "Invalid timer.")
            planner.append(r["elapsed_ms"])
        decisions.update({k: int(s[k]) for k in METRICS})
        failures[s["reason"]] += 1
        if trial := r.get("trial"):
            probes += trial["probes"]
            runner.append(trial["elapsed_ms"])
            unavailable = next((failure(a) for a in trial["observations"] if not observed(a)), None)
            roots[unavailable or ("stable" if s["stable"] else "replay")] += 1
            if s["primary"]:
                coverage["cases_with_expectation"] += int(s["expectation"])
                coverage["reproduced"] += int(s["visible"])
                coverage["verified_expected_change"] += int(s["red_green"] and s["visible"])
                coverage["verified_upstream"] += int(s["red_green"] and s["upstream_exact"])
    return {
        **dict(decisions),
        "total": len(records),
        "status": dict(statuses),
        "routes": dict(routes),
        "reason": dict(failures),
        "runtime": dict(roots),
        "asks": dict(needs),
        "usage": dict(usage),
        "planner_ms": timing(planner),
        "execution_ms": timing(runner),
        "probes": probes,
        "primary_details": dict(coverage),
        "planner_errors": sum(n for k, n in statuses.items() if k not in NORMAL),
    }


def aggregate(records, pairs):
    """Check row cardinality before computing any group summaries."""
    result = {}
    for group, n in (("A", 72), ("B", 10), ("C", 25)):
        rows = [r for r in records if r["case"].startswith(group)]
        require([r["case"] for r in rows] == [f"{group}{i:02d}" for i in range(1, n + 1)], "Invalid group.")
        for r in rows:
            require(set(r["arms"]) == set(ARMS), "Incomplete comparison.")
        scores = [{a: decision(r["arms"][a], group != "A") for a in ARMS} for r in rows]
        result[group] = {
            "n": n,
            "arms": {a: arm_stats([r["arms"][a] for r in rows], [s[a] for s in scores]) for a in ARMS},
            "paired": {a: paired(scores, a) for a in ARMS if a != "workbench"},
            "locations": localize.stats(rows, pairs) if group != "A" else None,
        }
    require(len(records) == 107, "Unexpected extra cases.")
    return result
