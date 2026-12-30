"""Replay the three editors on identical reports, scoring only after prediction.

Run `python -m benchmarks.recheck` for offline validation or a fresh replay.
No public issue body is needed to verify the arithmetic.
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
import json
import os
from pathlib import Path
from shutil import copy2, copytree
import subprocess
import sys
from tempfile import TemporaryDirectory

from stillbroken.runner._pins import wheel_dir

from . import evidence_data as first
from .evidence_data import BASE, ROOT, digest, load, now, public_inputs, synthetic
from .evidence_score import role_summary, summarize

LOCK = BASE / "replication-lock.json"
RESULTS = BASE / "replication-results.json"
ARCHIVE = BASE / "archive" / "fit-v1"
RELEASE = ("roles", "replication")
PUBLIC = (*first.PUBLIC, "replication")
SYNTHETIC = (*first.SYNTHETIC, "controls")
COUNTS = dict(challenge=90, pairs=60, stress=40, queue=90, topic=60, roles=72, controls=48, replication=80)


def controls():
    expected = load(BASE / "replication-expected.json")
    for item in load(BASE / "replication-pairs.json"):
        label = expected[item["id"]]
        if item["probe_id"] != label["probe_id"]:
            raise ValueError("Mismatched reference.")
        for side in ("clear", "ambiguous"):
            target = {"status": "ready", **label} if side == "clear" else {"status": "withhold"}
            meta = {"id": item["id"] + "-" + side, "kind": item["kind"], "labels": [target]}
            yield "controls", meta, {"body": item[side]}


def replication_inputs(directory: Path):
    def key(row):
        return (row["repo"].lower(), row["number"])

    rows = load(directory / "replication/issues.json")
    judges = []
    for path in ("replication/labels.json", "second/replication-labels.json"):
        labels = load(directory / path)
        table = {key(r): {k: r[k] for k in ("status", "reported_version")} for r in labels}
        if len(table) != len(labels) or set(table) != set(map(key, rows)):
            raise ValueError("Replication labels and reports differ.")
        judges.append(table)
    for row in rows:
        report = {k: row[k] for k in ("repo", "title", "body")}
        meta = {k: row[k] for k in ("repo", "number", "created_at")}
        meta["labels"] = [table[key(row)] for table in judges]
        yield "replication", meta, {**report, "component": True}


def previous_source(name: str) -> Path:
    path = ARCHIVE / Path(name).name
    return path if name.startswith("stillbroken/") and path.is_file() else ROOT / name


def check_locks(directory: Path | None = None) -> None:
    for path in (first.LOCK, LOCK):
        manifest = load(path)
        for name, expected in manifest["files"].items():
            file = previous_source(name) if path == first.LOCK else ROOT / name
            if digest(file) != expected:
                raise ValueError(f"Source differs from {path.name}: {name}")
        if directory:
            for name, expected in manifest["inputs"].items():
                if digest(directory / name) != expected:
                    raise ValueError(f"Input changed: {name}")


@contextmanager
def previous_editor():
    """Give the first revision its own Python import root and wheel cache."""
    with TemporaryDirectory(prefix="editor-") as workspace:
        folder = Path(workspace)
        copytree(ROOT / "stillbroken", folder / "stillbroken")
        for source in ARCHIVE.glob("*.py"):
            copy2(source, folder / "stillbroken" / source.name)
        files = [
            "benchmarks/__init__.py",
            "benchmarks/evidence_study.py",
            "web/src/api.ts",
            "web/tests/repair.mjs",
            "web/tests/workflow.mjs",
        ]
        for name in files:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            copy2(ROOT / name, folder / name)
        # Copy just the pinned wheel directory. A checkout can be on a
        # different volume or on Windows with no symlink permission.
        copytree(wheel_dir(), folder / ".work" / "wheels")
        yield folder


def compare(records):
    """The editor subprocess receives only body, title, repo and task type."""
    reports = [report for _, _, report in records]
    if any(set(r) - {"title", "body", "repo", "component"} for r in reports):
        raise ValueError("Report contains unexpected evaluation metadata.")
    current = first.run_editor(reports)
    with previous_editor() as folder:
        env = {k: v for k, v in os.environ.items() if not k.startswith("STILLBROKEN_")}
        proc = subprocess.run(
            ["node", "--experimental-strip-types", "web/tests/repair.mjs"],
            cwd=folder,
            env={**env, "PYTHON": sys.executable},
            timeout=300,
            check=True,
            input=json.dumps(reports),
            text=True,
            stdout=subprocess.PIPE,
        )
        replay = json.loads(proc.stdout)
    groups = defaultdict(list)
    for (name, meta, _), later, earlier in zip(records, current, replay, strict=True):
        if earlier["sha256"] != later["sha256"] or earlier["before"] != later["before"]:
            raise ValueError("The two baseline passes disagree.")
        groups[name].append({**meta, **later, "initial": earlier["after"]})
    return dict(groups)


def summary(groups):
    results = {}
    for name, rows in {**groups, "public": groups["queue"] + groups["topic"]}.items():
        score = role_summary if name in RELEASE else summarize
        report = score(rows)
        earlier = score([{**r, "before": r["initial"]} for r in rows])
        report["initial"] = earlier["before"]
        if "paired" in earlier:
            report["since_initial"] = earlier["paired"]
        results[name] = report
    return results


def assemble(directory: Path) -> dict:
    """One-time assembly with the original local inputs and both sets of labels."""
    check_locks(directory)
    records = [*synthetic(), *public_inputs(directory), *controls(), *replication_inputs(directory)]
    start = now()
    groups = compare(records)
    if {k: len(v) for k, v in groups.items()} != COUNTS:
        raise ValueError("Incorrect sample sizes.")
    return {
        "schema": 2,
        "lock": digest(LOCK),
        "started": start,
        "finished": now(),
        "fallback_target": "3.12",
        "groups": groups,
        "summary": summary(groups),
    }
