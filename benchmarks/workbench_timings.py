"""Measure marginal cost of the local second opinion and test search on fixed inputs."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import platform
import random
import time

from stillbroken import service
from stillbroken.related import related
from stillbroken.retrieval import CURRENT

from .evaluate import fingerprint, report_path
from .timings import distribution

CASES = Path(__file__).with_name("claim-challenge.json")


def measure(rounds: int) -> dict:
    if not 1 <= rounds <= 100:
        raise ValueError("Use 1 to 100 rounds.")
    rows = json.loads(CASES.read_bytes())
    boot = service.bootstrap()  # Includes optional device availability. No inference.
    packages = {p["id"]: p["package"] for p in boot["catalog"]}

    def call(method, row):
        report = {"body": row["text"]}
        if method == "search":
            # Only search needs a known index. No package hint goes to either planner.
            return related({"package": packages[row["group"]], "report": report})
        result = service.analyze({"report": report, "mode": "local", "review_fit": method == "reviewed"})
        if result.get("error_code"):
            raise RuntimeError("Planner error during timing run.")
        return result

    order = ("local", "reviewed", "search")
    first, warm = {}, defaultdict(list)
    # Shared caches are deliberate. The browser first loads the base proposal,
    # and search decodes a single model shared by all package indexes.
    for k in ("local", "reviewed", *CURRENT):
        sample = next((r for r in rows if packages[r["group"]] == k), rows[0])
        begin = time.perf_counter_ns()
        call("search" if k in CURRENT else k, sample)
        first[k] = round((time.perf_counter_ns() - begin) / 1e6, 3)
    # Warm the full set before recording steady-state samples. The pair model
    # is fit lazily per operation and regular expressions also have caches.
    for row in rows:
        for method in order:
            call(method, row)

    base = fingerprint(rows)
    rng = random.Random(104)
    comparisons = {}
    for repeat in range(rounds):
        rng.shuffle(rows)
        for i, row in enumerate(rows):
            offset = (i + repeat) % len(order)
            outputs = {}
            for method in order[offset:] + order[:offset]:
                start = time.perf_counter_ns()
                response = call(method, row)
                elapsed = time.perf_counter_ns() - start
                warm[method].append(elapsed)
                if method == "search":
                    warm["search_" + response["package"]].append(elapsed)
                else:
                    outputs[method] = {
                        k: response[k] for k in ("probe_id", "status", "params", "reported_version")
                    }
                    if method == "reviewed":
                        comparisons[row["id"]] = "fit_review" in response
            if outputs["reviewed"] != outputs["local"]:
                raise ValueError("The second opinion altered a proposal.")

    return {
        "schema": 1,
        "python": platform.python_version(),
        "system": "macOS " + platform.mac_ver()[0] if platform.system() == "Darwin" else platform.system(),
        "architecture": platform.machine(),
        "source": CASES.name,
        "dataset_sha256": base,
        "catalog_sha256": fingerprint(boot["catalog"]),
        "reports": len(rows),
        "rounds": rounds,
        "disagreements": sum(comparisons.values()),
        "initial_ms_in_order": first,
        "warm": {method: distribution(values) for method, values in sorted(warm.items())},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--output", type=report_path, help="Write local timing results separately.")
    args = parser.parse_args()
    try:
        result = json.dumps(measure(args.rounds), indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(result + "\n", encoding="utf-8")
        print(result)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
