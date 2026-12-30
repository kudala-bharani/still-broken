"""Strict private record import, deterministic scoring and within-person comparisons."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
from statistics import mean, median

from stillbroken.json_input import read_object

from .cases import CASES, LETTERS, LIMIT_MS, MAX_RUNS, schedule

SCHEMA = "stillbroken.local-developer-study/1"
DECISIONS = ("fixed", "persists", "clarify", "skip", "timeout")
DRAFTS = ("exact", "partial", "misleading")
_ROW = {
    "case",
    "arm",
    "choice",
    "elapsed_ms",
    "runs",
    "evidence",
    "confirmed_ms",
    "draft",
    "route",
    "draft_ms",
    "tried_draft",
    "last_draft",
}


def _protocol():
    study = Path(__file__).parent
    root = study.parent
    paths = [*root.glob("*.py"), root / "model.lock.json"]
    paths.extend(path for path in study.iterdir() if path.suffix in (".py", ".css", ".html", ".js"))
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(str(path.relative_to(root)).encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


PROTOCOL = _protocol()


def _require(condition):
    if not condition:
        raise ValueError("Invalid or incompatible study record.")


def _time(number):
    return type(number) is int and 0 <= number <= LIMIT_MS


def _validate_row(row, case, arm):
    _require(type(row) is dict and row.keys() == _ROW)
    _require(row["case"] == case.code and row["arm"] == arm)
    choice, evidence = row["choice"], row["evidence"]
    _require(choice in DECISIONS and _time(row["elapsed_ms"]))
    _require((choice == "timeout") == (row["elapsed_ms"] == LIMIT_MS))
    _require(type(row["runs"]) is int and 0 <= row["runs"] <= MAX_RUNS)
    _require(evidence in ("none", "inconclusive", "other", "fixed", "persists"))
    _require((row["runs"] == 0) == (evidence == "none"))
    if choice in ("fixed", "persists"):
        _require(evidence not in ("none", "inconclusive"))
    if evidence in ("fixed", "persists"):
        _require(case.answer == evidence)
    if row["confirmed_ms"] is not None:
        _require(case.answer == "fixed" and row["runs"] > 0)
        _require(_time(row["confirmed_ms"]) and row["confirmed_ms"] <= row["elapsed_ms"])
        _require(evidence == "fixed" or row["runs"] > 1)
    else:
        _require(evidence != "fixed")
    draft = row["draft"]
    if arm == "manual":
        _require(draft == row["route"] == "manual" and row["draft_ms"] is None)
    else:
        _require(draft in (*DRAFTS, "abstained", "unavailable", "pending"))
        if draft == "pending":
            _require(choice in ("timeout", "skip") and row["runs"] == 0)
            _require(row["route"] == "pending" and row["draft_ms"] is None)
        else:
            _require(row["route"] in ("literal", "model", "fallback", "error"))
            _require(_time(row["draft_ms"]) and row["draft_ms"] <= row["elapsed_ms"])
            if row["confirmed_ms"] is not None:
                _require(row["draft_ms"] <= row["confirmed_ms"])
            _require(row["route"] != "error" or draft == "unavailable")
        if draft in ("exact", "partial"):
            _require(case.answer != "clarify")
    _require(type(row["tried_draft"]) is bool and type(row["last_draft"]) is bool)
    if row["tried_draft"]:
        _require(draft in DRAFTS and row["runs"] > 0)
        _require(row["last_draft"] or row["runs"] > 1)
    if row["last_draft"]:
        _require(row["tried_draft"])
        _require(draft != "misleading" or evidence not in ("fixed", "persists"))


def validate(record):
    _require(
        type(record) is dict
        and record.keys()
        == {
            "schema",
            "protocol",
            "session",
            "schedule",
            "backend",
            "assistant",
            "answers",
        }
    )
    _require(record["schema"] == SCHEMA and record["protocol"] == PROTOCOL)
    _require(type(record["session"]) is str and re.fullmatch(r"[0-9a-f]{32}", record["session"]))
    _require(record["schedule"] in tuple(LETTERS))
    _require(record["backend"] in ("macos", "docker", "podman"))
    _require(record["assistant"] in ("local-model", "local-rules"))
    _require(type(record["answers"]) is list and len(record["answers"]) == len(CASES))
    for row, (case, arm) in zip(record["answers"], schedule(record["schedule"])):
        _validate_row(row, case, arm)
        if record["assistant"] == "local-rules":
            _require(row["route"] not in ("model", "fallback"))


def read_record(path):
    """Read a small regular file only. Never echo contents or filenames on failure."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and info.st_size <= 32_768)
        raw = stream.read(32_769)
        _require(len(raw) <= 32_768)
    record = read_object(raw.decode("utf-8"))
    validate(record)
    return record


def _correct(row, case):
    return row["choice"] == case.answer and (case.answer == "clarify" or row["evidence"] == case.answer)


def _condition(pairs):
    correct = [row["elapsed_ms"] for row, case in pairs if _correct(row, case)]
    changed = [row for row, case in pairs if case.answer == "fixed"]
    overclaims = sum(
        row["choice"] in ("fixed", "persists") and not _correct(row, case) for row, case in pairs
    )
    return {
        "correct_pct": 100 * len(correct) / len(pairs),
        "confirmed_change_pct": 100
        * sum(row["confirmed_ms"] is not None for row in changed)
        / len(changed),
        "change_capped_ms": mean(
            row["confirmed_ms"] if row["confirmed_ms"] is not None else LIMIT_MS for row in changed
        ),
        "capped_ms": mean(correct + [LIMIT_MS] * (len(pairs) - len(correct))),
        "correct_only_median_ms": median(correct) if correct else None,
        "overclaims": overclaims,
        "clarifications": sum(row["choice"] == "clarify" for row, _ in pairs),
        "unnecessary_clarifications": sum(
            row["choice"] == "clarify" and case.answer != "clarify" for row, case in pairs
        ),
        "skips": sum(row["choice"] == "skip" for row, _ in pairs),
        "timeouts": sum(row["choice"] == "timeout" for row, _ in pairs),
        "inconclusive": sum(row["evidence"] == "inconclusive" for row, _ in pairs),
    }


def _person(record):
    tasks = list(zip(record["answers"], schedule(record["schedule"])))
    result = {
        arm: _condition([(row, case) for row, (case, condition) in tasks if condition == arm])
        for arm in ("manual", "assisted")
    }
    result["assisted_minus_manual"] = {
        key: None if left is None or result["assisted"][key] is None else result["assisted"][key] - left
        for key, left in result["manual"].items()
    }
    return result


def _paired(people, metric):
    pairs = [(p["manual"][metric], p["assisted"][metric]) for p in people]
    pairs = [(left, right) for left, right in pairs if left is not None and right is not None]
    combine = median if metric == "correct_only_median_ms" else mean
    return {
        "included": len(pairs),
        "excluded": len(people) - len(pairs),
        "manual": round(combine(left for left, _ in pairs), 2) if pairs else None,
        "assisted": round(combine(right for _, right in pairs), 2) if pairs else None,
        "assisted_minus_manual": round(combine(right - left for left, right in pairs), 2)
        if pairs
        else None,
    }


def _assistance(records):
    pairs = [
        (row, case)
        for record in records
        for row, (case, arm) in zip(record["answers"], schedule(record["schedule"]))
        if arm == "assisted"
    ]
    adopted = [row for row, _ in pairs if row["last_draft"] and row["choice"] in ("fixed", "persists")]
    return {
        "tasks": len(pairs),
        "routes": {
            route: sum(row["route"] == route for row, _ in pairs)
            for route in ("literal", "model", "fallback", "error", "pending")
        },
        **{
            kind: sum(row["draft"] == kind for row, _ in pairs)
            for kind in (*DRAFTS, "abstained", "unavailable", "pending")
        },
        "abstained_on_missing_details": sum(
            row["draft"] == "abstained" and case.answer == "clarify" for row, case in pairs
        ),
        "tried_unchanged": sum(row["tried_draft"] for row, _ in pairs),
        "adopted": len(adopted),
        "misleading_adopted": sum(row["draft"] == "misleading" for row in adopted),
    }


def aggregate(records):
    records = list(records)
    _require(bool(records))
    for record in records:
        validate(record)
    _require(len({record["session"] for record in records}) == len(records))
    _require(len({(record["backend"], record["assistant"]) for record in records}) == 1)
    counts = {letter: sum(record["schedule"] == letter for record in records) for letter in LETTERS}
    people = [_person(record) for record in records]
    return {
        "protocol": PROTOCOL,
        "backend": records[0]["backend"],
        "assistant": records[0]["assistant"],
        "sessions": len(people),
        "schedules": counts,
        "balanced": len(set(counts.values())) == 1,
        "time_cap_ms": LIMIT_MS,
        "paired": {metric: _paired(people, metric) for metric in people[0]["manual"]},
        "assistance": _assistance(records),
        "per_session": people,
    }
