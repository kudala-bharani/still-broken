"""Run the planner benchmark. By default, print counts and make no network requests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from stillbroken.runner import catalog

from .evaluate import DATASETS, SPLITS, evaluate, load_cases, report_path

RESULTS = Path(__file__).with_name("results.json")


def report(result: dict) -> None:
    print("Split     Model     Routing  Strict   Supported  Abstain  False ready  Errors")
    for split, group in result["splits"].items():
        for mode, scores in group["modes"].items():
            total, pos, neg = group["total"], group["supported"], group["should_abstain"]
            fields = (
                f"{scores['route_correct']}/{total}",
                f"{scores['strict_correct']}/{total}",
                f"{scores['supported_correct']}/{pos}",
                f"{scores['abstained_correctly']}/{neg}" if neg else "—",
                f"{scores['false_ready']}/{neg}" if neg else "—",
            )
            print(
                f"{split:<9} {mode:<9} {fields[0]:<8} {fields[1]:<8} {fields[2]:<10} "
                f"{fields[3]:<8} {fields[4]:<12} {scores['errors']}"
            )
        if "pairs" in group:
            for mode, metrics in group["pairs"]["modes"].items():
                print(
                    f"  {mode}: {metrics['route_correct']}/{group['pairs']['total']} pairs routed, "
                    f"{metrics['strict_correct']}/{group['pairs']['total']} pairs exact."
                )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--write", action="store_true", help="Regenerate the checked-in offline results.")
    output.add_argument("--check", action="store_true", help="Fail if the offline results have changed.")
    output.add_argument("--output", type=report_path, help="Write a separate JSON report.")
    parser.add_argument("--split", choices=SPLITS, help="Score a single group.")
    parser.add_argument("--dataset", choices=DATASETS, default="original", help="Select the benchmark set.")
    parser.add_argument(
        "--include-llm",
        action="store_true",
        help="Also send each selected benchmark report to the configured model. Provider fees may apply.",
    )
    parser.add_argument(
        "--include-device",
        action="store_true",
        help="Also run the optional on-device Apple model. Requires the local reviewer binary.",
    )
    args = parser.parse_args(argv)
    path_cases, groups = DATASETS[args.dataset]
    reference = RESULTS if args.dataset == "original" else RESULTS.with_name("holdout-results.json")
    if args.split and args.split not in groups:
        parser.error("The holdout has only primary (eval) and paired (variants) examples.")
    if args.split and (args.write or args.check):
        parser.error("The reference report covers every split. Use --output for a subset.")
    if (args.include_llm or args.include_device) and not args.output:
        parser.error("Use --output to keep optional model runs separate from offline results.")

    from stillbroken.planner import plan, planner_info

    modes = ("local", "rules")
    if args.include_llm:
        configured = any(m["id"] == "llm" and m["available"] for m in planner_info()["modes"])
        if not configured:
            parser.error("Configure the optional model before running --include-llm.")
        modes += ("llm",)

    if args.include_device:
        from stillbroken.review import available, device_plan

        if not available():
            parser.error("The Apple model is unavailable. Check the local reviewer setup.")
        modes += ("device",)

    def dispatch(text: str, probes: list[dict], *, mode: str, package: str | None) -> dict:
        if mode == "device":
            return device_plan(text, probes, package=package)
        return plan(text, probes, mode=mode, package=package)

    probes = catalog()
    splits = (args.split,) if args.split else groups
    result = evaluate(load_cases(probes, path_cases), probes, dispatch, modes=modes, splits=splits)
    if args.dataset == "holdout":
        result["title"] = "New reports and paired controls"
        result["description"] = (
            "Primary reports use new wording for known operations and additional public issues. "
            "Paired controls change one request to test whether the planner should stop."
        )
    result["local_model"] = planner_info()["local"]
    if args.include_device:
        from .device import device_metadata

        result["device_meta"] = device_metadata()
    report(result)
    return finish(result, args, reference)


def finish(result: dict, args: argparse.Namespace, reference: Path) -> int:
    """Validate or export a measured scorecard. Inference errors block reference writes."""
    errors = sum(m["errors"] for g in result["splits"].values() for m in g["modes"].values())
    if args.check:
        if not reference.exists() or json.loads(reference.read_text(encoding="utf-8")) != result:
            print(
                "Reference results changed. Inspect the differences before running --write.",
                file=sys.stderr,
            )
            return 1
    path = reference if args.write and not errors else args.output
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {path}")
    if errors:
        print(f"{errors} planner errors. No reference results were updated.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
