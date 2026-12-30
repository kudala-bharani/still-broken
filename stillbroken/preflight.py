"""Check the inputs a live proposal would actually give to the runner."""

from __future__ import annotations

import re
from typing import NamedTuple

from .claim._contracts import CONTRACTS
from .planner._focus import focus

PROBE = "jsonpath-nonmapping"
EXPLANATION = (
    "This check uses the field name itself as the string or as the only item in a list. "
    "It would change the input in the reported call."
)
QUESTION = "Does it also fail when the string or the only list item exactly matches the field name?"

# Skip the filter predicate, including a simple call with its own commas.
# Leave names and arbitrary expressions to the existing planner. For inputs
# beginning with a list or quote, require the complete shape the recipe builds.
_DATA = re.compile(
    r"""\.(?:update\s*\(|filter\s*\((?:[^(),]|\([^()]{0,80}\)){1,180},)"""
    r"""\s*(?:data\s*=\s*)?(?=\[|[ruRU]?['"])"""
)


def conflicting_input(text: str, field: str) -> str | None:
    """Find a conflicting literal without executing, decoding or evaluating snippets."""
    name = re.escape(field)
    string = rf"""[ruRU]?(?:'{name}'|"{name}")"""
    exact = re.compile(rf"(?:{string}|\[\s*{string}(?:\s*,)?\s*\])\s*[,)]")
    # A linked example can supply a missing call. It cannot replace an explicit
    # input in the main report. Ignore working comparisons in either section.
    for section in text.split("\n\nLinked report #", 1):
        report = focus(section)
        seen = False
        for call in _DATA.finditer(report.active):
            seen = True
            if not exact.match(report.active, call.end(), call.end() + 256):
                # Include the selector when it appears next to the call.
                start = max(report.active.rfind("\n", 0, call.start()) + 1, call.start() - 48)
                excerpt = report.active[start : start + 210].strip()
                return report.quote(excerpt, text) or call[0].splitlines()[0]
        if seen:
            break
    return None


class Reservation(NamedTuple):
    finding: str
    reason: str
    question: str
    excerpt: str


# The live editor can ask for clarification even when the two planners agree.
# They share extraction logic, so agreement alone cannot resolve alternatives.
# Only consider the primary report for these checks. A linked issue may relate
# to a different interpreter, package version, symptom or deployment.
_VERSION = re.compile(r"(?<![\w.])v?(\d{1,3}\.\d{1,3}\.\d{1,4})(?!\w|\.\d)", re.I)
_PYTHON = re.compile(r"\b(?:c?python|py)(?:[ _-]+version)?[\s:='`-]{0,10}v?$", re.I)
_ALTERNATE_VERSIONS = re.compile(r"[\s`'\"(),/]{0,10}(?:or|vs\.?|/|and/or)[\s`'\"()]{0,10}(?:v)?", re.I)
_UNRESOLVED = re.compile(
    r"\b(?:conflicting|contradict\w*|disagree\w*|inconsistent|mixed up|ambiguous|"
    r"(?:not|(?:do|does|did)n['’]t) (?:know|sure|certain|tell|clear|recover|remember|recall|identify|confirm)|"
    r"(?:unable to|no (?:way to|record of)) (?:tell|recover|determine|identify|confirm)|"
    r"(?:can['’]t|cannot) (?:tell|recover|remember|recall|confirm|determine|identify|find|see)|"
    r"unsure|unclear|unknown|nobody knows|no longer (?:says|shows|tells|records)|"
    r"lost (?:the )?(?:log|record|trace|declaration)|which (?:one|of (?:the|these)|job|build)|"
    r"(?:only|exactly) one (?:of \w+ )?(?:failed|fails|broke|breaks|crashed))\b",
    re.I,
)
_VERSION_CONTEXT = re.compile(
    r"\b(?:release|version|installed|pinned|build|running|job|environment|logs?|lockfile|traceback)s?\b",
    re.I,
)
# Restrict a numerical choice to a single clause. Avoid treating the endpoints
# of an ordinary range, a known good control or two different API roles as rivals.
_NUMERIC_CHOICE = re.compile(
    r"(?<![\w.])-?\d{1,4}(?:\]|[`')\"]){0,3}\s+(?:or|vs\.?)\s+"
    r"(?:[`'\"(\[]){0,3}-?\d{1,4}(?!\w|\.\d)",
    re.I,
)
_TYPES = re.compile(
    r"\b(?:str(?:ing)?|text|int(?:eger)?|inferred|inference|explicit|bool(?:ean)?)\b",
    re.I,
)
_FIELD_CHOICE = re.compile(r"--[\w-]+\s+or\s+--[\w-]+|['\"`][\w-]+['\"`]\s+or\s+['\"`][\w-]+['\"`]", re.I)
_ORDER = re.compile(
    r"\b(?:reorder\w*|interleav\w*|out of order|(?:wrong|reverse[ds]?|original|relative|different|"
    r"mixed|printing|line|stream|output) order|order (?:of|is|changed|changes|matters|was|gets)|"
    r"(?:loses?|lost|preserve\w*) (?:their |the )?order)\b",
    re.I,
)


def _excerpt(text: str, match: re.Match) -> str:
    # A projected focus may join noncontiguous snippets. Return verbatim text only.
    body = match.string
    start = max(body.rfind("\n", 0, match.start()) + 1, match.start() - 85)
    excerpt = body[start : start + 210].split("\n", 1)[0].strip()
    return excerpt if excerpt and excerpt in text else match[0]


def _release_doubt(active: str) -> re.Match | None:
    versions = []
    runtime_end = None
    for match in _VERSION.finditer(active):
        if _PYTHON.search(active[max(0, match.start() - 32) : match.start()]) or (
            runtime_end is not None
            and re.fullmatch(
                r"[\s,/'`–-]{1,12}(?:(?:or|and|to)\s+)?", active[runtime_end : match.start()], re.I
            )
        ):
            runtime_end = match.end()
        else:
            runtime_end = None
            versions.append(match)
    if len({m[1] for m in versions}) < 2:
        return None
    for left, right in zip(versions, versions[1:]):
        if left[1] != right[1] and _ALTERNATE_VERSIONS.fullmatch(active[left.end() : right.start()]):
            return left
    if _VERSION_CONTEXT.search(active):
        return _UNRESOLVED.search(active)
    return None


def _input_doubt(probe: str, active: str) -> re.Match | None:
    # Do not assume all alternatives in a report are uncertain. For example,
    # the JSONPath recipe can check both list and string, or update and filter.
    numeric = probe in {
        "click-float-clamp",
        "click-exit-stderr",
        "jsonpath-negative-index",
        "pydash-sample-size",
        "pydash-range-index",
    }
    choice = _NUMERIC_CHOICE.search(active) if numeric else _FIELD_CHOICE.search(active)
    if choice:
        # The clamp test always exercises both sides. Two examples of values
        # sent to a single, fully specified range are a useful comparison.
        prefix = active[max(0, choice.start() - 58) : choice.start()].split(". ")[-1]
        if probe != "click-float-clamp" or re.search(
            r"\b(?:min(?:imum)?|max(?:imum)?|bounds?|limit|endpoint|floor|ceiling)\b",
            prefix,
            re.I,
        ):
            return choice
    for cue in _UNRESOLVED.finditer(active):
        window = active[max(0, cue.start() - 160) : cue.end() + 160]
        if numeric:
            numbers = re.findall(r"(?<![\w.])-?\d{1,4}(?!\w|\.\d)", window)
            if len(set(numbers)) > 1 and re.search(r"\b(?:either|or|other|which|one of)\b", window, re.I):
                return cue
        elif probe in {"click-optional-value", "click-typed-flag"}:
            if len(set(_TYPES.findall(window.lower()))) >= 2 and re.search(r"\bor\b", window, re.I):
                return cue
        if len(set(re.findall(r"--[\w-]+", window))) > 1 and re.search(r"\b(?:or|which)\b", window, re.I):
            return cue
    return None


def reservation(text: str, probe: str, params: dict) -> Reservation | None:
    if probe == PROBE and (excerpt := conflicting_input(text, params["field"])):
        return Reservation("Different input", EXPLANATION, QUESTION, excerpt)
    primary = text.split("\n\nLinked report #", 1)[0]
    active = focus(primary).active
    if release := _release_doubt(active):
        return Reservation(
            "Conflicting releases",
            "The report names more than one possible failing release. Picking one would change the comparison.",
            "Which exact package version was installed in the failing environment?",
            _excerpt(text, release),
        )
    if probe == "click-exit-stderr" and (ordering := _ORDER.search(active)):
        return Reservation(
            "Output order",
            "This test checks whether one error line was captured. It cannot check the order of multiple lines.",
            "Is any error text missing, or is it all present in a different order?",
            _excerpt(text, ordering),
        )
    if probe in CONTRACTS and (choice := _input_doubt(probe, active)):
        return Reservation(
            "Competing inputs",
            "More than one input could describe the failing call. The test would use only one of them.",
            CONTRACTS[probe].question,
            _excerpt(text, choice),
        )
    return None


def check_inputs(text: str, proposal: dict) -> dict:
    """Withhold an unrepresentable plan without changing the measured planner."""
    if proposal["status"] != "ready":
        return proposal
    concern = reservation(text, proposal["probe_id"], proposal["params"])
    if not concern:
        return proposal
    result = dict(
        proposal,
        status="clarify",
        probe_id=None,
        params={},
        parameter_sources={},
        defaults_used=[],
        explanation=concern.reason,
        question=concern.question,
        evidence=[concern.excerpt],
        signals=[{"name": "Input check", "value": concern.finding}],
    )
    if concern.finding == "Conflicting releases":
        result.update(reported_version=None, reported_version_source=None)
    if "claim" in proposal:
        result["claim"] = dict(
            proposal["claim"], finding=concern.finding, question=concern.question, excerpt=concern.excerpt
        )
    return result
