"""Evaluate the frozen independent set. No wheel execution, network or external models."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Callable

from stillbroken.runner import catalog

from .evaluate import HOLDOUT, evaluate, load_cases, report_path, summarize, validate_cases
from .run import finish, report

CASES = Path(__file__).with_name("validation.json")
RESULTS = CASES.with_name("validation-results.json")
MODES = ("guard", "local", "rules")


def load_validation(probes: list[dict], path: Path = CASES) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    validate_cases(rows, probes, grouped=True)
    initial = load_cases(probes)
    previous = initial + load_cases(probes, HOLDOUT)
    for key in ("id", "url", "text"):
        known = {" ".join(row[key].lower().split()) for row in previous if row[key]}
        if any(row[key] and " ".join(row[key].lower().split()) in known for row in rows):
            raise ValueError(f"The validation set reuses an earlier {key}.")

    # Two descriptions per supported operation. Keep their family IDs identical
    # so neither the UI nor analyses treat them as independent new operations.
    operations = {r["id"]: r["expected"]["probe_id"] for r in initial if r["split"] != "variants"}
    supported = Counter()
    for row in rows:
        if row["expected"]["status"] == "ready":
            probe = row["expected"]["probe_id"]
            if operations.get(row["overlap"]) != probe or row["family"] != probe:
                raise ValueError(f"{row['id']}: incorrect operation family.")
            supported[probe] += 1
        elif row["family"] != row["id"] or row["overlap"] is not None:
            raise ValueError(f"{row['id']}: invalid family for an abstention.")
    if supported != Counter({p["id"]: 2 for p in probes}):
        raise ValueError("Each supported operation must have two independent prompts.")
    return rows


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 6) if denominator else None


def add_plan_metrics(group: dict, rows: list[dict]) -> None:
    """A ready proposal can be wrong through its operation, inputs or package version."""
    for mode, counts in group["modes"].items():
        exact = sum(
            row["expected"]["status"] == "ready" and row["results"][mode]["strict_correct"] for row in rows
        )
        counts.update(
            exact_plans=exact,
            plan_precision=_ratio(exact, counts["ready"]),
            coverage=_ratio(counts["ready"], group["total"]),
            supported_coverage=_ratio(counts["supported_correct"], group["supported"]),
            exact_recall=_ratio(exact, group["supported"]),
        )


def select_default(counts: dict) -> dict:
    """Apply the thresholds in docs/selection.md using exact counts before rounding."""
    thresholds = {"minimum_supported": 16, "minimum_exact": 14, "maximum_false_ready": 2}
    eligible = [
        mode
        for mode in MODES
        if counts[mode]["supported_correct"] >= thresholds["minimum_supported"]
        and counts[mode]["exact_plans"] >= thresholds["minimum_exact"]
        and counts[mode]["false_ready"] <= thresholds["maximum_false_ready"]
    ]

    def precision(mode: str) -> Fraction:
        row = counts[mode]
        return Fraction(row["exact_plans"], row["ready"]) if row["ready"] else Fraction(0)

    standalone = [mode for mode in eligible if mode != "guard"]
    if "guard" in eligible and precision("guard") >= max(precision("local"), precision("rules")):
        chosen = "guard"
    elif standalone:
        chosen = max(
            standalone, key=lambda mode: (precision(mode), -counts[mode]["false_ready"], mode == "rules")
        )
    else:
        chosen = None
    return {**thresholds, "mode": chosen or "local", "review_only": chosen is None, "eligible": eligible}


def measure(rows: list[dict], probes: list[dict], dispatch: Callable) -> dict:
    result = evaluate(rows, probes, dispatch, modes=MODES, splits=("eval",), grouped=True)
    result["title"] = "Independent validation"
    result["description"] = (
        "New reports held back from guard development. Each of the ten supported operations "
        "appears twice. Plan precision checks the exact inputs and version among ready proposals."
    )
    group = result["splits"]["eval"]
    cases = result["cases"]
    add_plan_metrics(group, cases)
    result["selection"] = select_default(group["modes"])
    for challenge, subset in group["by_challenge"].items():
        add_plan_metrics(subset, [row for row in cases if row["challenge"] == challenge])
    group["by_origin"] = {}
    for origin in ("github", "synthetic"):
        subset = [row for row in cases if row["origin"] == origin]
        group["by_origin"][origin] = summarize(subset, MODES)
        add_plan_metrics(group["by_origin"][origin], subset)
    return result


def dispatch(text: str, probes: list[dict], *, mode: str, package: str | None) -> dict:
    """All three planners receive the report and public catalog without a package hint."""
    if mode == "guard":
        from stillbroken.guard import assess_plan

        return assess_plan(text, probes, package=package)
    from stillbroken.planner import plan

    return plan(text, probes, mode=mode, package=package)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--write", action="store_true", help="Refresh the checked-in validation snapshot.")
    action.add_argument("--check", action="store_true", help="Check the saved snapshot for drift.")
    action.add_argument("--output", type=report_path, help="Save a separate JSON report.")
    args = parser.parse_args(argv)

    from stillbroken import guard
    from stillbroken.planner import planner_info

    probes = catalog()
    result = measure(load_validation(probes), probes, dispatch)
    result["local_model"] = planner_info()["local"]
    result["guard_version"] = guard.MODEL_VERSION
    source = Path(guard.__file__).read_text(encoding="utf-8")
    result["guard_sha256"] = hashlib.sha256(source.encode("utf-8")).hexdigest()
    report(result)
    group = result["splits"]["eval"]
    for mode, counts in group["modes"].items():
        precision = counts["plan_precision"]
        display = f"{precision:.1%}" if precision is not None else "undefined"
        print(
            f"{mode}: {counts['exact_plans']}/{group['supported']} supported plans exact, "
            f"{counts['ready']}/{group['total']} proposed, {display} plan precision."
        )
    choice = result["selection"]
    print("Selected", choice["mode"] + (" (review-only fallback)" if choice["review_only"] else ""))
    return finish(result, args, RESULTS)


if __name__ == "__main__":
    raise SystemExit(main())
