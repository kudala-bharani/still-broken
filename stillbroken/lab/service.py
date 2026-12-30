"""Desk-side review of report examples. No model calls, installs or upgrade actions."""

from __future__ import annotations

import re

from ..intake import REPOSITORIES, report_text
from .attribution import reported
from .pins import release_info
from .contract import ADAPTERS, digest, encode, exact_inputs, validate
from .guidance import guidance
from .engine import inspect_receipt, replay, run

_SIGNALS = {
    "python-dateutil": r"\b(?:python[-_ ]?)?dateutil\b",
    "click": r"\b(?:click|clirunner)\b",
    "jsonpath-ng": r"\bjsonpath(?:[-_ ]?ng)?\b",
    "pydash": r"\bpydash\b",
    "markdown": r"\bpython[-_ ]markdown\b|\b(?:import|from) markdown\b|\bmarkdown\.(?:markdown|Markdown)\(",
}
_SENSITIVE = re.compile(
    r"\b(?:CVE-\d+|GHSA-|vulnerabilit(?:y|ies)|exploit|arbitrary code|code injection|"
    r"denial of service|security advisory|RCE|ReDoS|privilege escalation|remote code execution|"
    r"prototype pollution)\b|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?:github_pat_|gh[pousr]_|sk-)[a-zA-Z_0-9-]{20,}|"
    r"\b(?:password|token|secret|api[_-]?key|authorization)['\"]?[ \t]*[:=][ \t]*['\"]?(?:bearer\s+)?[^\s'\"]{8,}|"
    r"--(?:password|token|secret|api[_-]?key)\s+['\"]?[A-Za-z0-9+/._-]{8,}|\bBearer\s+[A-Za-z0-9+/._-]{12,}",
    re.I,
)


def _package(data, text):
    report = data["report"]
    package = data.get("package") if data.get("package") is not None else report.get("package")
    if package is not None:
        if type(package) is not str or package not in ADAPTERS:
            raise ValueError("Choose one of the local packages.")
        return package
    repository = report.get("repository")
    if type(repository) is str and repository.lower() == "dateutil/dateutil":
        return "python-dateutil"
    if type(repository) is str and repository.lower() == "python-markdown/markdown":
        return "markdown"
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
        result["expected"] = {**expected, "literal_json": encode(expected["value"]).decode("utf-8")}
    return {**result, "id": digest([text, package, result]), "exact_inputs": exact_inputs(spec)}


def plan(data: dict) -> dict:
    report = data.get("report")
    report_text(report)
    # A linked report can describe a different machine, operation or version.
    text = report_text({**report, "linked": []})
    package = _package(data, text)
    response = {"package": package, "hint": "", "candidates": [], "reported": None, "releases": []}
    if _SENSITIVE.search(text):
        return {
            **response,
            "hint": "This report may include sensitive material. Use an unrelated, sanitized example.",
            "withheld": True,
        }
    if not package:
        return {**response, **guidance(package, text)}
    response["reported"] = reported(text, package)
    response["releases"] = release_info(package, include_archive=True)
    for proposal in ADAPTERS[package].infer(text)[:4]:
        try:
            response["candidates"].append(_candidate(package, text, proposal))
        except (ValueError, TypeError, RecursionError, OverflowError):
            continue
    if not response["candidates"]:
        response.update(guidance(package, text))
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
        "exact_inputs": exact_inputs(receipt["spec"]),
    }


def verify(data: dict) -> dict:
    if data.get("confirmed") is not True:
        raise ValueError("Review the saved inputs before replaying.")
    return replay(data.get("receipt"))
