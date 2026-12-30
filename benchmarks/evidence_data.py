"""Masked records for a paired editor replay. No issue bodies are distributed."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from .evidence_score import summarize_all

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
LOCK = BASE / "evidence-lock.json"
RESULTS = BASE / "evidence-results.json"
PUBLIC = ("queue", "topic", "roles")
SYNTHETIC = ("challenge", "pairs", "stress")


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def synthetic():
    rows = []
    for row in load(BASE / "claim-challenge.json"):
        rows.append(("challenge", {"id": row["id"], "labels": [row["expected"]]}, {"body": row["text"]}))
    for name, prefix in (("pairs", "workflow"), ("stress", "evidence")):
        labels = load(BASE / f"{prefix}-expected.json")
        for item in load(BASE / f"{prefix}-pairs.json"):
            for side in ("clear", "ambiguous"):
                expected = (
                    {"status": "ready", **labels[item["id"]]} if side == "clear" else {"status": "withhold"}
                )
                meta = {"id": item["id"] + "-" + side, "kind": item["kind"], "labels": [expected]}
                rows.append((name, meta, {"body": item[side]}))
    return rows


def run_editor(reports: list[dict]) -> list[dict]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("STILLBROKEN_")}
    env["PYTHON"] = sys.executable
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        ["node", "--experimental-strip-types", "web/tests/repair.mjs"],
        cwd=ROOT,
        input=json.dumps(reports),
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    if proc.returncode:
        raise ValueError(f"Editor replay failed. {proc.stderr[:640]}")
    data = json.loads(proc.stdout)
    if len(data) != len(reports):
        raise ValueError("Missing predictions.")
    return data


def public_inputs(directory: Path):
    """Temporary files from two independent labelers, read only for initial assembly."""
    for group in PUBLIC:

        def key(item):
            return (item["repo"].lower(), item["number"])

        issues = load(directory / group / "issues.json")
        judges = [
            load(directory / group / "labels.json"),
            load(directory / "second" / f"{group}-labels.json"),
        ]
        indexed = [{key(row): row for row in table} for table in judges]
        if any(set(table) != {key(r) for r in issues} or len(table) != len(issues) for table in indexed):
            raise ValueError("Reviewer labels do not match issue IDs.")
        for raw in issues:
            labels = []
            for table in indexed:
                label = table[key(raw)]
                result = {"status": label["status"]}
                if group == "roles" or label["status"] == "ready":
                    result["reported_version"] = label["reported_version"]
                if label["status"] == "ready":
                    result.update(probe_id=label["probe_id"], params=label["params"])
                labels.append(result)
            meta = {k: raw[k] for k in ("repo", "number", "created_at")}
            report = {k: raw[k] for k in ("repo", "title", "body")}
            yield group, {**meta, "labels": labels}, {**report, "component": group == "roles"}


def assemble(directory: Path) -> dict:
    """Build the local comparison. The prediction process receives only report fields."""
    frozen = load(LOCK)
    for folder, section in [(directory, "inputs"), (ROOT, "files")]:
        for name, expected in frozen[section].items():
            if digest(folder / name) != expected:
                raise ValueError(f"Frozen content changed: {name}.")
    records = [*synthetic(), *public_inputs(directory)]
    started = now()
    outcomes = run_editor([item for _, _, item in records])
    groups = {name: [] for name in (*SYNTHETIC, *PUBLIC)}
    for (name, meta, _), outcome in zip(records, outcomes, strict=True):
        groups[name].append({**meta, **outcome})
    return {
        "schema": 1,
        "lock": digest(LOCK),
        "started": started,
        "finished": now(),
        "fallback_target": "3.12",
        "groups": groups,
        "summary": summarize_all(groups),
    }
