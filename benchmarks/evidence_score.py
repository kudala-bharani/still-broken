"""Pure scoring for a report and its two release decisions. No text or live calls."""

from __future__ import annotations

from collections import Counter
from typing import Any

POLICIES = ("before", "after")


def exact(label: dict, action: dict) -> bool:
    if label["status"] != "ready" or "run" not in action:
        return False
    run = action["run"]
    return (
        all(label[k] == run[k] for k in ("probe_id", "params"))
        and label["reported_version"] == run["reported"]
    )


def _rates(rows: list[dict], name: str, judge: int) -> dict:
    totals = Counter(
        dict(
            reports=len(rows),
            supported=0,
            proposals=0,
            disputed=0,
            target=0,
            allowed=0,
            exact_allowed=0,
            false_proposed=0,
            false_allowed=0,
            upgrades=0,
            mismatched=0,
        )
    )
    for row in rows:
        label = row["labels"][judge]
        action = row[name]
        proposed = action["status"] in {"allowed", "review", "target"}
        accepted = action["status"] == "allowed"
        eligible = label["status"] == "ready"
        upgrade = bool(action.get("candidate"))
        totals.update(
            {
                "supported": int(eligible),
                "proposals": int(proposed),
                "disputed": int(action["status"] == "review"),
                "target": int(action["status"] == "target"),
                "allowed": int(accepted),
                "exact_allowed": int(accepted and exact(label, action)),
                "false_proposed": int(not eligible and proposed),
                "false_allowed": int(not eligible and accepted),
                "upgrades": int(upgrade),
                "mismatched": int(upgrade and not exact(label, action)),
            }
        )
    return dict(totals)


def compare_labels(labels: list[dict]) -> str:
    """Different types of abstention both preclude a recommendation."""
    if all(label["status"] != "ready" for label in labels):
        return "withhold"
    if all(label == labels[0] for label in labels):
        return "supported"
    return "disputed"


def summarize(rows: list[dict]) -> dict:
    ratings = len(rows[0]["labels"])
    agreed = [r for r in rows if compare_labels(r["labels"]) != "disputed"]
    results: dict[str, Any] = {
        "n": len(rows),
        "exact_label_agreement": sum(r["labels"][0] == r["labels"][-1] for r in rows),
        "decision_agreement": len(agreed),
        "ready_by_judge": [sum(r["labels"][i]["status"] == "ready" for r in rows) for i in range(ratings)],
    }
    for name in POLICIES:
        rates = _rates(agreed, name, 0)
        if ratings > 1:
            rates.update(
                by_judge=[_rates(rows, name, j) for j in range(ratings)],
                all_proposals=sum(r[name]["status"] in {"allowed", "review", "target"} for r in rows),
                all_upgrades=sum(bool(r[name].get("candidate")) for r in rows),
                disputed_upgrades=sum(
                    bool(r[name].get("candidate")) and compare_labels(r["labels"]) == "disputed"
                    for r in rows
                ),
            )
        if all("kind" in row for row in rows):
            by_id = {r["id"]: r for r in rows}
            clear = [
                r
                for r in rows
                if r["id"].endswith("-clear")
                and r[name]["status"] == "allowed"
                and exact(r["labels"][0], r[name])
            ]
            other = [by_id[r["id"].replace("-clear", "-ambiguous")][name]["status"] for r in clear]
            rates["pairs"] = sum(s != "allowed" for s in other)
            rates["strict_pairs"] = sum(s in {"clarify", "unsupported"} for s in other)
        results[name] = rates
    results["paired"] = changes(agreed)
    return results


def changes(rows: list[dict]) -> dict:
    totals = Counter(
        dict(
            correct_kept=0,
            correct_lost=0,
            correct_gained=0,
            errors_removed=0,
            errors_added=0,
            errors_kept=0,
        )
    )
    for row in rows:
        a, b = (row[k] for k in POLICIES)
        label = row["labels"][0]
        earlier = bool(a.get("candidate"))
        later = bool(b.get("candidate"))
        good = earlier and exact(label, a)
        new = later and exact(label, b)
        if good and new and a["candidate"] == b["candidate"]:
            totals["correct_kept"] += 1
        else:
            totals["correct_lost"] += int(good)
            totals["correct_gained"] += int(new)
        x, y = earlier and not good, later and not new
        totals["errors_removed"] += int(x and not y)
        totals["errors_added"] += int(y and not x)
        totals["errors_kept"] += int(x and y)
    return dict(totals)


def _attribution(rows: list[dict], name: str, judge: int) -> dict:
    totals = Counter(
        dict(
            n=len(rows),
            clear=0,
            selected=0,
            correct=0,
            wrong=0,
            missed_clear=0,
            asked=0,
            ambiguous=0,
            ambiguous_asked=0,
        )
    )
    for r in rows:
        ref = r["labels"][judge]
        action = r[name]
        clear = ref["status"] == "clear"
        selected = action["version"] is not None
        correct = selected and clear and action["version"] == ref["reported_version"]
        ask = action["status"] == "ambiguous"
        totals.update(
            {
                "clear": int(clear),
                "selected": int(selected),
                "correct": int(correct),
                "wrong": int(selected and not correct),
                "missed_clear": int(clear and not correct),
                "asked": int(ask),
                "ambiguous": int(ref["status"] == "ambiguous"),
                "ambiguous_asked": int(ask and ref["status"] == "ambiguous"),
            }
        )
    return dict(totals)


def role_summary(rows: list[dict]) -> dict:
    agreed = [r for r in rows if r["labels"][0] == r["labels"][1]]
    out = {"n": len(rows), "exact_label_agreement": len(agreed)}
    for name in POLICIES:
        out[name] = {
            **_attribution(agreed, name, 0),
            "by_judge": [_attribution(rows, name, j) for j in (0, 1)],
        }
    return out


def summarize_all(groups: dict[str, list[dict]]) -> dict:
    result = {
        name: (role_summary(rows) if name == "roles" else summarize(rows)) for name, rows in groups.items()
    }
    result["public"] = summarize(groups["queue"] + groups["topic"])
    return result
