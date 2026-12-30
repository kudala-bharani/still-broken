"""Desk-side review of report examples. No model calls, installs or upgrade actions."""

from __future__ import annotations

import re

from ..intake import REPOSITORIES, report_text
from ..releases import attribute
from .pins import release_info
from .contract import ADAPTERS, digest, encode, validate
from .engine import inspect_receipt, replay, run

_SIGNALS = {
    "click": r"\b(?:click|clirunner)\b",
    "jsonpath-ng": r"\bjsonpath(?:[-_ ]?ng)?\b",
    "pydash": r"\bpydash\b",
}
_SENSITIVE = re.compile(
    r"\b(?:CVE-\d+|GHSA-|vulnerabilit(?:y|ies)|exploit|arbitrary code|code injection|"
    r"denial of service|security advisory|RCE|ReDoS|privilege escalation|remote code execution|"
    r"prototype pollution)\b|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?:github_pat_|gh[pousr]_|sk-)[a-zA-Z_0-9-]{20,}|"
    r"\b(?:password|token|secret|api_key|authorization)[ \t]*[:=][ \t]*[^\s]{8,}",
    re.I,
)
_HINTS = {
    "click": "Include a small command with literal options and the exact argv, or a direct Click conversion. Omit custom callbacks and file operations.",
    "jsonpath-ng": "Include the parser import, the exact path and a small inline document. For a syntax error, include the failing parse call and exception.",
    "pydash": "Include a direct pydash call with literal arguments. An assert comparing the result with a literal can also supply the expected value.",
}


def _package(data, text):
    report = data["report"]
    package = data.get("package") if data.get("package") is not None else report.get("package")
    if package is not None:
        if type(package) is not str or package not in ADAPTERS:
            raise ValueError("Choose one of the three local packages.")
        return package
    repository = report.get("repository")
    if type(repository) is str and repository.lower() in REPOSITORIES:
        return REPOSITORIES[repository.lower()]
    names = [name for name, pattern in _SIGNALS.items() if re.search(pattern, text, re.I)]
    if len(names) > 1:
        # The word "click" is common in downstream setup instructions.
        if "click" in names and not re.search(
            r"(?:\bclick\.|\b(?:from|import) click\b|\bCliRunner\b)", text
        ):
            names.remove("click")
    return names[0] if len(names) == 1 else None


def _candidate(package, text, candidate):
    spec, evidence = candidate["spec"], candidate["evidence"]
    validate(package, spec)
    if (
        type(evidence) is not list
        or not evidence
        or any(type(e) is not str or not e.strip() or e not in text for e in evidence)
        or sum(map(len, evidence)) > 1536
    ):
        raise ValueError("Missing exact example evidence.")
    result = {k: candidate[k] for k in ("evidence", "summary", "limit", "spec")}
    expected = candidate.get("expected")
    if expected and expected.get("evidence") and expected["evidence"] in text:
        result["expected"] = expected
    return {**result, "id": digest([text, package, result])}


def plan(data: dict) -> dict:
    report = data.get("report")
    report_text(report)
    # A linked report can describe a different machine, operation or version.
    text = report_text({**report, "linked": []})
    package = _package(data, text)
    hint = _HINTS.get(package, "Choose a package or include its name and the smallest failing call.")
    response = {"package": package, "hint": hint, "candidates": [], "reported": None, "releases": []}
    if _SENSITIVE.search(text):
        return {
            **response,
            "hint": "This report may include sensitive material. Use an unrelated, sanitized example.",
            "withheld": True,
        }
    if not package:
        return response
    attribution = attribute(text, package, None)
    response["reported"] = {"status": attribution.status, "version": attribution.version}
    response["releases"] = release_info(package)
    for proposal in ADAPTERS[package].infer(text)[:4]:
        try:
            response["candidates"].append(_candidate(package, text, proposal))
        except (ValueError, TypeError, RecursionError, OverflowError):
            continue
    return response


def investigate(data: dict) -> dict:
    if data.keys() - {"package", "report", "id", "confirmed", "versions"}:
        raise ValueError("Choose a proposal and local versions only.")
    if data.get("confirmed") is not True:
        raise ValueError("Review the inputs and confirm this example first.")
    draft = plan(data)
    selected = next((item for item in draft["candidates"] if item["id"] == data.get("id")), None)
    if not selected:
        raise ValueError("The report or example changed. Review the current inputs first.")
    outcome = run(draft["package"], selected["spec"], data.get("versions"))
    if "expected" in selected:
        # Compare typed JSON including number types and container order. No
        # interpreter truthiness, Python coercion, or inference of a fix.
        target = encode({"value": selected["expected"]["value"]})
        outcome["matching"] = [r["version"] for r in outcome["releases"] if encode(r["result"]) == target]
    return outcome


def preview_receipt(data: dict) -> dict:
    receipt = inspect_receipt(data.get("receipt"))
    return {
        **{key: receipt[key] for key in ("package", "spec", "python", "digest")},
        "versions": [row["version"] for row in receipt["releases"]],
    }


def verify(data: dict) -> dict:
    if data.get("confirmed") is not True:
        raise ValueError("Review the saved inputs before replaying.")
    return replay(data.get("receipt"))
