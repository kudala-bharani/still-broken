"""First-run confirmation record and release advice replay. See docs/confirmation-plan.md."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from . import evidence_data as first
from . import replication as second
from .evidence_data import BASE, ROOT, digest, load, now
from .evidence_score import role_summary, summarize
from .public_sources import identity

LOCK = BASE / "confirmation-lock.json"
RESULTS = BASE / "confirmation-results.json"
RELEASE = (*second.RELEASE, "confirm")
PUBLIC = (*second.PUBLIC, "confirm")
SYNTHETIC = (*second.SYNTHETIC, "unseen")
COUNTS = {**second.COUNTS, "anchors": 8, "confirm": 100, "unseen": 64}
ARCHIVED = frozenset({"stillbroken/releases.py", "stillbroken/report_fit.py"})


def verify_locks(directory: Path | None = None):
    """Prior revisions have immutable sources for each subsequently edited file."""
    for index, (lock, results) in enumerate(
        ((first.LOCK, first.RESULTS), (second.LOCK, second.RESULTS), (LOCK, RESULTS)), start=1
    ):
        manifest = load(lock)
        if results.exists() and load(results)["lock"] != digest(lock):
            raise ValueError(f"Results and lock disagree for {lock.name}.")
        for name, expected in manifest["files"].items():
            path = ROOT / name
            if index < 3 and name in ARCHIVED:
                path = BASE / "archive" / f"fit-v{index}" / path.name
            if digest(path) != expected:
                raise ValueError(f"Source drift from {lock.name}: {name}")
        if directory:
            for name, expected in manifest["inputs"].items():
                if digest(directory / name) != expected:
                    raise ValueError(f"Local input drift in {name}.")


def synthetic():
    yield from first.synthetic()
    yield from second.controls()
    expected = load(BASE / "confirmation-expected.json")
    for item in load(BASE / "confirmation-pairs.json"):
        label = expected[item["id"]]
        if item["probe_id"] != label["probe_id"]:
            raise ValueError("Mismatched reference.")
        for side in ("clear", "ambiguous"):
            target = {"status": "ready", **label} if side == "clear" else {"status": "withhold"}
            meta = {"id": item["id"] + "-" + side, "kind": item["kind"], "labels": [target]}
            yield "unseen", meta, {"body": item[side]}


def public(directory: Path):
    """Use the frozen temporary issue exports during the first run only."""
    yield from first.public_inputs(directory)
    yield from second.replication_inputs(directory)
    for name in ("anchors", "confirm"):
        rows = load(directory / name / "issues.json")
        judges = []
        for path in (directory / name / "labels.json", directory / "second" / f"{name}-labels.json"):
            labels = load(path)
            table = {identity(r): r for r in labels}
            if len(table) != len(labels) or set(table) != set(map(identity, rows)):
                raise ValueError("Reference records differ from report IDs.")
            judges.append(table)
        for row in rows:
            meta = {k: row[k] for k in ("repo", "number", "created_at")}
            meta["labels"] = []
            for table in judges:
                label = table[identity(row)]
                result = {"status": label["status"]}
                if name == "confirm" or result["status"] == "ready":
                    result["reported_version"] = label["reported_version"]
                if result["status"] == "ready":
                    result.update(probe_id=label["probe_id"], params=label["params"])
                meta["labels"].append(result)
            report = {k: row[k] for k in ("repo", "title", "body")}
            yield name, meta, {**report, "component": name in RELEASE}


def compare(records):
    reports = [r for _, _, r in records]
    if any(set(r) - {"title", "body", "repo", "component"} for r in reports):
        raise ValueError("Unexpected input metadata.")
    predictions = first.run_editor(reports)
    groups = defaultdict(list)
    for (name, meta, _), action in zip(records, predictions, strict=True):
        groups[name].append({**meta, **action})
    return dict(groups)


def summary(groups):
    result = {
        name: (role_summary(rows) if name in RELEASE else summarize(rows)) for name, rows in groups.items()
    }
    result["public"] = summarize(groups["queue"] + groups["topic"])
    return result


def assemble(directory: Path):
    verify_locks(directory)
    records = [*synthetic(), *public(directory)]
    start = now()
    groups = compare(records)
    if {k: len(v) for k, v in groups.items()} != COUNTS:
        raise ValueError("Incorrect sample sizes.")
    return dict(
        schema=3,
        lock=digest(LOCK),
        started=start,
        finished=now(),
        fallback_target="3.12",
        groups=groups,
        summary=summary(groups),
    )
