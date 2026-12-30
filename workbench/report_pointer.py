"""Opt-in line lookup for the editor. No extracted answer crosses the API boundary."""

from __future__ import annotations

import re

from stillbroken.intake import report_text
from . import result_review


# A candidate is only a pointer. Even a cited literal can be the wrong type,
# a date fragment, a substring, an argument or a later operation's return value.
_CUE = re.compile(
    r"(?i)\b(?:expect(?:ed|ation|ing)?|should|desired|want(?:ed)?|correct|must|"
    r"assert|assertEqual|assertRaises|assertIs)\b|pytest\.raises\b"
)
_CALL = re.compile(r"\b[A-Za-z_]\w{0,100}\s*\(")
_CONTEXT = 450
MAX_GAP = 8
VERSION = "report-pointer/1"


def _nearby(lines, *, reverse):
    kept = []
    for line in reversed(lines) if reverse else lines:
        if sum(len(s) + 1 for s in kept) + len(line) > _CONTEXT:
            break
        kept.append(line)
    return "\n".join(reversed(kept) if reverse else kept).strip("\n")


def _locate(text, anchor, candidate):
    """Bound the range, require a local cue and skip intervening operations."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start, end = candidate.get("line"), candidate.get("end")
    if not (
        type(anchor) is type(start) is type(end) is int
        and 1 <= start <= end <= len(lines)
        and 1 <= anchor <= len(lines)
        and max(start - anchor, anchor - end) <= MAX_GAP
    ):
        return None
    excerpt = "\n".join(lines[start - 1 : end])
    if not excerpt.strip() or len(excerpt) > 1200 or candidate.get("quote") != excerpt:
        return None
    before = _nearby(lines[max(0, start - 4) : start - 1], reverse=True)
    after = _nearby(lines[end : end + 2], reverse=False)
    if not (_CUE.search(excerpt) or _CUE.search(before)):
        return None
    # Never link the selected input to a line discussing another operation.
    # Restricting this reader to simple examples is deliberate.
    lo, hi = min(anchor, start), max(anchor, end)
    for n in range(lo, hi + 1):
        if n != anchor and _CALL.search(lines[n - 1]):
            return None
    return {"line": start, "end": end, "quote": excerpt, "before": before, "after": after}


def redact(info, text, anchor):
    """Allowlist fields. Never return typed guesses or instructions to adopt them."""
    view = {k: info[k] for k in ("call", "conflict", "elapsed_ms", "route")}
    view.update(version=VERSION, state="unavailable" if info["state"] == "unavailable" else "unclear")
    if info["state"] == "offered" and isinstance(info.get("candidate"), dict):
        match = _locate(text, anchor, info["candidate"])
        if match:
            view.update(state="evidence", citation=match)
    return view


def attach(value, report, *, engine, enabled, cancel=None, progress=None):
    # Preserve the independently tested conflict check even with lookup off.
    # Handle the existing selector as an internal, untrusted retrieval step.
    value.pop("suggestion", None)
    result_review.attach(value, report, engine=engine, enabled=enabled, cancel=cancel, progress=progress)
    info = value.pop("suggestion", None)
    if info is None or not enabled:
        return
    plan = value["plan"]
    if plan.get("expected") is not None or info["call"] != plan["call"]:
        raise ValueError("A report citation requires an open expectation for the same call.")
    view = redact(info, report_text(report), plan.get("line"))
    value["suggestion"] = view
    for event in value["events"]:
        if event["stage"] == "expectation":
            event["detail"] = (
                "A nearby line may describe the requested behavior. The expected result is still blank."
                if view["state"] == "evidence"
                else "No reliable line selected. Review the report before entering an expected result."
            )
