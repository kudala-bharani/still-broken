"""Distinguish an omitted release from evidence that cannot identify a run."""

from __future__ import annotations

import re

from .planner._versions import PACKAGES
from .preflight import Reservation, _excerpt


def _patterns(expression: str) -> dict[str, re.Pattern]:
    return {k: re.compile(expression.replace("<package>", v), re.I) for k, v in PACKAGES.items()}


# A declared policy, a resolver step and a source checkout are not a stable
# installation. Use package-specific markers so that pytest or Python bounds
# do not disqualify an otherwise well specified report.
_RANGE = _patterns(
    r"<package>[\s`'\"*]{0,10}(?:(?:[<>!~]=?|\^)\s*v?\d|(?:==?\s*)?\d+(?:\.\d+)?\.[*xX])|"
    r"\b(?:minimum(?: (?:supported )?(?:requirement|version))?|lower bound|at least|up to)\s+(?:is |of )?<package>\s+v?\d|"
    r"<package>\s+v?\d+(?:\.\d+){1,2}(?:\+| (?:or (?:higher|newer|later|above)|and (?:up|above|later)))"
)
_PARTIAL = _patterns(
    r"<package>(?:[ \t]+version)?[\s:=`*'\"()_-]{1,14}v?\d{1,3}\.\d{1,3}(?![\w.-]\w|\d|\.\d)"
)
_SHARED = re.compile(
    r"\b(?:in ci|on ci|locally|on my (?:machine|laptop)) (?:and|as well as) "
    r"(?:in ci|on ci|locally|on my (?:machine|laptop))\b|\b(?:same|identical) (?:installed )?(?:build|version|environment)\b",
    re.I,
)
_UNPINNED = _patterns(
    r"<package>(?:\s+version)?[\s:=`*\"'(-]{0,12}v?\d+\.\d+(?:\.\d+)?[.-]?(?:a|b|alpha|beta|rc|post|dev)\d+\b|"
    r"<package>[ `:=-]{1,12}(?:(?:directly |built )?from |@ |on )?(?:a |the |our |my )?"
    r"(?:git(?:\+|hub|\b)|main\b|master\b|head\b|(?:development |feature |local |unreleased )?(?:branch|checkout|fork|commit)\b)|"
    r"\b(?:git\+https?://|(?:install(?:ed)?|running|using) (?:the )?(?:latest )?(?:commit|development build|head) (?:of |from )?).{0,55}<package>"
)
_UNRECORDED = _patterns(
    r"\b(?:unpinned|unlocked|unversioned|floating) (?:version of )?<package>|"
    r"<package>\s+(?:was |is |has been |remains )?(?:left )?(?:unpinned|unlocked|unversioned|not pinned)|"
    r"\b(?:didn.t|did not|unable to|forgot to|never|cannot|can.t|could not|couldn.t) "
    r"(?:record(?:ed)?|retrieved?|confirm(?:ed)?|log(?:ged)?|captured?|recover(?:ed)?|saved?|check(?:ed)?) (?:the |this |an? |exact |installed ){0,3}<package> (?:version|release)|"
    r"\b(?:version|release) of <package> (?:is |was )?(?:unknown|unavailable|unrecorded|missing)\b"
)
_COMPARISON = _patterns(
    r"\b(?:between|from|since)\s+(?:<package>\s+)?(?:version )?v?(\d+\.\d+\.\d+) (?:and later|and newer|onward|or higher)\b"
)
_PENDING = _patterns(
    r"\b(?:collecting|downloading|trying to install|failed to install)\s+<package>[\s=:-]*\d"
)
_NONCURRENT = _patterns(
    r"\b(?:the )?(?:documentation|docs|readme|tutorial|guide|example project) "
    r"(?:suggests?|recommends?|specif\w*|uses?|shows?|mentions?)\s+[`*]*<package>\s*[`*=]*\d"
)
_REMOTE = re.compile(
    r"\b(?:remote|different|separate|another|unrelated|other|isolated|second|stale|old|own|outside the) "
    r"(?:python [\d.]+ )?(?:kernel|runner|container|machine|job|image|venv|virtualenv|environment|dependencies|packages|build|interpreter|notebook)\b|"
    r"\b(?:ci|the (?:job|build|runner|notebook|test|container)) (?:failed|fails|installs? (?:its own|separate)|uses? (?:an? )?different)\b|"
    r"\b(?:failed|fails|broken|only (?:happens|occurs)) (?:in|on) (?:the )?(?:ci|remote|runner|notebook)\b",
    re.I,
)
_OTHER_SITE = re.compile(
    r"\b(?:local(?:ly)?|shell|workstation|laptop|host|base image|host machine|system python|outside (?:of )?(?:the )?(?:venv|container)|"
    r"another (?:job|machine)|development (?:machine|environment)|my (?:pc|machine)|on my end)\b",
    re.I,
)
_MISSING = re.compile(
    r"\b(?:(?:haven.t|have not|never|didn.t|cannot|can.t) (?:yet )?(?:check|record|save|verify|recover|see|confirm)\w* (?:its |the |that )?(?:packages?|versions?|dependencies|installed)|"
    r"(?:version|dependency|package) (?:is |was |has been )?(?:not (?:recorded|captured|logged|saved|known)|unknown|unavailable|missing))\b",
    re.I,
)
_UNCONFIRMED = re.compile(
    r"\b(?:(?:installed|actual|resolved|package|running) (?:package )?(?:version|release) (?:is |was )?"
    r"(?:unknown|unclear|unavailable|not (?:printed|logged|shown|saved|recorded|captured))|"
    r"(?:don't|do not|didn't|did not|can't|cannot|couldn't|could not|never|unable to) (?:know|find|tell|record|confirm|check|recover|log|see) "
    r"(?:which|what|the) (?:exact |installed |package |actual |resolved )?(?:version|release)|"
    r"no (?:version|release) (?:information|record|log|label|number)|"
    r"(?:missing|lost|without) (?:the )?(?:release|version|build) (?:label|information|metadata|tag|number))\b",
    re.I,
)
# Reliability is orthogonal to comparisons. Even if a second version worked,
# the *remaining* number can be a remembered guess or a pre-install pin.
_RETRACTED = re.compile(
    r"\b(?:no (?:record|way (?:of knowing|to tell)|evidence|idea) (?:of )?(?:what|which|whether|that)|"
    r"(?:lost|destroyed|deleted|removed|wiped|discarded) (?:the |that |my )?(?:(?:failed|failing|original|affected|old) )?"
    r"(?:venv|virtualenv|environment|runner|container|image|interpreter|worker|job|machine)|"
    r"only logged [^;\n]{0,60},? not (?:its |the )?(?:installed )?(?:packages|versions|dependencies)|"
    r"(?:environment|image|runner|container|job) (?:has |was |is |got )?(?:since |already )?(?:been )?"
    r"(?:removed|overwritten|replaced|discarded|deleted|destroyed|rebuilt|gone)|"
    r"(?:overwrit\w*|replac\w*|rebuil\w*|recreat\w*|discard\w*) (?:the |its )?(?:environment|venv|image|container|dependencies)|"
    r"(?:couldn.t|didn.t|can.t|unable to|could not|cannot|did not|no longer (?:can|have access to)) "
    r"(?:inspect|recover|access|retrieve|verify|check|identify|confirm|reconstruct|establish|determine|find) "
    r"(?:the |our |my |a )?(?:(?:actual|exact|original|installed|affected|failed|failing|broken|resolved|package) ){0,3}"
    r"(?:machine|environment|installation|run|image|version|job|build|release|logs?)|"
    r"(?:job|environment|run|image|worker|log) (?:is |was )?not (?:labelled|labeled|identified))\b",
    re.I,
)
_GUESS = re.compile(
    r"\b(?:guess(?:ed|ing)?|assum(?:e|ed|ing)|suspect(?:ed)?|guesstimate|from memory|"
    r"if I remember (?:right|correctly)|not (?:certain|sure) (?:whether|which|if|about)|"
    r"may be (?:wrong|mixing)|as an example|placeholder|"
    r"(?:form|template) (?:suggests?|prefills?|defaults? to|uses?)|(?:only |just )?(?:an? )?(?:guess|estimate|example version))\b",
    re.I,
)
_REFERENCE = re.compile(
    r"(?:collecting|download(?:ing)?|trying to install|failed to install|at least|up to|minimum(?: requirement)?(?: is)?|"
    r"(?:the )?(?:docs?|documentation|template|readme)\b[^.;\n]{0,36})\s*$",
    re.I,
)
_TRAILING_BOUND = re.compile(r"^(?:\+| (?:or (?:higher|newer|later|above)|and (?:up|above|later)))", re.I)


def uncertainty(text: str, package: str, resolved: str | None, *, several: bool) -> Reservation | None:
    """Reject clues which describe a different install or no install at all."""
    if several and not resolved:
        return None  # Preserve the more specific question about competing releases.
    evidence_loss = (
        _RETRACTED.search(text) or _UNCONFIRMED.search(text) or _UNRECORDED[package].search(text)
    )
    if resolved:
        # A guess about another package or about a *cause* is not a guess
        # about the release. Restrict local qualifiers to this mention.
        qualifications = []
        for value in re.finditer(r"(?<![\d.])" + re.escape(resolved) + r"(?!\d)", text):
            start = max(0, value.start() - 80)
            end = min(len(text), value.end() + 60)
            left = re.split(r"[\n;!?]|\.\s", text[start : value.start()])[-1]
            right = re.split(r"[\n;!?]|\.\s", text[value.end() : end])[0]
            qualifications.append(_GUESS.search(text, value.start() - len(left), value.end() + len(right)))
        if qualifications and all(qualifications):
            evidence_loss = qualifications[0]
    if evidence_loss:
        return Reservation(
            "Missing release evidence",
            "The failing run needs its own version record. A guess or a working comparison cannot establish that version.",
            f"Can you confirm the exact {package} version from the same run that produced this failure?",
            _excerpt(text, evidence_loss),
        )
    installed = False
    if resolved:
        exact = re.compile(
            PACKAGES[package]
            + r"(?:[ \t]+version)?[\s:='\"`*()-]{0,15}v?"
            + re.escape(resolved)
            + r"(?![\w.-]\w)",
            re.I,
        )
        for match in exact.finditer(text):
            prefix = text[max(0, match.start() - 70) : match.start()]
            if not _REFERENCE.search(prefix) and not _TRAILING_BOUND.match(
                text[match.end() : match.end() + 20]
            ):
                installed = True
                break
    constraint = _RANGE[package].search(text)
    comparison = _COMPARISON[package].search(text)
    if comparison and comparison[1] == resolved:
        constraint = comparison
    if constraint and not installed:
        return Reservation(
            "Unresolved requirement",
            "A version requirement limits what the resolver can install. It does not identify the release that produced this output.",
            f"Which exact {package} version was installed in the failing process after dependencies were resolved?",
            _excerpt(text, constraint),
        )
    if (build := _UNPINNED[package].search(text)) and not installed:
        return Reservation(
            "Source build",
            "The report describes a source or pre-release build. The release checks use published stable wheels.",
            f"Can you reproduce this on a published {package} release? If so, which exact version?",
            _excerpt(text, build),
        )
    if not resolved and (partial := _PARTIAL[package].search(text)):
        return Reservation(
            "Incomplete release",
            "The report identifies a release series. Different patch releases within it can behave differently.",
            f"Which exact {package} version, including the patch number, produced this failure?",
            _excerpt(text, partial),
        )
    other = _OTHER_SITE.search(text)
    different = _REMOTE.search(text) or _MISSING.search(text)
    evidence = _NONCURRENT[package].search(text) or _PENDING[package].search(text)
    if (
        not several
        and other
        and different
        and (resolved or _MISSING.search(text))
        and not _SHARED.search(text)
    ):
        return Reservation(
            "Different environment",
            "The version shown may belong to a different environment from the one that failed.",
            f"What version of {package} does the failing process itself load?",
            _excerpt(text, different),
        )
    if evidence and not installed:
        return Reservation(
            "Unconfirmed installation",
            "A recommendation or an attempted installation does not establish which package was running.",
            f"Which exact {package} version was loaded when the problem occurred?",
            _excerpt(text, evidence),
        )
    return None
