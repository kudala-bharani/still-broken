"""Check the local reviewer pilot or aggregate completed browser sessions."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable
import json
from pathlib import Path
from statistics import mean, median
from uuid import UUID

from stillbroken import runner, service
from stillbroken.json_input import read_object
from stillbroken.planner import planner_info

from .evaluate import fingerprint

CASES = Path(__file__).with_suffix(".json")
FROZEN = "e6549a90f113ff1b9aff7351a81a151e96e5e327f343e49eb41e6b435f7804af"
ARMS = ("manual", "assisted")
SCHEDULES = ("A", "B", "C", "D")
ORDER = tuple(f"p{i:02}" for i in range(1, 9))


def _schedule(letter: str) -> list[tuple[str, str]]:
    # Reverse report order independently of which condition starts each schedule.
    order = ORDER if letter in "AB" else ORDER[::-1]
    a, b = ARMS if letter in "AC" else ARMS[::-1]
    return list(zip(order, (a, b, b, a, b, a, a, b), strict=True))


DESIGN = {letter: _schedule(letter) for letter in SCHEDULES}
PROBES = {probe["id"]: probe for probe in runner.catalog()}
STUDY_ID = "pilot-v1-" + fingerprint([FROZEN, DESIGN, PROBES, planner_info()["local"]])[:16]


def _cases() -> dict:
    source = read_object(CASES.read_text(encoding="utf-8"))
    if fingerprint(source) != FROZEN or service.DEFAULT_MODE != "local":
        raise ValueError("The frozen pilot cases or default planner changed.")
    return {case["id"]: case for case in source["cases"]}


def packet(schedule: str) -> dict:
    """Send the browser only the prompts and their assigned conditions."""
    if schedule not in SCHEDULES:
        raise ValueError("Choose schedule A, B, C or D.")
    cases = _cases()
    tasks = [{"id": key, "body": cases[key]["body"], "arm": arm} for key, arm in DESIGN[schedule]]
    return {"schema": 1, "study_id": STUDY_ID, "schedule": schedule, "tasks": tasks}


def check() -> dict:
    """Verify assignment and replay the frozen, fully specified checks without using a planner."""
    cases = _cases()
    if tuple(cases) != ORDER or len({c["body"] for c in cases.values()}) != len(ORDER):
        raise ValueError("Expected eight distinct reports.")
    expected = Counter(verified=1, clarify=1, unsupported=1, other=1)
    for assignment in DESIGN.values():
        if sorted(key for key, _ in assignment) != list(ORDER):
            raise ValueError("Each reviewer must see every report once.")
        for condition in ARMS:
            actions = Counter(cases[key]["action"] for key, arm in assignment if arm == condition)
            actions["other"] = actions.pop("limited", 0) + actions.pop("reproduced", 0)
            if actions != expected:
                raise ValueError("Unbalanced decisions within a schedule.")
    for key in ORDER:
        positions = {(i // 4, arm) for s in DESIGN.values() for i, (k, arm) in enumerate(s) if k == key}
        if positions != {(half, arm) for half in (0, 1) for arm in ARMS}:
            raise ValueError("Unbalanced report assignment.")

    supported = rows = 0
    for key, case in cases.items():
        probe = case["choice"]
        if probe in ("clarify", "unsupported"):
            if case["action"] != probe or case["candidate"] is not None:
                raise ValueError(f"Invalid abstention for {key}.")
            continue
        if (
            runner.validate_params(probe, case["params"]) != case["params"]
            or PROBES[probe]["releases"] != case["versions"]
        ):
            raise ValueError(f"Check inputs or default release set changed for {key}.")
        result = service.investigate(
            {
                "probe_id": probe,
                "params": case["params"],
                "reported": case["reported"],
                "target_python": case["target_python"],
            }
        )
        matrix, decision = result["matrix"], result["decision"]
        releases = matrix["releases"]
        if (
            matrix["probe_id"] != probe
            or matrix["params"] != case["params"]
            or [r["version"] for r in releases] != case["versions"]
            or any(r["error"] or r["status"] == "error" for r in releases)
            or any(row["status"] == "error" for row in decision["versions"])
            or decision["reported"] != case["reported"]
            or decision["target_python"] != case["target_python"]
            or decision["code"] != case["action"]
            or decision["candidate"] != case["candidate"]
        ):
            raise ValueError(f"Reference replay failed for {key}. Check the wheels, inputs and decision.")
        supported += 1
        rows += len(releases)
    return {
        "study_id": STUDY_ID,
        "reports": len(cases),
        "schedules": len(DESIGN),
        "reference_plans": supported,
        "release_rows": rows,
    }


_SESSION = {"schema", "study_id", "schedule", "session_id", "answers"}
_ANSWER = {"id", "arm", "choice", "action", "candidate", "elapsed_ms", "hidden_ms", "runs"}
_ACTIONS = ("verified", "reproduced", "partial", "inconclusive", "limited", "not_reproduced")


def _validate(session: dict) -> str:
    """Reject malformed or incomplete records before computing any totals."""
    if (
        not isinstance(session, dict)
        or session.keys() != _SESSION
        or type(session["schema"]) is not int
        or session["schema"] != 1
        or session["study_id"] != STUDY_ID
        or session["schedule"] not in SCHEDULES
    ):
        raise ValueError("Expected a session from this pilot and schedule.")
    sid = session["session_id"]
    try:
        uid = UUID(sid) if isinstance(sid, str) and len(sid) == 36 else None
    except ValueError:
        uid = None
    if uid is None or uid.version != 4 or str(uid) != sid.lower():
        raise ValueError("Expected a random UUID4 session ID.")
    answers = session["answers"]
    if not isinstance(answers, list) or len(answers) != len(ORDER):
        raise ValueError("Include all eight answers, including explicit skips.")
    for row, (key, arm) in zip(answers, DESIGN[session["schedule"]], strict=True):
        if not isinstance(row, dict) or row.keys() != _ANSWER or row["id"] != key or row["arm"] != arm:
            raise ValueError(f"Unexpected fields, order or condition at {key}.")
        if (
            any(
                type(row[k]) is not int or not 0 <= row[k] < 2**53
                for k in ("elapsed_ms", "hidden_ms", "runs")
            )
            or not row["elapsed_ms"]
            or row["hidden_ms"] > row["elapsed_ms"]
        ):
            raise ValueError(f"Invalid timing or run count at {key}.")
        choice, action, version = row["choice"], row["action"], row["candidate"]
        if choice in ("clarify", "unsupported", "skip"):
            valid = action == choice and version is None
        elif isinstance(choice, str) and choice in PROBES and row["runs"] > 0:
            versions = PROBES[choice]["releases"]
            version_ok = version in versions if action == "verified" else version is None
            valid = action in _ACTIONS and version_ok
        else:
            valid = False
        if not valid:
            raise ValueError(f"Invalid route, run count, action or candidate at {key}.")
    return str(uid)


def _score(answers: list, cases: dict, arm: str) -> tuple[Counter, float | None]:
    counts = Counter(
        trials=0, route_correct=0, exact_correct=0, ineligible=0, overconfident_upgrades=0, skips=0, runs=0
    )
    times = []
    for row in answers:
        if row["arm"] != arm:
            continue
        expected = cases[row["id"]]
        counts["trials"] += 1
        counts["skips"] += row["choice"] == "skip"
        counts["runs"] += row["runs"]
        if expected["candidate"] is None:
            counts["ineligible"] += 1
            counts["overconfident_upgrades"] += row["action"] == "verified"
        counts["route_correct"] += row["choice"] == expected["choice"]
        if all(row[k] == expected[k] for k in ("choice", "action", "candidate")):
            counts["exact_correct"] += 1
            times.append(row["elapsed_ms"] - row["hidden_ms"])
    return counts, median(times) if times else None


def aggregate(sessions: Iterable[dict]) -> dict:
    """Use one complete session per reviewer. Return only group-level statistics."""
    cases = _cases()
    seen = set()
    schedules = dict.fromkeys(SCHEDULES, 0)
    arms = {arm: Counter() for arm in ARMS}
    denominators = {
        "route_correct": "trials",
        "exact_correct": "trials",
        "overconfident_upgrades": "ineligible",
    }
    differences = {metric: [] for metric in denominators}
    times = []
    for i, session in enumerate(sessions, 1):
        try:
            sid = _validate(session)
            if sid in seen:
                raise ValueError("Duplicate session ID.")
        except ValueError as exc:
            raise ValueError(f"Session {i}. {exc}") from exc
        seen.add(sid)
        schedules[session["schedule"]] += 1
        manual, tm = _score(session["answers"], cases, "manual")
        assisted, ta = _score(session["answers"], cases, "assisted")
        arms["manual"].update(manual)
        arms["assisted"].update(assisted)
        for metric, base in denominators.items():
            differences[metric].append(assisted[metric] / assisted[base] - manual[metric] / manual[base])
        if tm is not None and ta is not None:
            times.append((tm, ta))
    if not seen:
        raise ValueError("Supply at least one complete session.")
    balanced = len(set(schedules.values())) == 1
    return {
        "schema": 1,
        "study_id": STUDY_ID,
        "sessions": len(seen),
        "schedules": schedules,
        "balanced": balanced,
        "warnings": [] if balanced else ["Unequal schedules. Report mix and order may bias comparisons."],
        "arms": arms,
        "paired_assisted_minus_manual_pp": {
            metric: round(100 * mean(values), 2) for metric, values in differences.items()
        },
        "correct_active_ms": {
            "paired_sessions": len(times),
            "excluded_sessions": len(seen) - len(times),
            "manual_median": median(m for m, _ in times) if times else None,
            "assisted_median": median(a for _, a in times) if times else None,
            "median_paired_difference": median(a - m for m, a in times) if times else None,
        },
    }


def _read_session(path: Path, index: int) -> dict:
    try:
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError
        return read_object(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"Session {index} must be a readable UTF-8 JSON object up to 64 KiB.") from exc


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify schedules and replay references only.")
    parser.add_argument("sessions", nargs="*", type=Path, metavar="FILE.json")
    args = parser.parse_args(argv)
    if args.check == bool(args.sessions):
        parser.error("Choose --check or provide one or more downloaded sessions.")
    try:
        if args.check:
            result = check()
            print(
                f"Checked {result['study_id']} with {result['reports']} reports, "
                f"{result['schedules']} schedules, {result['reference_plans']} reference plans "
                f"and {result['release_rows']} release rows. No human sessions were scored."
            )
        else:
            result = aggregate(_read_session(p, i) for i, p in enumerate(args.sessions, 1))
            print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
