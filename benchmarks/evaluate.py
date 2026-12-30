"""Score one planner decision per report. No report code or release is executed here."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Callable

from stillbroken.runner import validate_params

CASES = Path(__file__).with_name("cases.json")
HOLDOUT = CASES.with_name("holdout.json")
SPLITS = ("eval", "dev", "variants")
HOLDOUT_SPLITS = ("eval", "variants")
DATASETS = {"original": (CASES, SPLITS), "holdout": (HOLDOUT, HOLDOUT_SPLITS)}
REPOS = {
    "click": "pallets/click",
    "jsonpath-ng": "jsonpath-ng/jsonpath-ng",
    "pydash": "dgilland/pydash",
}
STATUSES = {"ready", "clarify", "unsupported"}


def report_path(value: str) -> Path:
    """Keep ad hoc runs from overwriting the reference set or the offline scorecard."""
    path = Path(value)
    reserved = {
        "cases.json",
        "references.json",
        "results.json",
        "device.json",
        "holdout.json",
        "holdout-results.json",
        "holdout-device.json",
        "holdout-references.json",
        "validation.json",
        "validation-results.json",
        "validation-references.json",
    }
    resolved = path.resolve()
    root = CASES.resolve().parent.parent
    manifest = root / "scripts" / "contents.txt"
    # The release list also covers newer studies, wheel pins and trained assets.
    # Keep the original explicit set for historical reproductions without scripts/.
    if resolved.is_relative_to(root) and manifest.is_file():
        key = resolved.relative_to(root).as_posix().casefold()
        if key in {entry.casefold() for entry in manifest.read_text(encoding="utf-8").splitlines()}:
            raise ValueError("Choose a separate output path outside the bundled source and evidence.")
    if resolved.parent == CASES.resolve().parent and resolved.name.casefold() in reserved:
        raise ValueError("Choose a separate output path.")
    if CASES.resolve().parent / "archive" in resolved.parents:
        raise ValueError("Choose an output outside the benchmark archive.")
    return path


def fingerprint(obj: object) -> str:
    """Hash data, independent of indentation, key order or line endings in a JSON file."""
    encoded = json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def validate_cases(rows: list[dict], catalog: list[dict], *, grouped: bool = False) -> None:
    """Reject inconsistent labels and accidental crossover between primary families."""
    packages = {probe["id"]: probe["package"] for probe in catalog}
    seen_ids, seen_text, seen_sources = set(), set(), set()
    primary = {}
    if not rows:
        raise ValueError("The dataset is empty.")
    for row in rows:
        key = row["id"]
        text = " ".join(row["text"].lower().split())
        if not key or key in seen_ids or not text or text in seen_text:
            raise ValueError(f"{key}: missing or duplicate ID or report.")
        seen_ids.add(key)
        seen_text.add(text)
        if row["split"] not in SPLITS or row["package"] not in REPOS:
            raise ValueError(f"{key}: invalid split or package.")
        if not all(row[field].strip() for field in ("title", "family", "challenge", "reason")):
            raise ValueError(f"{key}: missing rationale or provenance.")
        if grouped:
            if row["split"] != "eval":
                raise ValueError(f"{key}: grouped validation uses a single primary split.")
            primary.setdefault(row["family"], row["package"])
        elif row["split"] != "variants":
            if row["family"] in primary or row["family"] != key:
                raise ValueError(f"{key}: one primary row per family is required.")
            primary[key] = row["package"]
        if row["origin"] == "github":
            prefix = f"https://github.com/{REPOS[row['package']]}/issues/"
            if not re.fullmatch(re.escape(prefix) + r"[1-9]\d*", row["url"] or ""):
                raise ValueError(f"{key}: expected a public issue URL for the named package.")
            if row["url"] in seen_sources or row["url"] in row["text"]:
                raise ValueError(f"{key}: duplicate or leaked source URL.")
            seen_sources.add(row["url"])
            date.fromisoformat(row["opened"])
        elif row["origin"] != "synthetic" or row["url"] is not None or row["opened"] is not None:
            raise ValueError(f"{key}: invalid source attribution.")

        expected = row["expected"]
        status = expected["status"]
        probe = expected["probe_id"]
        params = expected["params"]
        version = expected["reported_version"]
        if status not in STATUSES:
            raise ValueError(f"{key}: invalid status.")
        if status == "ready":
            if packages.get(probe) != row["package"] or validate_params(probe, params) != params:
                raise ValueError(f"{key}: check the expected probe and its complete parameters.")
            if version is not None and (
                not re.fullmatch(r"\d+\.\d+\.\d+", version) or version not in row["text"]
            ):
                raise ValueError(f"{key}: expected version must appear in the report.")
        elif probe is not None or params != {} or version is not None:
            raise ValueError(f"{key}: abstention labels must not contain a runnable plan.")
    for row in rows:
        if primary.get(row["family"]) != row["package"]:
            raise ValueError(f"{row['id']}: variant has no matching family.")


def validate_holdout(rows: list[dict], original: list[dict]) -> None:
    """Keep the fresh prompts separate while declaring families the catalog already covers."""
    known = {row["id"]: row for row in original if row["split"] != "variants"}
    ids = {row["id"]: row for row in rows}
    for key in ("id", "url", "text"):
        initial = {" ".join(row[key].lower().split()) for row in original if row[key]}
        if any(row[key] and " ".join(row[key].lower().split()) in initial for row in rows):
            raise ValueError(f"Holdout includes an original {key}.")
    for row in rows:
        old = row["overlap"]
        pair = row["pair"]
        if old is not None and (old not in known or known[old]["package"] != row["package"]):
            raise ValueError(f"{row['id']}: invalid prior family.")
        if row["expected"]["status"] == "ready" and (
            not old or known[old]["expected"]["probe_id"] != row["expected"]["probe_id"]
        ):
            raise ValueError(f"{row['id']}: the supported operation needs a known family link.")
        if row["split"] == "eval" and pair is None:
            continue
        other = ids.get(pair)
        if row["split"] != "variants" or not other or other["pair"] != row["id"]:
            raise ValueError(f"{row['id']}: each holdout variant requires a reciprocal pair.")
        if (
            other["family"] != row["family"]
            or other["overlap"] != old
            or {other["expected"]["status"], row["expected"]["status"]} != {"ready", "unsupported"}
        ):
            raise ValueError(f"{row['id']}: pairs must contrast opposite outcomes in one family.")


def load_cases(catalog: list[dict], path: Path = CASES) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    validate_cases(rows, catalog)
    if path == HOLDOUT:
        validate_holdout(rows, load_cases(catalog))
    return rows


def _decision(raw: dict) -> dict:
    """Record only the structured decision. Never publish logs or provider error messages."""
    if raw.get("error_code"):
        raise ValueError("Planner reported an error.")
    status = raw["status"]
    probe = raw["probe_id"]
    params = raw["params"]
    version = raw["reported_version"]
    if status not in STATUSES:
        raise ValueError("Invalid status.")
    if version is not None and not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid reported version.")
    if status == "ready":
        params = validate_params(probe, params)
    elif probe is not None or params != {}:
        raise ValueError("An abstention cannot include a runnable plan.")
    return {"status": status, "probe_id": probe, "params": params, "reported_version": version}


def score(expected: dict, actual: dict) -> dict:
    """A route avoids running the wrong operation. The strict score checks the details too."""
    decision = _decision(actual)
    should_run = expected["status"] == "ready"
    selected = decision["status"] == "ready"
    routed = selected == should_run and decision["probe_id"] == expected["probe_id"]
    params_ok = (routed and expected["params"] == decision["params"]) if should_run else None
    version_ok = (
        (routed and expected["reported_version"] == decision["reported_version"]) if should_run else None
    )
    errors = []
    if decision["status"] != expected["status"]:
        errors.append(f"Expected {expected['status']}, got {decision['status']}.")
    elif not routed:
        errors.append("Selected a different check.")
    if should_run and routed:
        if not params_ok:
            keys = sorted(k for k, v in expected["params"].items() if decision["params"].get(k) != v)
            errors.append(f"Parameter mismatch for {', '.join(keys)}.")
        if not version_ok:
            errors.append("The reported package version differs.")
    return {
        **decision,
        "route_correct": routed,
        "strict_correct": not errors,
        "params_correct": params_ok,
        "version_correct": version_ok,
        "errors": errors,
    }


def _predict(planner: Callable, row: dict, catalog: list[dict], mode: str) -> dict:
    """Only text and public catalog reach the model. Failures never earn abstention credit."""
    try:
        raw = planner(row["text"], copy.deepcopy(catalog), mode=mode, package=None)
        return score(row["expected"], raw)
    except Exception as exc:
        return failed_outcome(row["expected"], f"Plan unavailable or invalid ({type(exc).__name__}).")


def failed_outcome(expected: dict, message: str) -> dict:
    """Malformed and failed provider responses earn no credit."""
    supported = expected["status"] == "ready"
    return {
        "status": "error",
        "probe_id": None,
        "params": {},
        "reported_version": None,
        "route_correct": False,
        "strict_correct": False,
        "params_correct": False if supported else None,
        "version_correct": False if supported else None,
        "errors": [message],
    }


def _metrics(rows: list[dict], mode: str) -> dict:
    pairs = [(row["expected"]["status"] == "ready", row["results"][mode]) for row in rows]
    positive = [out for yes, out in pairs if yes]
    negative = [out for yes, out in pairs if not yes]
    hit = sum(out["route_correct"] for out in positive)
    safe = sum(out["route_correct"] for out in negative)
    ready = sum(out["status"] == "ready" for _, out in pairs)
    balanced = (hit / len(positive) + safe / len(negative)) / 2 if positive and negative else None
    return {
        "route_correct": hit + safe,
        "strict_correct": sum(out["strict_correct"] for _, out in pairs),
        "supported_correct": hit,
        "abstained_correctly": safe,
        "false_ready": sum(out["status"] == "ready" for out in negative),
        "wrong_probe": sum(out["status"] == "ready" and not out["route_correct"] for out in positive),
        "ready": ready,
        "params_correct": sum(out["params_correct"] for out in positive),
        "version_correct": sum(out["version_correct"] for out in positive),
        "errors": sum(out["status"] == "error" for _, out in pairs),
        "balanced_accuracy": round(balanced, 6) if balanced is not None else None,
        "ready_precision": round(hit / ready, 6) if ready else None,
    }


def summarize(rows: list[dict], modes: tuple[str, ...]) -> dict:
    supported = sum(row["expected"]["status"] == "ready" for row in rows)
    from_github = sum(row["origin"] == "github" for row in rows)
    return {
        "total": len(rows),
        "families": len({row["family"] for row in rows}),
        "supported": supported,
        "should_abstain": len(rows) - supported,
        "from_github": from_github,
        "synthetic": len(rows) - from_github,
        "modes": {mode: _metrics(rows, mode) for mode in modes},
    }


def aggregate(
    evaluated: list[dict],
    modes: tuple[str, ...],
    splits: tuple[str, ...] = SPLITS,
) -> dict:
    by_split = {}
    for split in splits:
        selected = [row for row in evaluated if row["split"] == split]
        by_split[split] = summarize(selected, modes)
        by_split[split]["by_challenge"] = {
            tag: summarize([r for r in selected if r["challenge"] == tag], modes)
            for tag in sorted({r["challenge"] for r in selected})
        }
        paired = {r["id"]: r for r in selected if r.get("pair")}
        pairs = [(r, paired[r["pair"]]) for r in paired.values() if r["expected"]["status"] == "ready"]
        if pairs:
            by_split[split]["pairs"] = {
                "total": len(pairs),
                "modes": {
                    mode: {
                        metric: sum(
                            a["results"][mode][metric] and b["results"][mode][metric] for a, b in pairs
                        )
                        for metric in ("route_correct", "strict_correct")
                    }
                    for mode in modes
                },
            }
    return by_split


def evaluate(
    rows: list[dict],
    catalog: list[dict],
    planner: Callable,
    modes: tuple[str, ...] = ("local", "rules"),
    splits: tuple[str, ...] = SPLITS,
    *,
    grouped: bool = False,
) -> dict:
    validate_cases(rows, catalog, grouped=grouped)
    evaluated = []
    for row in rows:
        if row["split"] not in splits:
            continue
        results = {mode: _predict(planner, row, catalog, mode) for mode in modes}
        evaluated.append({**row, "results": results})

    return {
        "schema_version": 1,
        "title": "Probe selection and abstention",
        "description": (
            "One decision per report. Primary cases are separate from development examples "
            "and related variants. This measures planning before any release tests run."
        ),
        "dataset_sha256": fingerprint(rows),
        "catalog_sha256": fingerprint(catalog),
        "splits": aggregate(evaluated, modes, splits),
        "cases": evaluated,
    }
