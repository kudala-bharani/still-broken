"""Frozen prospective scorer. See docs/prospective.md for the selection rule."""

from __future__ import annotations

from fractions import Fraction
import hashlib
from pathlib import Path

from stillbroken.claim import assess_claim
from stillbroken.guard import assess_plan
from stillbroken.planner import plan
from stillbroken.runner import catalog, release_info, validate_params

from .evaluate import fingerprint

MODES = ("rules", "local", "guard", "ablation", "claim")
TARGET = "3.12"
ROOT = Path(__file__).resolve().parents[1]
KEYS = ("status", "probe_id", "params", "reported_version")


def frozen_sources() -> dict[str, str]:
    files = [
        "docs/prospective.md",
        "benchmarks/claim_study.py",
        "stillbroken/guard.py",
        "stillbroken/runner/_catalog.py",
        "stillbroken/runner/_recipes.py",
        "stillbroken/runner/wheels.lock.json",
        "stillbroken/decision.py",
    ]
    for folder in ("stillbroken/planner", "stillbroken/claim"):
        files.extend(p.relative_to(ROOT).as_posix() for p in sorted((ROOT / folder).glob("*.py")))
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in files}


def predict(text: str, probes: list[dict], package: str | None = None) -> dict:
    """No labels enter this function. Public issues retain only the routing decision."""
    results = {}
    for mode in MODES:
        try:
            if mode == "guard":
                p = assess_plan(text, probes, package)
            elif mode in ("claim", "ablation"):
                p = assess_claim(text, probes, package, use_model=mode == "claim")
            else:
                p = plan(text, probes, package=package, mode=mode)
            if p["status"] not in {"ready", "clarify", "unsupported"}:
                raise ValueError("Unknown status.")
            if p["status"] == "ready":
                params = validate_params(p["probe_id"], p["params"])
                if fingerprint(p["params"]) != fingerprint(params):
                    raise ValueError("Incomplete inputs.")
            elif p["probe_id"] is not None or p["params"]:
                raise ValueError("Abstention includes runnable data.")
            results[mode] = {k: p[k] for k in (KEYS[:2] if package else KEYS)}
        except (ValueError, KeyError, TypeError, TimeoutError):
            results[mode] = {"status": "error", "probe_id": None}
    return results


def outcome(gold: dict, guess: dict, *, field: bool) -> str:
    if guess["status"] == "error":
        return "error"
    if gold["status"] != "ready":
        if guess["status"] == "ready":
            return "false"
        return "withheld" if guess["status"] == gold["status"] else "other_abstention"
    if guess["status"] != "ready":
        return "miss"
    if gold["probe_id"] != guess["probe_id"]:
        return "different"
    if field:
        return "correct"
    if fingerprint(gold["params"]) != fingerprint(guess["params"]):
        return "inputs"
    return "version" if gold["reported_version"] != guess["reported_version"] else "exact"


def counts(rows: list[dict], *, field: bool) -> dict:
    supported = sum(r["expected"]["status"] == "ready" for r in rows)
    summary = {"total": len(rows), "supported": supported, "other": len(rows) - supported}
    stats = {}
    good = "correct" if field else "exact"
    scored = {}
    for mode in MODES:
        labels = [outcome(r["expected"], r["results"][mode], field=field) for r in rows]
        scored[mode] = labels
        correct = labels.count(good)
        operations = correct + labels.count("inputs") + labels.count("version")
        proposed = sum(r["results"][mode]["status"] == "ready" for r in rows)
        stats[mode] = {
            "proposed": proposed,
            "operations": operations,
            "false": labels.count("false"),
            "miss": labels.count("miss"),
            "different": labels.count("different"),
            "errors": labels.count("error"),
            "status": sum(r["expected"]["status"] == r["results"][mode]["status"] for r in rows),
            "precision": round(correct / proposed, 6) if proposed else None,
        }
        if not field:
            stats[mode].update(
                exact=correct, inputs=labels.count("inputs"), version=labels.count("version")
            )
    pairs = {}
    for mode in MODES[:-1]:
        pairs[mode] = {
            "gained": sum(a == good and b != good for a, b in zip(scored["claim"], scored[mode])),
            "lost": sum(a != good and b == good for a, b in zip(scored["claim"], scored[mode])),
            "avoided": sum(a != "false" and b == "false" for a, b in zip(scored["claim"], scored[mode])),
            "added": sum(a == "false" and b != "false" for a, b in zip(scored["claim"], scored[mode])),
        }
    return {**summary, "modes": stats, "paired": pairs}


def select(challenge: dict, field: dict) -> dict:
    if (challenge["supported"], challenge["other"], field["total"]) != (30, 60, 90):
        raise ValueError("The preregistered sample is incomplete.")
    results, public = challenge["modes"], field["modes"]
    c, g = results["claim"], results["guard"]

    def precision(row):
        return Fraction(row["exact"], row["proposed"] or 1)

    criteria = {
        "operation_floor": c["operations"] >= 24,
        "exact_floor": c["exact"] >= 21,
        "false_ceiling": c["false"] <= 3,
        "retained_exact": c["exact"] >= g["exact"] - 2,
        "fewer_false": c["false"] < g["false"],
        "precision": c["proposed"] > 0 and all(precision(c) >= precision(results[m]) for m in MODES[:3]),
        "field_false": public["claim"]["false"] <= public["guard"]["false"],
        "field_operations": public["claim"]["operations"] >= public["guard"]["operations"] - 1,
    }
    return {"criteria": criteria, "default": "claim" if all(criteria.values()) else "local"}


def requests(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Deduplicate identical releases, inputs and targets across methods. No report text in requests."""
    by_id = {p["id"]: p for p in catalog()}
    plans, indices, links = [], {}, []
    for row in rows:
        link = {}
        for mode in MODES:
            p = row["results"][mode]
            if p["status"] != "ready":
                continue
            definition = by_id[p["probe_id"]]
            allowed = {r["version"] for r in release_info(definition["package"])}
            versions = set(definition["releases"])
            if p["reported_version"] in allowed:
                versions.add(p["reported_version"])
            request = {
                "probe_id": p["probe_id"],
                "params": p["params"],
                "reported": p["reported_version"],
                "target_python": TARGET,
                "versions": sorted(versions, key=lambda v: tuple(map(int, v.split(".")))),
            }
            idx = indices.setdefault(fingerprint(request), len(plans))
            if idx == len(plans):
                plans.append(request)
            link[mode] = idx
        links.append(link)
    return plans, links


def consequences(rows: list[dict], links: list[dict], records: list[dict]) -> dict:
    totals = {}
    for mode in MODES:
        upgrades = [
            r
            for r, ref in zip(rows, links, strict=True)
            if mode in ref and records[ref[mode]]["candidate"] is not None
        ]
        matches = [outcome(r["expected"], r["results"][mode], field=False) for r in upgrades]
        totals[mode] = {
            "upgrades": len(matches),
            "mismatched": len(matches) - matches.count("exact"),
            "on_abstention": matches.count("false"),
        }
    return totals
