"""Claim check. Require that the proposed test measures the reported property."""

from __future__ import annotations

import re
import time

from ..guard import _LINK, _Conflict, _facts, _version, assess_plan
from ..planner import MAX_CHARS, _strength
from ..planner._extract import NeedsDetail, OutOfScope, extract
from ..planner._focus import focus
from ..planner._policy import concern, injection, unrelated
from ..planner._ranker import model
from ..planner._versions import version_from_text
from ..runner import validate_params
from ._contracts import CONTRACTS, subject, uncertainty
from ._contrast import compare
from ._inputs import _COUNT, complete, quantity
from ._intent import relevant, require_observable

MODEL_VERSION = "claim-1"


def _recover(probe: str, text: str) -> tuple[dict, dict] | None:
    """Retry only a single explicit API with corroborating behavior and concrete inputs."""
    # These positive conditions are narrower than an API mention. A recovery
    # must still clear the normal concern, conflict and measurement checks.
    requirements = {
        "click-parameter-source": r"\bconvert(?:er|ing|s)?\b|conversion",
        "click-float-clamp": r"\bclamp\s*=\s*True|clamp(?:ed|ing)\b",
        "click-typed-flag": r"\b(?:True|False|off|disabled)\b",
        "click-optional-value": r"\b(?:bare|alone|by itself|requires? an argument|without (?:a )?value)\b",
        "click-exit-stderr": r"\b(?:miss\w*|vanish\w*|empty|absent|nothing|blank|drop\w*|disappear\w*|lost|loses)\b",
        "jsonpath-nonmapping": r"\.update\(\s*[\['\x22]|\.filter\([^\n]{1,90},\s*[\['\x22]",
        "jsonpath-negative-index": r"\.find\(|\b(?:array|list|indexerror)\b",
        "jsonpath-full-path": r"\b(?:hash\w*|unhashable|dict(?:ionary)?|keys?)\b|\.full_path\s*:",
        "pydash-sample-size": r"\blen\(|\b(?:count|sample_size|length|samples)\b",
        "pydash-range-index": r"\brange\(",
    }
    if concern(probe, text) or not re.search(requirements[probe], text, re.I):
        return None
    # Keep full stops out of literal option values at a sentence boundary.
    if probe == "click-optional-value":
        text = re.sub(r"(?<=\d)\.(?=\s|$)", "\n", text)
    try:
        f = extract(probe, text)
        params, sources = f.values, f.sources
    except NeedsDetail:
        if probe != "pydash-sample-size":
            raise
        # Prose such as "sent 4 as n" is unambiguous without a call.
        params, sources = validate_params(probe, {}), {}
        if m := re.search(_COUNT + r"\s+(?:as|for) (?:the )?(?:n|count)\b", text, re.I):
            params["count"], sources["count"] = quantity(m[1]), m[0]
    for key, (value, quote) in _facts(probe, text, params).items():
        if (
            key == "inputs"
            and params[key] == "both"
            and re.search(r"\b(?:also|too|both)\b", text, re.I)
            and re.search(r"\b(?:on|with) (?:a |the )?string\b", text, re.I)
        ):
            continue
        params[key], sources[key] = value, quote
    return params, sources


def _applicable(probe: str, t: str) -> None:
    """Check measurement assumptions not represented by the input schema."""
    if probe == "click-optional-value" and not re.search(
        r"\bflag[ _]value\b|optional (?:string|integer|value|argument)",
        t,
        re.I,
    ):
        raise NeedsDetail("A bare option alone does not establish an optional flag value.")
    if probe == "click-typed-flag":
        outside = re.sub(r"\boption\s*\([^)]{1,620}\)", "", t, flags=re.I)
        if re.search(r"is_flag\s*=\s*True", t, re.I) and not re.search(
            r"suppl\w+|pass\w*|--[\w-]+|invok\w*|enabl\w*|giving|present|turn on|always false",
            outside,
            re.I,
        ):
            raise NeedsDetail("The failing invocation is missing.")
    if probe == "click-float-clamp" and not re.search(
        r"clamp\s*=\s*True|clamp(?:s|ed|ing)?\b(?!\s*=)|clip(?:s|ped|ping)\b",
        t,
        re.I,
    ):
        raise NeedsDetail("The report does not state whether clamping is enabled.")
    if probe == "jsonpath-full-path" and not re.search(r"\[\s*\*\s*\]|wildcard", t, re.I):
        raise NeedsDetail("The report does not identify a path from an array wildcard.")
    if probe == "jsonpath-nonmapping":
        if re.search(r"\bpredicate\b", t, re.I) and not re.search(
            r"always (?:true|matches)|returns? True|lambda\s+\w+\s*:\s*True",
            t,
            re.I,
        ):
            raise OutOfScope("This filter always matches. It cannot decide a custom predicate.")
        if re.search(r"\b(?:list|array)\b.{0,20}\b(?:of|containing)\s+(?:strings?|text)", t, re.I):
            if not re.search(r"\.update\(\s*\[|\.filter\([^\n)]{1,80},\s*\[", t, re.I):
                raise NeedsDetail("Is the field applied to the array itself or to its individual members?")


def _snippet(match: re.Match) -> str:
    return match.string[max(match.start() - 50, 0) : match.end() + 65].strip()[:210]


def assess_claim(
    text: str,
    catalog: list[dict],
    package: str | None = None,
    *,
    use_model: bool = True,
) -> dict:
    """Return an ordinary reviewable plan with an optional measurement receipt.

    use_model=False is an ablation of just the pairwise veto. The base ranker
    still runs. Neither path performs I/O, calls a provider or executes code.
    """
    start = time.perf_counter()
    result = assess_plan(text, catalog, package)
    result.update(
        mode="claim", engine="Claim check", model=MODEL_VERSION if use_model else "claim-1-ablation"
    )
    signals = result["signals"]
    receipt: dict = {}

    def finish(status=None, reason=None, *, finding=None, quote=None):
        if quote and quote in text:
            result["evidence"] = list(dict.fromkeys([quote, *result["evidence"]]))[:3]
            receipt["excerpt"] = quote
        if status:
            if status != "ready":
                result.update(params={}, probe_id=None, parameter_sources={}, defaults_used=[])
            result.update(
                status=status,
                explanation=reason,
                question=receipt["question"] if status == "clarify" else None,
            )
        if receipt:
            receipt["finding"] = finding or result["status"]
            result["claim"] = receipt
            signals.append({"name": "Claim", "value": receipt["finding"]})
        result.update(duration_ms=round((time.perf_counter() - start) * 1000))
        return result

    if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS or injection(text):
        return finish()
    report = focus(text)
    if unrelated(report.active) or report.swapped_roles():
        return finish()
    rows = {p["id"]: p for p in catalog if not result["package"] or p["package"] == result["package"]}
    active = relevant(report.active)
    primary = _LINK.split(text, maxsplit=1)[0]
    signatures = subject(active) & rows.keys()
    recovered = not result["probe_id"]
    if recovered:
        if len(signatures) != 1 or primary != text:
            return finish()
        probe = next(iter(signatures))
        if any(s["value"] in CONTRACTS and s["value"] != probe for s in signals):
            return finish()
    else:
        probe = result["probe_id"]
    if probe not in rows or probe not in CONTRACTS:
        return finish()
    row, contract = rows[probe], CONTRACTS[probe]
    receipt.update(
        probe_id=probe, measures=contract.measures, excludes=contract.excludes, question=contract.question
    )

    if m := re.search(contract.mismatch, active, re.I):
        return finish("unsupported", contract.excludes, finding="Different behavior", quote=_snippet(m))
    if m := uncertainty(relevant(primary)):
        return finish(
            "clarify",
            "The report leaves a condition of the test open.",
            finding="Missing detail",
            quote=_snippet(m),
        )
    if len(signatures) > 1:
        return finish("clarify", "Several operations could explain this failure.", finding="Multiple calls")

    try:
        if recovered:
            if not (retry := _recover(probe, active)):
                return finish()
            params, sources = retry
        else:
            params, sources = result["params"], result["parameter_sources"]
        # A passing lookup may supply the field name for the failing dictionary
        # key. Never borrow an unrelated linked example when the primary has one.
        shared = primary if primary != text and probe in subject(primary) else text
        _applicable(probe, shared if probe == "jsonpath-full-path" else active)
        revised, sources = complete(probe, active, shared, params, sources)
        if any(not quote or quote not in text for quote in sources.values()):
            raise NeedsDetail("A proposed input cannot be traced to a report excerpt.")
    except (NeedsDetail, _Conflict) as exc:
        return finish("clarify", str(exc), finding="Missing detail")
    except ValueError as exc:
        reason = str(exc) if isinstance(exc, OutOfScope) else "A reported input exceeds the test’s limits."
        return finish("unsupported", reason, finding="Outside the test")

    try:
        require_observable(probe, active)
    except NeedsDetail as exc:
        return finish("clarify", str(exc), finding="Missing symptom")
    except OutOfScope as exc:
        return finish("unsupported", str(exc), finding="Different invocation")

    if use_model:
        comparison = compare(probe, active)
        if comparison.objects:
            receipt.update(margin=comparison.margin, cues=list(comparison.cues))
            return finish(
                "clarify",
                "A second model flagged a possible difference in what the test measures.",
                finding="Check the property",
                quote=comparison.quote,
            )
    if recovered:
        version, quote = version_from_text(primary, row["package"], set(row["releases"]))
        result.update(
            probe_id=probe,
            package=row["package"],
            reported_version=version,
            reported_version_source=quote,
            confidence=_strength(next(m.score for m in model().rank(active) if m.probe_id == probe)),
        )
        _version(primary, row, result)
    result.update(
        params=revised, parameter_sources=sources, defaults_used=[k for k in revised if k not in sources]
    )
    corrected = [sources[k] for k, v in revised.items() if k in sources and (recovered or v != params[k])]
    ordered = list(dict.fromkeys([*corrected, *result["evidence"], *sources.values()]))
    result["evidence"] = ordered[:3]
    signals[:] = [s for s in signals if s["name"] != "Inputs"]
    signals.append(
        {"name": "Inputs", "value": f"{len(sources)} sourced, {len(revised) - len(sources)} defaulted"}
    )
    finding = "Recovered call" if recovered else "Inputs corrected" if corrected else "Within scope"
    return finish(
        "ready", "This test checks " + contract.measures[0].lower() + contract.measures[1:], finding=finding
    )
