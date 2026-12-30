"""Optional, advisory scope check using Apple's on-device system model."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from functools import lru_cache

from .runner import catalog, preview_checks, validate_params

BINARY = Path(__file__).resolve().parents[1] / ".work" / "native" / "reviewer"


class ReviewUnavailable(Exception):
    pass


def _invoke(*args: str, payload: dict | None = None) -> dict:
    if sys.platform != "darwin" or not BINARY.is_file():
        raise ReviewUnavailable("Optional Mac reviewer is not installed.")
    try:
        result = subprocess.run(
            [str(BINARY), *args],
            input=json.dumps(payload, ensure_ascii=False) if payload else "",
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=50 if payload else 6,
            env={k: os.environ[k] for k in ("HOME", "USER", "TMPDIR", "LANG") if k in os.environ},
        )
        item = json.loads(result.stdout)
        if not isinstance(item, dict) or item.get("error"):
            raise ValueError("Invalid response.")
        return item
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise ReviewUnavailable(
            "On-device review is unavailable. You can still review the plan manually."
        ) from exc


@lru_cache(maxsize=1)
def available() -> bool:
    try:
        return _invoke("--status").get("available") is True
    except ReviewUnavailable:
        return False


def _passages(text: str) -> list[str]:
    parts = [
        ln[i : i + 210]
        for line in text.splitlines()
        if (ln := line.strip())
        for i in range(0, len(ln), 210)
    ]
    if not parts or len(text) > 3500:
        raise ValueError("For the Apple model, use at most 3,500 characters.")
    if len(parts) > 18:
        # Preserve contiguous, verifiable citations even for heavily line-broken logs.
        # 18 × 210 leaves room to prefer a word boundary without dropping text.
        parts = []
        while text:
            limit = min(210, len(text))
            if len(text) > limit:
                limit = max(text.rfind(" ", 195, 210), text.rfind("\n", 195, 210), 0) or 210
            parts.append(text[:limit].strip())
            text = text[limit:].lstrip()
    return parts


def device_plan(text: str, probes: list[dict], *, package: str | None = None) -> dict:
    from .planner import plan_from_choice

    start = time.monotonic()
    passages = [ln for ln in _passages(text) if len(ln) >= 3]
    if not passages:
        raise ValueError("Include a description of the problem.")
    options = {p["id"]: p for p in probes if not package or p["package"] == package}
    if not options:
        raise ValueError("Unsupported package.")
    data = _invoke(
        payload={
            "passages": passages,
            "choices": list(options),
            "plan": "\n".join(
                f"{key} — {p['package']}, {p['label']}. {p['description']}" for key, p in options.items()
            ),
        }
    )
    choice, ref = data.get("choice"), data.get("source")
    if (
        not isinstance(choice, str)
        or choice not in (*options, "clarify", "unsupported")
        or not isinstance(ref, str)
        or not re.fullmatch(r"L[1-9][0-9]?", ref)
        or int(ref[1:]) > len(passages)
    ):
        raise ReviewUnavailable("No valid model response. Try the offline classifier.")
    ready = choice in options
    result = plan_from_choice(
        text,
        probes,
        package=package,
        probe_id=choice if ready else None,
        decision="ready" if ready else choice,
        evidence=passages[int(ref[1:]) - 1] if ready else None,
        engine="Apple Foundation Models",
        model="SystemLanguageModel",
        mode="device",
    )
    result["duration_ms"] = round((time.monotonic() - start) * 1000)
    return result


def compare_choice(choice: dict, probe_id: str, params: dict) -> dict:
    """Compare independently selected operations using their actual identities.

    Language models are unreliable judges of a list's completeness. The model
    never sees the selected plan. It identifies a test family from the source.
    We compare the implications of that choice using the same trusted recipes.
    """
    params = validate_params(probe_id, params)
    proposals = {p["id"]: p for p in catalog()}
    alternate = choice.get("probe_id")
    evidence = choice.get("evidence") or []
    question = ""
    missing: list[str] = []
    if choice["status"] != "ready" or alternate not in proposals:
        verdict = "unclear"
        summary = "The second planner could not identify a supported test from this report."
        question = choice.get("question") or "Can the reporter supply the exact input and expected output?"
    elif alternate != probe_id:
        verdict = "gap"
        summary = f"The second planner selected a different test: {proposals[alternate]['label']}."
        question = "Which operation reproduces the report?"
    else:
        expected = preview_checks(alternate, choice["params"])
        actual = preview_checks(probe_id, params)
        active = {c["id"] for c in actual}
        missing = [c["label"] for c in expected if c["kind"] == "symptom" and c["id"] not in active]
        changed = [k for k, v in params.items() if v != choice["params"].get(k)]
        if missing or changed:
            verdict = "gap"
            summary = (
                "Checks missing from this selection: " + ", ".join(missing) + "."
                if missing
                else "The proposed inputs differ for " + ", ".join(changed) + "."
            )
            question = "Is the narrower or altered check intentional?"
        else:
            verdict = "covered"
            summary = "Both planners selected the same test. The extracted inputs match this plan."
    return {
        "verdict": verdict,
        "engine": choice["engine"],
        "probe_id": alternate,
        "excerpt": evidence[0] if evidence else "",
        "summary": summary,
        "question": question,
        "duration_ms": choice["duration_ms"],
        "missing": missing,
    }


def scope_review(text: str, probe_id: str, params: dict, package: str | None, primary: str) -> dict:
    from .planner import plan

    validate_params(probe_id, params)
    if primary == "device" or primary == "llm" or primary == "rules":
        choice = plan(text, catalog(), package=package, mode="local")
    elif available():
        choice = device_plan(text, catalog(), package=package)
    else:
        choice = plan(text, catalog(), package=package, mode="rules")
    return compare_choice(choice, probe_id, params)
