"""Supplement the frozen setup checks for branch-dependent and repeated calls."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from .evidence_planner import _visible
from .state_guard import _UNREADABLE

_WORKER = Path(__file__).with_name("assertion_flow_worker.py")
_QUESTIONS = {
    "b": (
        "The example can take different paths before this call. "
        "Can you share the actual input from the failing path?"
    ),
    "r": (
        "The example calls the same method again on one object. "
        "Can you share a standalone example that includes the previous calls and their results?"
    ),
}


def _check(report, rows):
    fields = [_visible(report[key]) for key in ("title", "body") if report.get(key, "").strip()]
    # Skip an extra process when no example can bind an input or receiver.
    if not any("=" in text and ("if" in text or "." in text and text.count("(") > 1) for text in fields):
        return "0" * len(rows)
    sites = [(row["line"], row.get("symbol", {}).get("name", "").split(".")[-1]) for row in rows]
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
        if len(flags) == len(rows) and not flags.strip("0br"):
            return flags
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def protect(answer, report):
    """Preserve safe rows. Never promote an alternative over a rejected choice."""
    plan = answer["plan"]
    rows = ([plan] if plan else []) + answer["alternatives"]
    if not rows:
        return answer
    flags = _check(report, rows)
    if flags == "0" * len(rows):
        return answer
    if flags and (not plan or flags[0] == "0"):
        keep = [row for row, flag in zip(rows, flags, strict=True) if row is not plan and flag == "0"]
        if plan or keep:
            return dict(answer, alternatives=keep)

    question = _QUESTIONS[flags[0]] if flags else _UNREADABLE
    obsolete = {"validate", "compose", "mapping", "evidence", "review", "expectation", "abstain"}
    events = [event for event in answer["events"] if event["stage"] not in obsolete]
    events.append(dict(stage="abstain", detail=question))
    value = dict(answer, plan=None, alternatives=[], reason="context", question=question, events=events)
    value.pop("draft", None)
    value.pop("suggestion", None)
    return value
