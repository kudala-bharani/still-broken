"""Check live proposals for omitted setup, independently of the versioned planner."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from .evidence_planner import _visible

_WORKER = Path(__file__).with_name("state_guard_worker.py")
_SETUP = (
    "An earlier step may have changed the object or argument used here. "
    "Can you share a standalone call with the input as it was after that step?"
)
_MISSING = (
    "This example uses an input whose value isn't shown. "
    "Can you share a standalone call with the actual input?"
)
_UNREADABLE = (
    "I couldn't verify the setup for this example. Can you share a standalone call with literal inputs?"
)


def _check(report, rows):
    fields = [_visible(report[key]) for key in ("title", "body") if report.get(key, "").strip()]
    sites = [(row["line"], row.get("symbol", {}).get("name", ""), row.get("call", "")) for row in rows]
    try:
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(_WORKER)],
            input=json.dumps([fields, sites], ensure_ascii=False).encode(),
            capture_output=True,
            timeout=3,
            check=True,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        )
        flags = proc.stdout.decode("ascii")
        if len(flags) == len(rows) and not flags.strip("012"):
            return [int(flag) for flag in flags]
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def protect(answer, report):
    """Keep a safe selection intact and never offer a state-dependent alternative."""
    plan = answer["plan"]
    rows = ([plan] if plan else []) + answer["alternatives"]
    if not rows:
        return answer
    unsafe = _check(report, rows)
    if unsafe is not None and not any(unsafe):
        return answer
    if unsafe is not None and (not plan or not unsafe[0]):
        valid = [row for row, bad in zip(rows, unsafe, strict=True) if not bad and row is not plan]
        if plan or valid:
            return dict(answer, alternatives=valid)

    question = _UNREADABLE if unsafe is None else _MISSING if unsafe[0] == 2 else _SETUP
    obsolete = {"validate", "compose", "mapping", "evidence", "review", "expectation", "abstain"}
    events = [event for event in answer["events"] if event["stage"] not in obsolete]
    events.append(dict(stage="abstain", detail=question))
    value = dict(answer, plan=None, alternatives=[], reason="context", question=question, events=events)
    value.pop("draft", None)
    value.pop("suggestion", None)
    return value
