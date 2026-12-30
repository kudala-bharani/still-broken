"""Measure offline wall time in a fresh process, separately from deterministic scores."""

from __future__ import annotations

import argparse
import json
import math
import platform
import random
import statistics
import time

from stillbroken.planner import plan, planner_info
from stillbroken.runner import catalog, run_matrix

from .evaluate import DATASETS, fingerprint, load_cases, report_path
from .replay import REFERENCE_FILES, compare_matrix


def distribution(ns: list[int]) -> dict:
    """Median and nearest-rank p95 in milliseconds. No interpolation across observations."""
    timings = sorted(ns)
    return {
        "calls": len(timings),
        "median_ms": round(statistics.median(timings) / 1e6, 3),
        "p95_ms": round(timings[math.ceil(0.95 * len(timings)) - 1] / 1e6, 3),
    }


def measure(rounds: int, include_replay: bool, dataset: str = "original") -> dict:
    probes = catalog()
    if dataset == "validation":
        from .validation import MODES, dispatch, load_validation

        rows = load_validation(probes)
        modes = MODES
        planner = dispatch
    else:
        rows = load_cases(probes, DATASETS[dataset][0])
        modes = ("local", "rules")
        planner = plan
    reports = [r for r in rows if r["split"] == "eval"]
    warmup = next(row for row in load_cases(probes) if row["split"] == "dev")
    samples = {mode: [] for mode in modes}
    first = {}
    for mode in samples:
        start = time.perf_counter_ns()
        response = planner(warmup["text"], probes, mode=mode, package=None)
        if response.get("error_code"):
            raise RuntimeError("Planner error during warmup.")
        first[mode] = round((time.perf_counter_ns() - start) / 1e6, 3)

    # Compare modes on each report. Rotate which mode gets the first turn.
    randomizer = random.Random(42)
    for repeat in range(rounds):
        randomizer.shuffle(reports)
        for i, row in enumerate(reports):
            offset = (i + repeat) % len(modes)
            order = modes[offset:] + modes[:offset]
            for mode in order:
                start = time.perf_counter_ns()
                response = planner(row["text"], probes, mode=mode, package=None)
                elapsed = time.perf_counter_ns() - start
                if response.get("error_code"):
                    raise RuntimeError("Planner error. Correct it before profiling.")
                samples[mode].append(elapsed)

    report = {
        "python": platform.python_version(),
        "system": f"macOS {platform.mac_ver()[0]}" if platform.system() == "Darwin" else platform.system(),
        "architecture": platform.machine(),
        "dataset_sha256": fingerprint(rows),
        "catalog_sha256": fingerprint(probes),
        "local_model": planner_info()["local"],
        "reports": len(reports),
        "rounds": rounds,
        "first_plan_ms": first,
        "warm_plans": {mode: distribution(values) for mode, values in samples.items()},
    }
    if dataset == "validation":
        from stillbroken.guard import MODEL_VERSION

        report["guard_version"] = MODEL_VERSION
    if include_replay:
        refs = json.loads(REFERENCE_FILES[dataset].read_text(encoding="utf-8"))
        times = []
        supported = [r for r in reports if r["expected"]["status"] == "ready"]
        for _ in range(rounds):
            randomizer.shuffle(supported)
            for row in supported:
                expected = row["expected"]
                start = time.perf_counter_ns()
                matrix = run_matrix(expected["probe_id"], expected["params"])
                elapsed = time.perf_counter_ns() - start
                _, errors = compare_matrix(matrix, expected, refs[row["id"]])
                if errors:
                    raise RuntimeError(f"Invalid evidence for {row['id']}. Run benchmarks.replay first.")
                times.append(elapsed)
        report["release_matrices"] = distribution(times)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", choices=REFERENCE_FILES, default="original", help="Select the benchmark set."
    )
    parser.add_argument("--rounds", type=int, default=5, help="Passes over all primary reports.")
    parser.add_argument("--replay", action="store_true", help="Also time supported release matrices.")
    parser.add_argument("--output", type=report_path, help="Save machine-specific timing data separately.")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Use one or more rounds.")
    data = json.dumps(measure(args.rounds, args.replay, args.dataset), indent=2)
    print(data)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(data + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
