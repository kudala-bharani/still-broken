"""Verify a frozen Click field audit offline. Network access requires --refresh."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(ROOT))

from stillbroken.intake import MAX_TEXT, report_text  # noqa: E402

SNAPSHOT = Path(__file__).with_name("field-results.json")
# The original research sample. Current search rank or labels must not change it.
ISSUES = (
    3547,
    3458,
    3403,
    3336,
    3258,
    3205,
    3193,
    3185,
    3163,
    3156,
    3145,
    3136,
    3133,
    3130,
    3125,
    3121,
    3113,
    3111,
    3100,
    3085,
    3084,
    3071,
    3069,
    3066,
    3065,
    3059,
    3054,
    3052,
    3050,
    3045,
    3039,
    3025,
    3024,
    3003,
    3000,
    2999,
    2984,
    2983,
    2981,
    2970,
    2964,
    2963,
    2959,
    2937,
    2932,
    2926,
    2920,
    2916,
    2903,
    2901,
)
QUERY = {
    "q": "repo:pallets/click is:issue is:closed label:parsing created:2025-01-01..2026-12-27",
    "sort": "created",
    "order": "desc",
    "per_page": 50,
}
HOST = "api.github.com"
SEARCH = "/search/issues?" + urlencode(QUERY)
MAX_FALLBACKS = 6
MODES = ("guard", "local", "rules")
STATUSES = ("ready", "clarify", "unsupported")
CLICK_CHECKS = {
    "click-typed-flag",
    "click-optional-value",
    "click-exit-stderr",
    "click-parameter-source",
    "click-float-clamp",
}
LABEL_DIGEST = "c9cef0d93662648e8822e5b2b9d7b15d5060bbe548875cbb506287533e4fb6de"
SNAPSHOT_DIGEST = "b04c5260e6ac7862212ac37fd3efed6271e12993fbb23d29776db211074c4a03"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def digest(data) -> str:
    return sha(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def _get(path: str):
    conn = http.client.HTTPSConnection(HOST, timeout=15)
    try:
        conn.request(
            "GET",
            path,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "StillBroken-Click-field-audit",
            },
        )
        response = conn.getresponse()
        info = {
            "status": response.status,
            "date": response.getheader("Date"),
            "remaining": response.getheader("X-RateLimit-Remaining"),
        }
        if response.status != 200:
            return {}, info
        raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("Public response exceeded the size limit.")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Unexpected GitHub response.")
        return data, info
    finally:
        conn.close()


def _normalized(item: dict) -> str | None:
    """Mirror public intake using only the title and body. Never follow links."""
    if "pull_request" in item:
        return None
    title, body = item.get("title"), item.get("body")
    if body is None:
        body = ""
    if not (isinstance(title, str) and isinstance(body, str) and title.strip()):
        return None
    if len(title.strip()) + len(body) > MAX_TEXT - 20:
        return None
    try:
        return report_text({"title": title, "body": body})
    except ValueError:
        return None


def collect():
    """One anonymous search. Request only missing original IDs, with a hard cap."""
    metadata = {"fetched_at": utc_now(), "method": "GET", "host": HOST, "path": SEARCH}
    packet, response = _get(SEARCH)
    items = packet.get("items", [])
    if not isinstance(items, list):
        raise ValueError("GitHub did not return an issue list.")
    matches = {
        r["number"]: _normalized(r)
        for r in items
        if isinstance(r, dict) and type(r.get("number")) is int and r["number"] in ISSUES
    }
    metadata.update(
        search=response,
        search_items=len(items),
        matched=len(matches),
        incomplete=packet.get("incomplete_results"),
        fallback=[],
    )
    if response["status"] == 200 and response["remaining"] != "0":
        missing = [i for i in ISSUES if i not in matches]
        for number in missing[:MAX_FALLBACKS]:
            try:
                item, status = _get(f"/repos/pallets/click/issues/{number}")
            except (OSError, http.client.HTTPException, ValueError):
                break
            metadata["fallback"].append({"number": number, **status})
            if item.get("number") == number and status["status"] == 200:
                matches[number] = _normalized(item)
            if status["status"] in (403, 429) or status["remaining"] == "0":
                break
    reports = {i: matches[i] for i in ISSUES if matches.get(i)}
    metadata["unavailable"] = [i for i in ISSUES if i not in reports]
    return reports, metadata


def fingerprints() -> dict:
    """Record the sources of the frozen planner and optional evidence route."""
    project = ROOT / "stillbroken"
    planner = {
        p.name: sha(p.read_text(encoding="utf-8")) for p in sorted((project / "planner").glob("*.py"))
    }
    return {"guard": sha((project / "guard.py").read_text(encoding="utf-8")), "planner": digest(planner)}


def predict(reports: dict[int, str]) -> dict:
    """Emit decisions only. No field values, evidence strings or model-generated text."""
    from stillbroken.guard import assess_plan
    from stillbroken.planner import plan
    from stillbroken.runner import catalog

    probes = catalog()
    predictions = {}
    for i, text in reports.items():
        decisions = {}
        for mode in MODES:
            p = (
                assess_plan(text, probes, package="click")
                if mode == "guard"
                else plan(text, probes, package="click", mode=mode)
            )
            if p["status"] not in STATUSES or p["mode"] != mode:
                raise ValueError("Unexpected planner response.")
            if (
                p["status"] == "ready"
                and p["probe_id"] not in CLICK_CHECKS
                or p["status"] != "ready"
                and p["probe_id"] is not None
            ):
                raise ValueError("Unexpected proposal.")
            decisions[mode] = p["probe_id"] or p["status"]
        predictions[str(i)] = decisions
    return predictions


def _ratio(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def summarize(labels: list[dict], predictions: dict) -> dict:
    """Count by issue, including repeated symptoms. Correctness means operation match."""
    scope = Counter(row["status"] for row in labels)
    summary = {"reports": len(labels), "scope": {s: scope[s] for s in STATUSES}, "routes": {}}
    for mode in MODES:
        outcomes = Counter()
        for row in labels:
            actual = predictions[str(row["number"])][mode]
            if actual in CLICK_CHECKS:
                outcomes["proposed"] += 1
                if row["status"] == "ready":
                    outcomes["matched" if actual == row["probe_id"] else "wrong_check"] += 1
                else:
                    outcomes["false_positive"] += 1
            else:
                outcomes[actual] += 1
            if actual == (row["probe_id"] or row["status"]):
                outcomes["decision_matches"] += 1
        summary["routes"][mode] = {
            **{
                k: outcomes[k]
                for k in (
                    "proposed",
                    "matched",
                    "false_positive",
                    "wrong_check",
                    "clarify",
                    "unsupported",
                    "decision_matches",
                )
            },
            "abstained": len(labels) - outcomes["proposed"],
            "proposal_rate": _ratio(outcomes["proposed"], len(labels)),
            "coverage": _ratio(outcomes["matched"], len(labels)),
            "precision": _ratio(outcomes["matched"], outcomes["proposed"]),
            "eligible_recall": _ratio(outcomes["matched"], scope["ready"]),
        }
    return summary


def summaries(labels, predictions, overlap):
    prior = {n for issues in overlap.values() for n in issues}
    groups = {
        "all": labels,
        "prior_issue_ids": [x for x in labels if x["number"] in prior],
        "other_issue_ids": [x for x in labels if x["number"] not in prior],
    }
    return {name: summarize(rows, predictions) for name, rows in groups.items()}


def check(snapshot: dict | None = None) -> dict:
    """Validate the archived inputs' hashes, decisions, arithmetic and source versions.

    This check neither retrieves the public inputs nor pretends to reclassify them.
    """
    if snapshot is None:
        snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    labels, predictions, request = snapshot["labels"], snapshot["predictions"], snapshot["request"]
    if not (digest(labels) == snapshot["labels_sha256"] == LABEL_DIGEST):
        raise ValueError("The original label and input digest changed.")
    if not (
        datetime.fromisoformat(request["fetched_at"])
        < datetime.fromisoformat(snapshot["labels_frozen_at"])
        < datetime.fromisoformat(snapshot["prediction_started_at"])
    ):
        raise ValueError("The recorded review sequence is inconsistent.")
    expected_ids = [i for i in ISSUES if i not in request["unavailable"]]
    if [row["number"] for row in labels] != expected_ids or set(predictions) != set(map(str, expected_ids)):
        raise ValueError("The recorded issues differ from the original sample.")
    if request["path"] != SEARCH or request["host"] != HOST:
        raise ValueError("The recorded query changed.")
    for row in labels:
        if row["status"] not in STATUSES or (row["status"] == "ready") != bool(row["probe_id"]):
            raise ValueError("Invalid scope decision.")
        if row["probe_id"] and row["probe_id"] not in CLICK_CHECKS:
            raise ValueError("Unrecognized scope label.")
        decisions = predictions[str(row["number"])]
        allowed = CLICK_CHECKS | {"clarify", "unsupported"}
        if set(decisions) != set(MODES) or not set(decisions.values()) <= allowed:
            raise ValueError("Invalid route decision.")
    if snapshot["summary"] != summaries(labels, predictions, snapshot["overlap"]):
        raise ValueError("Stored counts disagree with individual decisions.")
    if snapshot["sources_sha256"] != fingerprints():
        raise ValueError("The local planner or evidence reviewer differs from the recorded version.")
    if digest(snapshot) != SNAPSHOT_DIGEST:
        raise ValueError("The archived snapshot changed.")
    return snapshot


def refresh(snapshot: dict) -> dict:
    """Explicit online comparison, retaining only rows with unchanged input digests."""
    current, metadata = collect()
    if metadata["search"]["status"] != 200:
        raise ValueError("The public search did not succeed.")
    original = {r["number"]: r["text_sha256"] for r in snapshot["labels"]}
    matching = {i: t for i, t in current.items() if original.get(i) == sha(t)}
    changed = [i for i in current if i in original and i not in matching]
    fresh = predict(matching)
    differences = {
        i: [mode for mode in MODES if choices[mode] != snapshot["predictions"][i][mode]]
        for i, choices in fresh.items()
        if choices != snapshot["predictions"][i]
    }
    rows = [r for r in snapshot["labels"] if r["number"] in matching]
    return {
        "request": metadata,
        "changed_text": changed,
        "changed_routes": differences,
        "comparable": len(matching),
        "summary": summaries(rows, fresh, snapshot["overlap"]),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--check", action="store_true", help="Verify the frozen snapshot offline (default).")
    flags.add_argument(
        "--refresh",
        action="store_true",
        help="Read current public GitHub reports and compare unchanged inputs in memory.",
    )
    args = parser.parse_args(argv)
    try:
        archived = check()
    except (KeyError, OSError, TypeError, ValueError):
        print(
            "Field snapshot verification failed. Check inputs, counts and model sources.", file=sys.stderr
        )
        return 2
    if not args.refresh:
        print(f"Offline snapshot verified for {len(archived['labels'])} issues.")
        print(json.dumps(archived["summary"]["all"], indent=2))
        return 0
    try:
        comparison = refresh(archived)
    except (OSError, http.client.HTTPException, ValueError):
        print("Unable to compare public reports. The frozen snapshot is unchanged.", file=sys.stderr)
        return 2
    print(json.dumps(comparison, indent=2))
    return int(comparison["comparable"] != len(archived["labels"]) or bool(comparison["changed_routes"]))


if __name__ == "__main__":
    raise SystemExit(main())
