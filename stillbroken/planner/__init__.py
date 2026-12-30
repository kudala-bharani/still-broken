"""Turn untrusted issue descriptions into reviewable, allowlisted test plans.

All entry points are side-effect free except opt-in mode="llm". No test, user
code, URL, or provider instruction is executed by this package.
"""
from __future__ import annotations

import math
import re
import time

from . import _policy, _provider
from ._examples import ABSTENTIONS, EXAMPLES, MISSING
from ._extract import NeedsDetail, OutOfScope, extract
from ._focus import focus
from ._ranker import MODEL_VERSION, model as local_model
from ._versions import PACKAGES, package_name, version_from_text

__all__ = ["plan", "plan_from_choice", "planner_info"]
MAX_CHARS = 32_000


def _strength(score: float) -> float:
    """Bound a raw similarity for presentation, without implying calibration."""
    return round(1 - math.exp(-1.8 * score), 3)


def planner_info() -> dict:
    provider = _provider.configuration()
    return {
        "default": "local",
        "modes": [
            {"id": "local", "label": "Local model", "available": True, "remote": False,
             "engine": "Local classifier",
             "description": "Ranks checks on this device using a trained text classifier."},
            {"id": "rules", "label": "Keyword baseline", "available": True, "remote": False,
             "engine": "Keyword rules",
             "description": "Matches explicit API names and keywords without a model."},
            {"id": "llm", "label": "Configured model", "available": bool(provider),
             "remote": bool(provider and provider.remote), "engine": "Chat completions",
             "description": "Sends the issue to a configured endpoint for structured routing."},
        ],
        "local": {"examples": sum(map(len, EXAMPLES.values())),
                  "classes": len(EXAMPLES) - len(ABSTENTIONS), "version": MODEL_VERSION}
    }


def plan(text: str, catalog: list[dict], *, mode: str = "local",
         package: str | None = None) -> dict:
    """Plan a check. Only an explicit mode='llm' can contact a model endpoint."""
    available = {row["id"]: row["engine"] for row in planner_info()["modes"]}
    if mode not in available:
        raise ValueError("Unknown planner mode.")
    provider = _provider.configuration() if mode == "llm" else None
    name = provider.model if provider else {"local": MODEL_VERSION, "rules": "rules-1"}.get(mode, "")
    return _plan(text, catalog, package, mode, available[mode], name)


def plan_from_choice(text: str, catalog: list[dict], *, probe_id: str | None,
                     evidence: str | None, decision: str, package: str | None = None,
                     engine: str = "On-device model", model: str = "system",
                     mode: str = "device") -> dict:
    """Check a separate model's proposal with the same validation and extraction.

    A ready decision requires an exact quote and a probe in the filtered catalog.
    This path never calls the HTTP provider, even if supplied a custom mode label.
    """
    return _plan(text, catalog, package, mode, engine, model, (decision, probe_id, evidence))


def _plan(text: str, catalog: list[dict], package: str | None, mode: str, engine: str,
          model: str, supplied: tuple | None = None) -> dict:
    started = time.perf_counter()
    hint = package_name(package)
    probes = {p["id"]: p for p in catalog if not hint or hint == p["package"]}
    result = {
        "probe_id": None, "package": hint, "params": {}, "reported_version": None,
        "reported_version_source": None, "evidence": [], "question": None,
        "confidence": 0.0, "alternatives": [], "signals": [], "defaults_used": [],
        "parameter_sources": {}, "engine": engine, "mode": mode, "model": model,
        "usage": {"input_tokens": None, "output_tokens": None},
    }

    def finish(status: str, reason: str, question=None, error=None) -> dict:
        result.update(status=status, explanation=reason, question=question,
                      duration_ms=round((time.perf_counter() - started) * 1000))
        if error:
            result["error_code"] = error
        return result

    def invalid() -> dict:
        return finish("clarify", "The model did not return a valid, grounded choice.",
                      "Can you verify the declaration or use the local model?", "provider_invalid")

    def unknown(*, vague=False) -> dict:
        if not _policy.requires_more(report.active, vague=vague):
            return finish("unsupported", "The report does not match a supported check.")
        return finish("clarify", "The report does not identify a single supported behavior.",
                      "Which API call or option failed, and what did you expect instead?")

    def add_evidence(excerpt: str | None) -> None:
        if excerpt and excerpt in text and excerpt not in result["evidence"]:
            result["evidence"].append(excerpt)

    if not isinstance(text, str) or not text.strip():
        return finish("clarify", "No report was provided.", "What behavior should be checked?")
    if len(text) > MAX_CHARS:
        return finish("clarify", "The report is too long to review in one pass.",
                      f"Can you reduce the report to {MAX_CHARS:,} characters or less?")
    if not probes:
        return finish("unsupported", "There are no supported checks for this package.")
    if _policy.injection(text):
        return finish("clarify", "The report contains directions to the model.",
                      "Can you provide only the symptoms and a minimal example?")
    report = focus(text)
    if _policy.unrelated(report.active):
        return finish("unsupported", "The report describes a different library or operation.")
    if report.swapped_roles():
        return finish("unsupported", "The reported failure is a comparison case in this probe.")

    inferred = [p for p, pattern in PACKAGES.items() if re.search(pattern, text, re.I)]
    if not hint and len(inferred) == 1:
        hint = inferred[0]
        result["package"] = hint
        probes = {key: p for key, p in probes.items() if p["package"] == hint}
        if not probes:
            return finish("unsupported", "There are no available checks for this package.")

    def version(pkg: str | None) -> None:
        releases = {v for p in probes.values() if pkg == p["package"] for v in p["releases"]}
        v, excerpt = version_from_text(text, pkg, releases)
        result.update(reported_version=v, reported_version_source=excerpt)

    if hint:
        version(hint)

    def alternatives(rows: list[tuple[str, float]]) -> None:
        result["alternatives"] = [
            {"probe_id": key, "label": probes[key]["label"], "confidence": round(score, 3)}
            for key, score in rows[:3]
        ]

    if supplied is not None or mode == "llm":
        if supplied is None:
            try:
                probe, quote = _provider.choose(text, list(probes.values()), result["usage"])
            except _provider.ProviderError as exc:
                return finish("clarify", str(exc), "Can you retry or use the local model?", exc.code)
            decision = probe if probe in {"clarify", "unsupported"} else "ready"
        else:
            decision, probe, quote = supplied
        if decision not in ("ready", "clarify", "unsupported"):
            return invalid()
        if quote or decision == "ready":
            if not isinstance(quote, str):
                return invalid()
            try:
                add_evidence(_provider.validate_quote(text, quote.strip()))
            except ValueError:
                return invalid()
        if decision == "clarify":
            return finish("clarify", "The model needs more information.",
                          "Which API call or option fails, and what should happen?")
        if decision == "unsupported":
            return finish("unsupported", "The model found no matching check.")
        if not isinstance(probe, str) or probe not in probes:
            return invalid()
        # Do not trust a self-reported probability. Report local agreement separately.
        fit = next((m for m in local_model().rank(report.active) if m.probe_id == probe), None)
        result["confidence"] = _strength(fit.score) if fit else 0.0
        result["signals"] = [{"name": "Choice", "value": "Grounded in report"},
                             {"name": "Local match", "value": f'{result["confidence"]:.2f}'}]
    elif mode == "rules":
        hits = _policy.rules(report.active, set(probes))
        if len(hits) > 1:
            alternatives([(key, 1.0) for key, _ in hits])
            return finish("clarify", "Multiple API signatures matched.",
                          "Which behavior would you like to check first?")
        if not hits:
            return unknown()
        probe, excerpt = hits[0]
        add_evidence(report.quote(excerpt, text))
        result["confidence"] = 1.0
        result["signals"] = [{"name": "Rule", "value": "Explicit signature"}]
    else:
        ranked = local_model().rank(report.active)
        viable = [m for m in ranked if m.probe_id in probes]
        if not viable:
            return unknown()
        first = viable[0]
        probe = first.probe_id
        result["confidence"] = _strength(first.score)
        result["signals"] = [
            {"name": "Classifier", "value": f"{first.classifier:.2f}"},
            {"name": "Nearest example", "value": f"{first.nearest:.2f} cosine"},
        ]
        alternatives([(m.probe_id, _strength(m.score)) for m in viable[1:] if m.score >= .20])
        if ranked[0].probe_id in ABSTENTIONS:
            return unknown(vague=ranked[0].probe_id == MISSING)
        if ranked[0].probe_id != probe and ranked[0].score >= .4:
            return finish("unsupported", "The reported behavior belongs to another package or check.")
        if first.score < .28:
            return unknown()
        add_evidence(first.excerpt)
        if (len(viable) > 1 and viable[1].score >= .28
                and (first.score - viable[1].score < .10 or viable[1].score >= .48)):
            rival = viable[1]
            concern = _policy.concern(rival.probe_id, report.active)
            # An explicit second API can be a separate issue even when its
            # reproduction would need more detail. Ask which one to check.
            if (not concern or (concern[0] == "clarify" and rival.score >= .48
                                and _policy.rules(report.active, {rival.probe_id}))):
                alternatives([(m.probe_id, _strength(m.score)) for m in viable if m.score >= .28])
                return finish("clarify", "The report could describe two different checks.",
                              "Which of the suggested behaviors should be tested first?")

    if report.controls:
        result["signals"].append({"name": "Working comparisons", "value": str(len(report.controls))})
    problem = _policy.concern(probe, report.active)
    if problem:
        status, detail = problem
        if status == "unsupported" or _policy.out_of_scope(report.active):
            return finish("unsupported", detail if status == "unsupported" else
                          "The report does not match a supported check.")
        return finish("clarify", "A key condition is missing from the report.", detail)
    try:
        fields = extract(probe, report.active)
    except NeedsDetail as exc:
        return finish("clarify", "The check needs a concrete input.", str(exc))
    except OutOfScope as exc:
        return finish("unsupported", str(exc))
    fields.sources = {k: report.quote(v, text) for k, v in fields.sources.items()}
    chosen = probes[probe]
    if hint != chosen["package"]:
        version(chosen["package"])
    result.update(probe_id=probe, package=chosen["package"], params=fields.values,
                  defaults_used=[k for k in fields.values if k not in fields.sources],
                  parameter_sources=fields.sources)
    for quote in fields.sources.values():
        if len(result["evidence"]) >= 3:
            break
        if not any(quote in line for line in result["evidence"]):
            add_evidence(quote)
    explanation = chosen["description"]
    if fields.note:
        explanation += " " + fields.note
    return finish("ready", explanation)
