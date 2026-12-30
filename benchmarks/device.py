"""Archive an Apple model run or verify its compatibility without requiring a Mac."""

from __future__ import annotations

import argparse
import copy
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

from .evaluate import DATASETS, HOLDOUT_SPLITS, SPLITS, aggregate, failed_outcome, fingerprint, score

OFFLINE = Path(__file__).with_name("results.json")
SNAPSHOT = OFFLINE.with_name("device.json")
KEYS = ("schema_version", "dataset_sha256", "catalog_sha256")
DECISION = ("status", "probe_id", "params", "reported_version")


def device_metadata() -> dict:
    """Record the measurement environment without any user or machine identifiers."""
    return {
        "engine": "Apple Foundation Models",
        "completed_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "system": f"macOS {platform.mac_ver()[0]}" if sys.platform == "darwin" else platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
    }


def _check_data(report: dict) -> tuple[str, ...]:
    groups = HOLDOUT_SPLITS if all("pair" in row for row in report["cases"]) else SPLITS
    if not report["cases"] or set(report["splits"]) != set(groups):
        raise ValueError("Archiving requires every group. Omit --split.")
    rows = [{k: v for k, v in r.items() if k != "results"} for r in report["cases"]]
    if fingerprint(rows) != report["dataset_sha256"]:
        raise ValueError("The report contents differ from their dataset fingerprint.")
    return groups


def compact(report: dict) -> dict:
    """Keep decisions and provenance only. Never store report text or commentary twice."""
    _check_data(report)
    outcomes = {}
    for case in report["cases"]:
        actual = case["results"]["device"]
        outcomes[case["id"]] = {key: actual[key] for key in DECISION}
    return {
        **{key: report[key] for key in KEYS},
        "device_meta": report["device_meta"],
        "local_model": report.get("local_model"),
        "outcomes": outcomes,
    }


def merge(offline: dict, snapshot: dict) -> dict:
    """Check identity, then recompute every device score using current scoring code."""
    groups = _check_data(offline)
    if any(snapshot[k] != offline[k] for k in KEYS):
        raise ValueError("Device and offline runs need the same schema, reports and catalog.")
    if snapshot.get("local_model") != offline.get("local_model"):
        raise ValueError("The device run must use the same planner release.")
    outcomes = snapshot["outcomes"]
    if set(outcomes) != {case["id"] for case in offline["cases"]}:
        raise ValueError("A device result is required for every report.")
    combined = copy.deepcopy(offline)
    for case in combined["cases"]:
        raw = outcomes[case["id"]]
        if raw["status"] == "error":
            result = failed_outcome(case["expected"], "No valid device plan was returned.")
        else:
            result = score(case["expected"], raw)
        case["results"]["device"] = result

    meta = snapshot["device_meta"]
    measured = datetime.fromisoformat(meta["completed_utc"]).date().isoformat()
    combined["device_meta"] = meta
    combined["device_info"] = (
        f"{meta['engine']} · {meta['system']} · {meta['architecture']} · {measured} UTC"
    )
    combined["splits"] = aggregate(combined["cases"], ("local", "rules", "device"), groups)
    return combined


def load_results(path: Path = OFFLINE) -> dict:
    """UI loader. A stale or malformed optional snapshot never hides offline results."""
    path = Path(path)
    offline = json.loads(path.read_text(encoding="utf-8"))
    if path.name == "validation-results.json":
        return offline
    snapshot = path.with_name(
        "holdout-device.json" if path.name == "holdout-results.json" else "device.json"
    )
    if not snapshot.is_file():
        return offline
    try:
        return merge(offline, json.loads(snapshot.read_text(encoding="utf-8")))
    except (KeyError, ValueError, TypeError, AttributeError, OSError):
        offline["device_warning"] = "The optional device results could not be verified."
        return offline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", nargs="?", type=Path, help="Full --include-device benchmark report.")
    parser.add_argument("--dataset", choices=DATASETS, default="original", help="Select the benchmark set.")
    parser.add_argument("--check", action="store_true", help="Verify the existing device snapshot offline.")
    args = parser.parse_args(argv)
    if args.check == bool(args.report):
        parser.error("Choose either a report file or --check.")
    offline_path = OFFLINE if args.dataset == "original" else OFFLINE.with_name("holdout-results.json")
    device_path = SNAPSHOT if args.dataset == "original" else SNAPSHOT.with_name("holdout-device.json")
    try:
        offline = json.loads(offline_path.read_text(encoding="utf-8"))
        if args.check:
            snapshot = json.loads(device_path.read_text(encoding="utf-8"))
        else:
            snapshot = compact(json.loads(args.report.read_text(encoding="utf-8")))
        combined = merge(offline, snapshot)
    except (KeyError, ValueError, TypeError, AttributeError, OSError) as exc:
        parser.error(f"Invalid snapshot or input report ({exc}).")
    if not args.check:
        device_path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    print(combined["device_info"])
    for split, metrics in combined["splits"].items():
        scores = metrics["modes"]["device"]
        noun = "error" if scores["errors"] == 1 else "errors"
        print(f"{split}: {scores['route_correct']}/{metrics['total']} routes, {scores['errors']} {noun}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
