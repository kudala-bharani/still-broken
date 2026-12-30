"""Shared decision policy, used on sealed results and on the portable audit."""

from __future__ import annotations

from collections import Counter
from math import comb
from statistics import median
import re

ARMS = ("repo-v4", "repo-v5", "without-model")
VOTES = {"yes", "no", "unclear"}
SECS = 90
REPEATS = 2


def validate(condition, detail):
    if not condition:
        raise ValueError(detail)


def scope(call, expected):
    """Classify the observable, not the surface form of the Python assertion."""
    if not expected:
        return "open"
    if expected["status"] == "exception":
        return "exception"
    if call.endswith(".splitlines()") and call.startswith("str("):
        return "display"
    if call.endswith(" is not None"):
        return "non-null"
    if call.startswith("list("):
        return "list"
    if call.startswith(("type(", "len(", "str(", "repr(", "bool(")) or re.search(
        r"\)\[\d+\]$|\) (?:is |== |!= |in )", call
    ):
        return "property"
    if ").sql(" in call:
        return "terminal"
    return "value"


def accepted(row):
    return (
        row["status"] == "ok"
        and row["proposal"] is not None
        and row["votes"] == [["yes", "yes"], ["yes", "yes"]]
        and row["scope"] != "open"
    )


def success(row):
    return (
        accepted(row)
        and row["stable"] == [True, True]
        and row["matches"] == [False, True]
        and row["verdict"] == "changed_to_expected"
        and row["replay"] == ["fail", "pass"]
        and row["verified"] is True
        and bool(row["artifact"])
    )


def validate_row(row):
    """Reject incomplete, internally inconsistent or unpaired published ledgers."""
    vote = row["votes"]
    scope_ = row["scope"]
    has_test = bool(row["proposal"]) and scope_ != "open"
    validate(
        row["arm"] in ARMS
        and row["status"]
        in {"ok", "late", "invalid", "model_error", "error", "step_limit", "source_error", "withheld"},
        "Unknown arm or status.",
    )
    validate(
        scope_ in {"open", "value", "exception", "property", "display", "non-null", "terminal", "list"},
        "Unknown scope.",
    )
    if row["proposal"] is not None:
        validate(
            bool(re.fullmatch("[0-9a-f]{16}", row["proposal"])) and len(vote) == 2, "Missing judgments."
        )
        for op, answer in vote:
            validate(
                op in VOTES and (answer in VOTES if has_test else answer == "open"), "Invalid judgment."
            )
    else:
        validate(not vote and scope_ == "open" and not row["artifact"], "Unexpected vote.")
    validate(
        all(
            type(n) is int and n >= 0
            for n in [row["ms"], row["turns"], row["input_tokens"], row["output_tokens"]]
        ),
        "Missing cost.",
    )
    validate(
        row["arm"] != "without-model"
        or not (row["turns"] or row["input_tokens"] or row["output_tokens"]),
        "Unexpected inference.",
    )
    if row["status"] == "ok":
        validate(
            row["ms"] <= SECS * 1000
            and row["turns"] <= 4
            and row["input_tokens"] <= row["turns"] * 12288
            and row["output_tokens"] <= row["turns"] * 384,
            "Invalid planning budget.",
        )
    validate(len(row["stable"]) == len(row["matches"]) == len(row["replay"]) == 2, "Unpaired result.")
    for flag, matches, check in zip(row["stable"], row["matches"], row["replay"], strict=True):
        validate(
            type(flag) is bool and (type(matches) is bool or matches is None), "Malformed observation."
        )
        validate(check in (None, "pass", "fail", "inconclusive"), "Invalid replay.")
        validate(matches is None or has_test and flag, "Claim without an expectation or observation.")
        if row["verified"]:
            validate(matches is not None and check == ("pass" if matches else "fail"), "Replay mismatch.")
    if row["verified"] or any(row["replay"]):
        validate(has_test and bool(row["artifact"]) and all(row["stable"]), "Unverified assertion.")
    if row["verdict"] == "changed_to_expected":
        validate(row["matches"] == [False, True] and row["verified"] is True, "Unsupported fail-to-pass.")
    for key in ("artifact", "receipt", "decision"):
        value = row[key]
        validate(value is None or re.fullmatch("[a-f0-9]{64}", value), "Invalid digest.")
    validate(row["decision"] is not None and type(row["verified"]) is bool, "Missing decision.")


def sign(wins, losses):
    """Two-sided exact sign test conditional on discordant outcomes."""
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / (2**n))


def summary(cases, records):
    ids = [r["case"] for r in cases]
    validate(bool(ids) and len(set(ids)) == len(ids), "Empty or duplicate cohort.")
    validate(len(records) == len(ids) * len(ARMS), "Missing proposals.")
    separate = {arm: {} for arm in ARMS}
    shared = {}
    for row in records:
        validate_row(row)
        k, arm = row["case"], row["arm"]
        validate(k in ids and k not in separate[arm], "Invalid identity.")
        separate[arm][k] = row
        if proposal := row["proposal"]:
            common = {
                k2: row[k2]
                for k2 in (
                    "case",
                    "votes",
                    "scope",
                    "stable",
                    "matches",
                    "verdict",
                    "replay",
                    "verified",
                    "artifact",
                    "receipt",
                )
            }
            validate(
                shared.setdefault(proposal, common) == common, "Identical proposal scored differently."
            )
    count = len(ids)
    result = {
        "reports": count,
        "projects": len({r["repo"] for r in cases}),
        "unique_proposals": len(shared),
        "arms": {},
        "paired": {},
    }
    for arm, table in separate.items():
        validate(set(table) == set(ids), "Missing arm.")
        rows = list(table.values())
        wins = [r for r in rows if success(r)]
        attempted = [r for r in rows if r["scope"] != "open"]
        affirmed = [r for r in rows if accepted(r)]
        eligible = [r for r in rows if r["proposal"]]
        result["arms"][arm] = {
            "proposed": len(eligible),
            "with_expectation": len(attempted),
            "both_accept_operation": sum(all(v[0] == "yes" for v in r["votes"]) for r in eligible),
            "both_accept_test": len(affirmed),
            "rejected_or_unclear": sum(r["votes"] != [["yes", "yes"], ["yes", "yes"]] for r in attempted),
            "stable": sum(all(r["stable"]) for r in rows),
            "measured_changes_to_expected": sum(r["verdict"] == "changed_to_expected" for r in rows),
            "success": len(wins),
            "direct_or_exception": sum(
                r["scope"] in {"value", "exception", "list", "terminal"} for r in wins
            ),
            "success_by_scope": dict(Counter(r["scope"] for r in wins)),
            "success_ids": sorted(r["case"] for r in wins),
            "successful_projects": len({r["repo"] for r in cases if success(table[r["case"]])}),
            "verdicts": dict(Counter(r["verdict"] for r in rows)),
            "status": dict(Counter(r["status"] for r in rows)),
            "median_ms": median(r["ms"] for r in rows),
            "total_ms": sum(r["ms"] for r in rows),
            "turns": sum(r["turns"] for r in rows),
            "input_tokens": sum(r["input_tokens"] for r in rows),
            "output_tokens": sum(r["output_tokens"] for r in rows),
        }
    for arm in (ARMS[0], ARMS[2]):
        new = {i for i in ids if success(separate["repo-v5"][i])}
        baseline = {i for i in ids if success(separate[arm][i])}
        wins, losses = len(new - baseline), len(baseline - new)
        result["paired"][arm] = {
            "wins": wins,
            "losses": losses,
            "ties": count - wins - losses,
            "gained": sorted(new - baseline),
            "lost": sorted(baseline - new),
            "sign_p": sign(wins, losses),
            "delta_points": round(100 * (wins - losses) / count, 2),
        }
    return result
