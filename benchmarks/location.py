"""Verify retrieval scores and links offline, with optional read-only public re-fetch."""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlencode

from stillbroken.retrieval import index

from . import field
from .evaluate import fingerprint
from .location_score import HISTORICAL, METHODS, RAW, choose, predict, sources, summary

HERE = Path(__file__).parent
RESULTS = HERE / "location-results.json"
FREEZE = HERE / "location-freeze.json"
FROZEN_HASH = "f23c6682ae5c1388f765f3752df5c32e45b50beb5b014ad8c7e2f84ec9b26e81"
RESULTS_HASH = "6cdf7d28ff120a20ea4fb4de3236f6af60903024bbc88c491aeb2a33e08b756d"
BASE = "https://github.com/pallets/click"


def _read(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _seen() -> set[int]:
    numbers = set(_read(HERE / "claim-exclusions.json")["pallets/click"])
    return numbers | {
        r["number"] for r in _read(HERE / "claim-results.json")["public"] if r["repo"] == "pallets/click"
    }


def load_results() -> dict:
    manifest = _read(FREEZE)
    if (
        hashlib.sha256(FREEZE.read_bytes()).hexdigest() != FROZEN_HASH
        or manifest["inputs"] != RAW
        or fingerprint(sources()) != manifest["sha256"]
    ):
        raise ValueError("Retrieval sources changed after the freeze.")
    result = _read(RESULTS)
    rows = result["rows"]
    if (
        len(rows) != len({r["number"] for r in rows})
        or len(rows) != 49
        or datetime.fromisoformat(result["started"]) <= datetime.fromisoformat(manifest["frozen_at"])
    ):
        raise ValueError("The sample or study dates changed.")
    idx = index("click", HISTORICAL)
    seen = _seen()
    for row in rows:
        commit, num = row["commit"], row["number"]
        if (
            not re.fullmatch(r"[a-f0-9]{40}", commit)
            or row["url"] != f"{BASE}/issues/{num}"
            or row["pr_url"] != f"{BASE}/pull/{row['pr']}"
            or row["commit_url"] != f"{BASE}/commit/{commit}"
            or not "2024-12-22" <= row["created_at"] < row["commit_date"] < "2026-12-28"
            or not row["paths"]
            or not all(re.fullmatch(r"tests/[\w-]+\.py", p) for p in row["paths"])
            or row["reachable"] is not bool(idx.sizes.keys() & set(row["paths"]))
            or row["overlap"] is not (num in seen)
        ):
            raise ValueError("Invalid target or provenance.")
        for mode in METHODS:
            paths = row["predictions"][mode]
            if len(paths) != len(set(paths)) or len(paths) > 10 or not set(paths) <= idx.sizes.keys():
                raise ValueError("Predicted an invalid module or rank.")
    scores = summary(rows)
    recomputed = dict(
        result,
        all=scores,
        version=HISTORICAL,
        ref=idx.ref,
        total_files=len(idx.sizes),
        total_tests=len(idx.docs),
        selection=choose(scores),
        novel=summary([r for r in rows if not r["overlap"]]),
        reachable=summary([r for r in rows if r["reachable"]]),
    )
    if fingerprint(result) != RESULTS_HASH or fingerprint(recomputed) != RESULTS_HASH:
        raise ValueError("The labels, rankings or metrics changed.")
    return result


def compare(rows: list[dict], issues: dict[int, dict]) -> dict[str, int]:
    """Do not evaluate changed reports as if they were the original inputs."""
    totals = dict(same=0, changed=0, missing=0, drift=0)
    for row in rows:
        item = issues.get(row["number"])
        if item is None:
            totals["missing"] += 1
            continue
        title, body = item["title"].strip(), (item["body"] or "").strip()
        if field.sha((title + "\n\n" + body).strip()) != row["input_sha256"]:
            totals["changed"] += 1
        elif predict(title, body) != row["predictions"]:
            totals["drift"] += 1
        else:
            totals["same"] += 1
    return totals


def public_issues(rows: list[dict]) -> dict[int, dict]:
    """Read only fields from public Click issue search, never linked URLs or PR contents."""
    desired = {r["number"] for r in rows}
    issues = {}
    # Page the fixed window. Current snapshots may differ from the historical hashes.
    for page in range(1, 6):
        query = urlencode(
            {
                "q": "repo:pallets/click is:issue created:2024-12-22..2026-12-27",
                "sort": "created",
                "order": "asc",
                "per_page": 100,
                "page": page,
            }
        )
        data, info = field._get("/search/issues?" + query)
        if info["status"] != 200 or data.get("incomplete_results"):
            raise ValueError(f"Public issue search unavailable ({info['status']}).")
        issues.update(
            {r["number"]: r for r in data["items"] if r["number"] in desired and "pull_request" not in r}
        )
        if len(data["items"]) < 100 or len(issues) == len(desired):
            break
    return issues


def refresh(rows: list[dict]) -> dict[str, int]:
    return compare(rows, public_issues(rows))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument("--check", action="store_true", help="Recompute the recorded metrics offline.")
    choices.add_argument(
        "--refresh", action="store_true", help="Compare hashes and rankings on the public reports."
    )
    args = parser.parse_args()
    try:
        results = load_results()
        for mode, row in results["all"]["methods"].items():
            print(
                f"{mode}: {row['top1']} at rank one, {row['top3']} in the first three, MRR@10 {row['mrr10']:.3f}"
            )
        print(
            f"Checked {len(results['rows'])} issue links and module rankings. Default {results['selection']['default']}."
        )
        if args.refresh:
            outcome = refresh(results["rows"])
            print(outcome)
            return int(outcome["same"] != len(results["rows"]))
        return 0
    except (ValueError, TypeError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
