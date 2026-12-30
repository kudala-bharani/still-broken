"""Distinguish an affected package release from runtime and comparison versions."""
from __future__ import annotations

import re

from ._focus import focus

PACKAGES = {
    "click": r"\bclick\b",
    "jsonpath-ng": r"\bjsonpath(?:[-_ ]?ng)?\b",
    "pydash": r"\bpydash\b",
}
_LINKED = re.compile(r"(?im)^Linked report #\d+\s*$")
_RELEASE = re.compile(r"(?<![\w.])[vV]?(\d{1,3}\.\d{1,3}\.\d{1,3})(?![\w+-]|\.\w)")
_RUNTIME = re.compile(
    r"\b(?:python|cpython|py|pypy|macos|ubuntu|linux|darwin|nixos|windows|node|"
    r"nodejs|pytest|pip|django|flask|typer|poetry|uv|pydantic|numpy|six|setuptools|"
    r"git|other (?:library|package)|custom library)(?:\s+version)?[\s#:=*~-]*$", re.I
)
_BREAKS = re.compile(
    r"\b(?:since|after|starting|regression|fails?|failing|broken|broke|breaks?|"
    r"bad|affected|occurs?|present|current|using|installed|reproduc(?:e[sd]?|ible)|"
    r"crashes?|instead of)\b[^.;]{0,26}$|(?:\bto|→|->)\s*$", re.I)
_BREAKS_NEXT = re.compile(
    r"^[\s:)*]*(?:now |it |still |is )?(?:fails?|doesn.t|stopped|no longer|broke|broken|"
    r"crashes?|breaks?|raises?|regressed|regression|instead of)\b", re.I)
_NEGATED = re.compile(
    r"\b(?:not|never|doesn.t|isn.t|no longer|stopped)\s+(?:\w+\s+)?(?:works?|working|fixed)\b", re.I)
_WORKS = re.compile(
    r"\b(?:worked|works?|working|fix(?:ed|es)?|unaffected|last good|downgraded|"
    r"previous|earlier|before|until|expected in|resolved|waiting for)\b[^.;]{0,26}$", re.I)
_WORKS_NEXT = re.compile(
    r"^[\s:)*]*(?:(?:now |it |is |still |previously )?(?:works?|worked|fixed|passes|"
    r"good|fine|was fine|fixes|is fine|is good|to)\b|->|→)", re.I)
_SPLIT = re.compile(r"[,;!?]|\b(?:and|but|whereas|while|although|then)\b", re.I)


def package_name(value: str | None) -> str | None:
    if value is None:
        return None
    canonical = value.strip().lower().split("/")[-1].replace("_", "-")
    return {"jsonpath": "jsonpath-ng"}.get(canonical, canonical)


def version_from_text(text: str, package: str | None, releases: set[str]) -> tuple[str | None, str | None]:
    """Return a full release plus an exact excerpt. Avoid guessing from ties."""
    current = _LINKED.split(text, maxsplit=1)[0]
    comparison = focus(current)
    if comparison.controls and _RELEASE.search(comparison.active):
        current = comparison.active
    label = PACKAGES.get(package, r"(?!)")
    direct = re.compile(label + r"(?:[\s*_-]+version)?[\s*:~=()_-]*$", re.I)
    scores: dict[str, tuple[int, str]] = {}
    for raw in current.splitlines():
        line = re.sub(r"https?://[^\s<>]+", lambda m: " " * len(m[0]), raw)
        previous = 0
        for match in _RELEASE.finditer(line):
            v = match[1]
            start, end = match.span()
            left = _SPLIT.split(line[max(previous, start - 60):start])[-1]
            right = _SPLIT.split(line[end:end + 40])[0]
            previous = end
            if _RUNTIME.search(left) or re.search(r"(?<!-)[<>!~]=?\s*$", left):
                continue
            if any(
                other != package and re.search(pattern + r"(?:\s+version)?[\s:=*-]*$", left, re.I)
                for other, pattern in PACKAGES.items()
            ):
                continue
            declared = direct.search(left)
            known = v in releases
            generic = bool(re.search(r"\b(?:version|release|upgraded|from|to)\b\s*[:= ]*$", left, re.I))
            broken = bool(_BREAKS.search(left) or _BREAKS_NEXT.search(right))
            good = bool(_WORKS.search(left) or _WORKS_NEXT.search(right))
            if not (known or declared or generic or broken):
                continue
            if not declared and re.search(r"\b[\w-]+\s*==\s*$", left):
                continue
            if not declared and not known and v.split(".")[0] in ("2", "3"):
                continue
            # Weight explicit environment labels above guesses in comparative prose.
            score = (3 if known else 0) + (5 if declared else 0) + (1 if generic else 0)
            if declared and re.search(r"\bversion\b|==", declared[0], re.I):
                score += 6
            if _NEGATED.search(left):
                broken = True
                good = False
            elif "instead of" in left.lower():
                good = False
            score += (9 if broken else 0) - (22 if good else 0)
            if score <= 0:
                continue
            excerpt = raw.strip() if len(raw) <= 210 else raw[max(0, start - 90):end + 90].strip()
            if v not in scores or score > scores[v][0]:
                scores[v] = score, excerpt
    best = sorted(scores, key=lambda key: scores[key][0], reverse=True)
    if not best or len(best) > 1 and scores[best[0]][0] == scores[best[1]][0]:
        return None, None
    return best[0], scores[best[0]][1]
