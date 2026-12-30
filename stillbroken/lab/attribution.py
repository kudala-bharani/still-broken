"""Supplement the curated release detector for replay-only pins and build suffixes."""

from __future__ import annotations

import re

from ..releases import Attribution, attribute
from .pins import PINS


_NAMES = {
    "python-dateutil": r"\b(?:python[-_ ]?)?dateutil\b",
    "click": r"\bclick\b",
    "pydash": r"\bpydash\b",
    "jsonpath-ng": r"\bjsonpath[-_ ]?ng\b",
    "markdown": r"(?<![\w-])(?:python[-_ ]?)?markdown\b",
}
_NUMBER = r"\d{1,3}\.\d{1,3}(?:\.\d{1,4})?(?:(?:a|b|rc)\d+)?(?:\.post\d+)?(?:\.dev\d+)?"
_DECLARED = {
    key: re.compile(
        pattern
        + r"(?:[,.]?[ \t]*[`*]*?(?:version|release|__version__|main)(?:[ \t]+is)?[`*]*)?"
        + r"[\t =`()*:#'\"-]{0,12}v?(?P<value>"
        + _NUMBER
        + r")(?![\w+\-]|\.\w)",
        re.I,
    )
    for key, pattern in _NAMES.items()
}
_COMPARISON = re.compile(
    r"\b(?:works?|worked|working|last good|upgrade[d]? to|downgrad\w*|fix(?:ed|es)?|"
    r"release notes|changelog|roll(?:ed)? back|minimum|requires?|at least|unrelated|"
    r"propos\w*|target|pin(?:ned)? to|uninstall\w*)\b",
    re.I,
)
_REFERENCE = re.compile(r"(?:https?://|www\.)[^\s<>]+", re.I)
_PAIR = re.compile(r"[\s`()*:',-]{0,12}(?:(?:to|and|or|versus|vs\.?|→|->)[ \t]*)?v?\d+\.\d+\b", re.I)


def reported(text: str, package: str) -> dict:
    base = (
        attribute(text, package, None)
        if package not in {"markdown", "python-dateutil"}
        else Attribution("none")
    )
    result = {"status": base.status, "version": base.version}
    if (
        base.gap is not None and base.gap.finding not in {"Incomplete release", "Source build"}
    ) or base.status == "ambiguous":
        return result
    plain = _REFERENCE.sub(lambda m: " " * len(m[0]), text)
    mentions = list(_DECLARED[package].finditer(plain))
    # Retain the original policy on ordinary, three-part versions. Only extend
    # a direct package declaration with a real two-part release or exact build.
    if package not in {"markdown", "python-dateutil"} and not any(
        (m["value"] in PINS[package] and m["value"].count(".") == 1)
        or re.search(r"(?:dev|rc|post|a|b)\d", m["value"], re.I)
        for m in mentions
    ):
        return result
    if not mentions:
        return result
    if len({m["value"] for m in mentions}) != 1 or any(
        _PAIR.match(plain[m.end() : m.end() + 80]) for m in mentions
    ):
        return {"status": "ambiguous", "version": None}
    m = mentions[0]
    value = m["value"]
    if (
        base.gap
        and base.gap.finding == "Source build"
        and not re.search(r"(?:dev|rc|post|a|b)\d", value, re.I)
    ):
        return result
    if base.version and base.version != value:
        return {"status": "ambiguous", "version": None}
    start = plain.rfind("\n", 0, m.start()) + 1
    before = plain[max(start, m.start() - 75) : m.start()]
    line = before + plain[m.start() : m.end() + 78].split("\n")[0]
    if _COMPARISON.search(line) or re.search(r"[<>~!]=?$", before):
        return {"status": "none", "version": None}
    return {"status": "clear", "version": value}
