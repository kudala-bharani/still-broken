"""Recheck all decisions with a last pair set and two new GitHub strata.

See the fixed question in docs/final-replay-plan.md. Network access is only
in the separate, explicit refresh path in benchmarks.recheck.
"""

from __future__ import annotations

from pathlib import Path

from . import confirmation as third
from .evidence_data import BASE, ROOT, digest, load, now
from .evidence_score import role_summary, summarize
from .public_sources import identity

LOCK = BASE / "recommendation-lock.json"
RESULTS = BASE / "recommendation-results.json"
PUBLIC = (*third.PUBLIC, "final")
SYNTHETIC = (*third.SYNTHETIC, "final_pairs")
RELEASE = (*third.RELEASE, "final")
COUNTS = {**third.COUNTS, "final": 90, "final_pairs": 48}
ARCHIVES = (third.first, third.second, third)
ARCHIVED = third.ARCHIVED | {"stillbroken/installation.py"}


def verify_files(lock, revision: int, directory: Path | None = None):
    content = load(lock)
    for name, expected in content["files"].items():
        source = ROOT / name
        if name in ARCHIVED and revision <= len(ARCHIVES):
            source = BASE / "archive" / f"fit-v{revision}" / source.name
        if digest(source) != expected:
            raise ValueError(f"File drift at {name} in {lock.name}.")
    if directory:
        for name, expected in content["inputs"].items():
            if digest(directory / name) != expected:
                raise ValueError(f"Original inputs changed: {name}.")


def verify_locks(directory: Path | None = None):
    for index, previous in enumerate(ARCHIVES, start=1):
        verify_files(previous.LOCK, index, directory)
        if load(previous.RESULTS)["lock"] != digest(previous.LOCK):
            raise ValueError(f"Lock mismatch at {previous.RESULTS.name}.")
    verify_files(LOCK, 4, directory)


def synthetic():
    yield from third.synthetic()
    expected = load(BASE / "recommendation-expected.json")
    for item in load(BASE / "recommendation-pairs.json"):
        label = expected[item["id"]]
        if item["probe_id"] != label["probe_id"]:
            raise ValueError("Reference test differs from pair.")
        for side in ("clear", "ambiguous"):
            target = {"status": "ready", **label} if side == "clear" else {"status": "withhold"}
            meta = {"id": item["id"] + "-" + side, "kind": item["kind"], "labels": [target]}
            yield "final_pairs", meta, {"body": item[side]}


def final_public(directory: Path):
    source = directory / "final"
    issues = load(source / "issues.json")
    index = {identity(r): r for r in load(source / "manifest.json")}
    reviews = []
    for file in (source / "labels.json", directory / "second/final-labels.json"):
        raw = load(file)
        table = {identity(r): {k: r[k] for k in ("status", "reported_version")} for r in raw}
        if len(table) != len(raw) or set(table) != set(index) or set(index) != set(map(identity, issues)):
            raise ValueError("Label or stratum missing.")
        reviews.append(table)
    for issue in issues:
        key = identity(issue)
        meta = {k: issue[k] for k in ("repo", "number", "created_at")}
        meta.update(stratum=index[key]["stratum"], labels=[r[key] for r in reviews])
        report = {k: issue[k] for k in ("repo", "title", "body")}
        yield "final", meta, {**report, "component": True}


def summary(groups: dict[str, list[dict]]) -> dict:
    out = {k: (role_summary(rows) if k in RELEASE else summarize(rows)) for k, rows in groups.items()}
    out["public"] = summarize(groups["queue"] + groups["topic"])
    for key in ("single", "multiple"):
        out[key] = role_summary([r for r in groups["final"] if r["stratum"] == key])
    return out


def assemble(directory: Path):
    verify_locks(directory)
    records = [*synthetic(), *third.public(directory), *final_public(directory)]
    started = now()
    groups = third.compare(records)
    if {k: len(v) for k, v in groups.items()} != COUNTS:
        raise ValueError("Incorrect sample sizes.")
    return dict(
        schema=4,
        lock=digest(LOCK),
        started=started,
        finished=now(),
        fallback_target="3.12",
        groups=groups,
        summary=summary(groups),
    )
