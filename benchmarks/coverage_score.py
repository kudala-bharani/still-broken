"""Paired coverage accounting on compact records, with no access to report text."""

from __future__ import annotations

from collections import Counter
import re

ARMS = ("fixed", "example")
GRADES = frozenset({"exact", "partial", "different", "illustration", "unclear"})
VERSION = re.compile(r"\d{1,3}\.\d{1,3}(?:\.\d{1,4})?")
UNKNOWN = frozenset({"none", "many", "unclear"})


def require(condition, message):
    if not condition:
        raise ValueError(message)


def labels(value: str):
    grade, _, version = value.partition("|")
    require(grade in GRADES and (version in UNKNOWN or VERSION.fullmatch(version)), "Invalid review.")
    return {"fit": grade, "version": version}


def agreed(item):
    return len(item["reviews"]) == 2 and all(label["fit"] == "exact" for label in item["reviews"])


def executable(item):
    return agreed(item) and len(item["observed"]) >= 2


def reproductions(item):
    if not executable(item):
        return set()
    a, b = item["reviews"]
    return set(a.get("symptom") or []).intersection(b.get("symptom") or [])


def affected(item):
    a, b = item["reviews"]
    if a["version"] == b["version"] and VERSION.fullmatch(a["version"]):
        return a["version"]
    return None


def check_item(item, *, packages=frozenset({"pydash", "click", "jsonpath-ng"})):
    require(
        set(item)
        == {
            "key",
            "package",
            "operation",
            "input_sha256",
            "readout_sha256",
            "observed",
            "failed",
            "variants",
            "variants_without_paths",
            "reported",
            "reviews",
        },
        "Missing or unexpected measurement metadata.",
    )
    require(re.fullmatch("[0-9a-f]{12}", item["key"]), "Invalid review key.")
    require(
        all(re.fullmatch("[0-9a-f]{64}", item[k]) for k in ("input_sha256", "readout_sha256")),
        "Missing fingerprint.",
    )
    require(item["package"] in packages, "Unknown package.")
    require(re.fullmatch("[a-zA-Z0-9_-]{1,72}", item["operation"]), "Invalid operation.")
    versions = item["observed"] + item["failed"]
    require(
        len(versions) == len(set(versions)) > 0 and all(VERSION.fullmatch(v) for v in versions),
        "Repeated or invalid release.",
    )
    require(
        int(bool(item["observed"]))
        <= item["variants_without_paths"]
        <= item["variants"]
        <= len(item["observed"]),
        "Invalid observation counts.",
    )
    require(len(item["reviews"]) == 2, "Incomplete independent review.")
    for label in item["reviews"]:
        expected = {"fit", "version"}
        if executable(item):
            expected.add("symptom")
            seen = label.get("symptom")
            require(
                seen is None
                or (
                    type(seen) is list
                    and len(set(seen)) == len(seen)
                    and set(seen) <= set(item["observed"])
                ),
                "Symptom outside the measured releases.",
            )
        require(
            set(label) == expected and labels(label["fit"] + "|" + label["version"])["fit"] == label["fit"],
            "Unexpected label.",
        )


def _counts(items):
    fits = [item for item in items if agreed(item)]
    supported = [item for item in items if executable(item)]
    versioned = [item for item in supported if affected(item)]
    tested = [item for item in versioned if affected(item) in item["observed"]]
    reasons = Counter()
    for item in items:
        a, b = item["reviews"]
        reasons[a["fit"] if a["fit"] == b["fit"] else "disputed"] += 1
    return {
        "presented": len(items),
        "both_exact": len(fits),
        "executable": len(supported),
        "grade_counts": dict(sorted(reasons.items())),
        "different": sum(item["variants"] > 1 for item in supported),
        "different_without_paths": sum(item["variants_without_paths"] > 1 for item in supported),
        "affected_named": len(versioned),
        "affected_tested": len(tested),
        "affected_detected": sum(item["reported"] == affected(item) for item in tested),
        "symptom_observed": sum(bool(reproductions(item)) for item in supported),
        "symptom_on_affected": sum(affected(item) in reproductions(item) for item in tested),
        "measurements": sum(len(item["observed"]) for item in items),
        "failed": sum(len(item["failed"]) for item in items),
    }


def summary(rows):
    """Count unique reports in the union. Retain the original action on each row."""
    old = set()
    combined = set()
    symptoms = set()
    packages = {}
    for i, row in enumerate(rows):
        if row.get("fixed") and executable(row["fixed"]):
            old.add(i)
        for arm in ARMS:
            if item := row.get(arm):
                if executable(item):
                    combined.add(i)
                if reproductions(item):
                    symptoms.add(i)
        packages.setdefault(row["stratum"], set()).add(i)
    return {
        "total": len(rows),
        "withheld": sum(row["skip"] for row in rows),
        "original": len(old),
        "combined": len(combined),
        "gained": len(combined - old),
        "lost": len(old - combined),
        "symptom_observed": len(symptoms),
        "upgrade_actions": sum(bool(row["upgrade"]) for row in rows),
        "both_candidates": sum(bool(row.get("fixed") and row.get("example")) for row in rows),
        "no_candidate": sum(not (row.get("fixed") or row.get("example")) for row in rows),
        "strata": {
            name: {
                "total": len(ids),
                "original": len(ids & old),
                "combined": len(ids & combined),
                "symptom_observed": len(ids & symptoms),
            }
            for name, ids in sorted(packages.items())
        },
        **{arm: _counts([r[arm] for r in rows if r.get(arm)]) for arm in ARMS},
    }
