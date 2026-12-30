"""Shipping comparison on new GitHub issues and the accumulated regression sets.

This module assembles the masked record. See benchmarks.recheck for the public
verifier and the read-only, hash-checked replay.
"""

from __future__ import annotations

from pathlib import Path

from . import recommendations as previous
from .evidence_data import BASE, digest, load, now
from .evidence_score import role_summary, summarize
from .public_sources import identity

LOCK = BASE / "recheck-lock.json"
RESULTS = BASE / "recheck-results.json"
ARCHIVES = (*previous.ARCHIVES, previous)
SYNTHETIC = previous.SYNTHETIC
# The fieldtest subset is scored twice. Only its first appearance counts
# toward the size of the public issue sample.
PUBLIC = (*previous.PUBLIC, "fieldtest", "downstream")
RELEASE = (*previous.RELEASE, "fieldtest_versions")
FRESH = ("fieldtest", "downstream")
COUNTS = {**previous.COUNTS, "fieldtest": 50, "fieldtest_versions": 50}


def verify_locks(directory: Path | None = None):
    for index, revision in enumerate(ARCHIVES, start=1):
        manifest = load(revision.LOCK)
        if load(revision.RESULTS)["lock"] != digest(revision.LOCK):
            raise ValueError("The recording refers to a different freeze.")
        for name, expected in manifest["files"].items():
            path = BASE.parent / name
            if name in previous.ARCHIVED:
                path = BASE / "archive" / f"fit-v{index}" / path.name
            if digest(path) != expected:
                raise ValueError(f"File drift at {name} in {revision.LOCK.name}.")
        if directory and any(digest(directory / k) != v for k, v in manifest["inputs"].items()):
            raise ValueError(f"Inputs changed for revision {index}.")
    previous.verify_files(LOCK, 5, directory)


def additional(directory: Path, name: str):
    version = name == "fieldtest_versions"
    group = "fieldtest" if version else name
    kind = "versions" if version else "labels"
    issues = load(directory / group / "issues.json")
    judges = []
    for path in (directory / group / (kind + ".json"), directory / "second" / f"{group}-{kind}.json"):
        table = load(path)
        by_id = {identity(r): r for r in table}
        if len(by_id) != len(table) or set(by_id) != set(map(identity, issues)):
            raise ValueError(f"The two sets of identifiers differ for {name}.")
        judges.append(by_id)
    for row in issues:
        report = {k: row[k] for k in ("repo", "title", "body")}
        meta = {k: row[k] for k in ("repo", "number", "created_at")}
        labels = []
        for table in judges:
            label = table[identity(row)]
            result = {"status": label["status"]}
            if version or result["status"] == "ready":
                result["reported_version"] = label["reported_version"]
            if result["status"] == "ready":
                result.update(probe_id=label["probe_id"], params=label["params"])
            labels.append(result)
        yield name, {**meta, "labels": labels}, {**report, "component": version}


def summary(groups: dict[str, list[dict]]) -> dict:
    main = previous.summary({name: groups[name] for name in previous.COUNTS})
    for name in FRESH:
        if name in groups:
            main[name] = summarize(groups[name])
    main["fieldtest_versions"] = role_summary(groups["fieldtest_versions"])
    rows = [r for k in FRESH for r in groups.get(k, ())]
    main["fresh"] = summarize(rows)
    main["all_editor"] = summarize(groups["queue"] + groups["topic"] + rows)
    return main


def assemble(directory: Path):
    verify_locks(directory)
    records = [*previous.synthetic(), *previous.third.public(directory), *previous.final_public(directory)]
    for name in (*FRESH, "fieldtest_versions"):
        records.extend(additional(directory, name))
    start = now()
    groups = previous.third.compare(records)
    expected = {**COUNTS, "downstream": load(LOCK)["downstream"]}
    if {k: len(v) for k, v in groups.items()} != {k: v for k, v in expected.items() if v}:
        raise ValueError("Missing reports.")
    return dict(
        schema=5,
        lock=digest(LOCK),
        started=start,
        finished=now(),
        fallback_target="3.12",
        groups=groups,
        summary=summary(groups),
    )
