"""Bind a package version to an observation, independently of ranker confidence.

A package name or membership in the local wheel list identifies *what* a number
describes. Neither tells us *which run failed*. Only the latter can resolve a
comparison. The older extractor is retained for replay of the original studies.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

from .installation import uncertainty
from .planner._versions import PACKAGES
from .preflight import Reservation
from .runner import release_info


@dataclass(frozen=True)
class Attribution:
    status: Literal["clear", "ambiguous", "none"]
    version: str | None = None
    excerpt: str | None = None
    gap: Reservation | None = None


@dataclass(frozen=True)
class _Mention:
    value: str
    start: int
    end: int
    explicit: bool


_URL = re.compile(r"(?:https?://|www\.)[^\s<>]+", re.I)
_VERSION = re.compile(r"(?<![\w.])v?(\d{1,3}\.\d{1,3}\.\d{1,4})(?![\w+-]|\.\w)", re.I)
_DECORATION = (
    r"(?:,?[ \t_-]+(?:version|release)(?:\s+is)?|[ \t]+is|\.__version__\)?)?"
    r"[\s#*`'\"=:~_()-]{0,18}$"
)
_DECLARED = {name: re.compile(label + _DECORATION, re.I) for name, label in PACKAGES.items()}
_OTHER = re.compile(
    r"\b(?:python|cpython|py|pypy|macos|mac os x|ubuntu|linux|windows|darwin|pytest|pip|node(?:js)?|"
    r"typer|flask|django|sphinx|setuptools|wheel|poetry|uv|mypy|pydantic|numpy|git|shell|bash|tox|rich|"
    r"werkzeug|virtualenv|platform|gcc|llvm|clang|six|schema|kernel|darwin kernel|linux kernel|other (?:library|package))"
    + _DECORATION,
    re.I,
)
# Recognize local metadata, without maintaining a list of every possible
# dependency or app. A prompt or a traceback may contain many unrelated pins.
_METADATA = re.compile(
    r"(?:\b[\w.-]{1,64}[ \t]+(?:version|release)\s*(?::|=|is)\s*|"
    r"(?:^|[\r\n])\s*[-*+>` ]*(?:(?:my |our |the )?[\w.-]{2,48})\s*[:=]\s*|"
    r"\b(?:version|__version__)\s*=\s*|[\w.-]+\.__version__\)?\s*|"
    r"\b(?:app|application|project|client|service|plugin|tool|server|exporter|extension|module|command|binary|dependency|wrapper)\s*)"
    r"[\s`'\"*]{0,10}$",
    re.I,
)
_PACKAGE_FIELD = re.compile(
    r"(?:^|[\r\n:,*>\-])[\s*`-]*(?:(?:the|our|my)\s+)?"
    r"(?:(?:affected|current|failing|broken|reported|installed|working|previous|old|new|tested)\s+)?"
    r"(?:version|release|affected|current|failing|working|broken|works|fails|installed|environment|python package)"
    r"[\s*`]*(?::|is\b)[\s'\"*`]*$",
    re.I,
)
_OWNER = re.compile(
    r"^[`*'\"), ]{0,8}(?:(?:(?:in|from|on|shown in|listed in) [^.;\n!?]{1,32}\s+)?"
    r"(?:is|was|belongs to|refers to)\s+(?:(?:the )?(?:release|version|build)(?: number)?\s+)?)?"
    r"\b(?:of |for |to )?(?:our|my|the)\s+(?:[\w-]{1,15}\s+)?"
    r"(?:app|application|project|client|service|server|tool|plugin|module|binary|exporter|extension|wrapper)\b",
    re.I,
)
# Common version banners in diagnostics ("tool, version 1.0.0 from ...")
# and grouped runtime lists are independent of package release evidence.
_BANNER = re.compile(r"(?:^|\n)\s*[\w.+-]{2,60},\s+version\s+$", re.I)
_RUNTIME_LIST = re.compile(
    r"\b(?:python|cpython|pypy|py|macos|pytest|node|flask|bash)\b"
    r"(?:,? version)?\s*[:=]?\s*[\d.]+\s*\(?(?:also (?:seen|tested|fails?|appears?|works?) (?:on|with|in)|"
    r"also affects|tested (?:on|with))\s*$",
    re.I,
)
_MALFORMED_PEER = re.compile(
    r"^\s*(?:(?:or|and|versus|vs\.?|/)\s+|[,;]\s*)v?\d{1,3}(?:\.\d{1,3},\d{1,4}|,\d{1,3}\.\d{1,4})(?!\w|\.\d)",
    re.I,
)
_PIN_NAME = re.compile(r"(?<![\w.-])([a-z][a-z0-9_+.-]{1,49})(?:-| {2,})(?:v)?$", re.I)
_ENV_COLUMN = re.compile(r"(?:^|[,\n;])\s*[-*`]*([a-z][a-z0-9_+.-]{1,49})\s+$", re.I)
_NOT_PACKAGE = frozenset(
    "return reproduce test affected runs used using fails works worked testing then downgraded upgraded "
    "now still either vs. compared tested actually running last on in of if was is to from for with or and "
    "vs since before after release version previous current working broken".split()
)
_RELEASE_TITLE = re.compile(
    r"^[#*`\s]*(?:(?:click|pydash|jsonpath[-_]ng) )?(?:release(?: version)?|releasing|prepare(?: for)?(?: release)?) "
    r"v?\d+(?:\.\d+){1,2}[\s`*.]*$",
    re.I,
)
_RELEASE_STEPS = re.compile(
    r"\b(?:tentative guidelines|release checklist|release steps|release preparation|"
    r"remove deprecations|target milestone|next major release)\b",
    re.I,
)
_NOTEBOOK = {
    k: re.compile(pattern + r"\.__version__[ \t]*[\r\n]+\s*Out\[\d+\]:\s*['\"]?$", re.I)
    for k, pattern in PACKAGES.items()
}
_VERSION_HEADING = re.compile(
    r"(?:^|\n)[ \t]*[-#*`]*\s*(?:package )?version[:*` ]{1,10}[\r\n]+[\s*`''\"]{0,12}$",
    re.I,
)
_PLANNING = re.compile(
    r"\b(?:release (?:checklist|plan(?:ning)?|schedule|tracker)|planning (?:for|the) (?:v?\d|release)|roadmap|milestone tracker|release notes)\b",
    re.I,
)
_ASSIGN = re.compile(r"[\w-]+\s*(?:==|~=|!=)\s*`?$")
_GENERIC = re.compile(
    r"\b(?:version|release|upgrade[ds]?|downgrade[ds]?|since|from|on|to)\b" + _DECORATION, re.I
)
_JOIN = re.compile(r"[\s`'\"(),/–-]{1,12}(?:(?:and|or|vs\.?|to|through|→|->)\s*)?[\s`'\"]{0,6}", re.I)
_EDGE = re.compile(r"(?:\s|[`*_'\"()])*?(?:to|→|->)(?:\s|[`*_'\"()])*", re.I)
_BOUND = re.compile(r"(?<!-)(?:[<>!~]=?|\^)\s*`?\s*$")
_BREAK = re.compile(
    r"[\r\n;!?]|\s[-—–]\s|(?<=\.)\s+|,\s+(?=(?:but|whereas|while|however|by contrast)\b)", re.I
)
_AND = re.compile(r"\b(?:but|whereas|however|while|in contrast)\b", re.I)

# Keep role evidence local to a mention. E.g. "A loses messages. B captured
# both." Do not use a keyword anywhere in the report as a vote for A or B.
_FAILURE = re.compile(
    r"\b(?:fail(?:s|ed|ure|ing)?|bug|broke[n]?|breaks?|breaking (?:with|in|on|after)|regress(?:ed|ion|es)|errors?|incorrect\w*|"
    r"crash\w*|rais(?:e[sd]?|ing)|throws?|unexpected\w*|no longer|stop(?:ped|s) working|"
    r"missing|(?:output|result) (?:is|was) empty|empty output|los(?:e[sd]?|ing|t)|disappear\w*|drop(?:s|ped|ping)?|vanish\w*|"
    r"ignores?|(?:still |always )?(?:gives?|prints?|returns?|sees?) (?:me )?[`'\"]?(?:None|False)|requires? an argument|"
    r"wrong|traceback|instead of|not (?:working|captured|working correctly)|"
    r"(?:doesn.t|does not|won.t|cannot|can.t|never) (?:work|capture|accept|return|show|print|see)\w*)\b",
    re.I,
)
_SUCCESS = re.compile(
    r"\b(?:works|worked|pass(?:es|ed)|(?:tests?|checks?|assertions?) pass|retested (?:ok|fine)|succeed\w*|success\w*|unaffected|last good|distinguishes|"
    r"without (?:an? )?(?:error|issue|problem)|(?:is|was|runs?|seems?) (?:fine|ok|good)|as expected|"
    r"(?:captured|captures|printed|prints|shows?|included|returned|returns|preserved|preserves) "
    r"(?:it\b|both\b|everything\b|the (?:full |expected )?(?:text|line|message|output)\b)|"
    r"(?:doesn.t|does not|never) (?:fail|crash|raise|exhibit|have|occur|happen|reproduce)\w*|"
    r"no (?:such )?(?:problem|error|failure|issue)|(?:fix(?:ed|es)|resolv(?:ed|es)) (?:it|this|the|in|on|by))\b",
    re.I,
)
_OLD = re.compile(
    r"(?:\b(?:back on|roll(?:ing|ed)? back to|previously|earlier pin|regression from|regressed from|before|until|used to|downgrad(?:ing|ed) to)|\b(?:upgrad\w*|moving) from)\s*[^;:,.]{0,24}$",
    re.I,
)
_NEW = re.compile(
    r"\b(?:affected|problematic|failing|broken|since|(?:can |could )?reproduce[d]? (?:it |this )?(?:on|with|in)|introduced in|regressed in|started (?:with|in|after)|upgrad(?:ed|ing) to)\s*[^;:,.]{0,24}$",
    re.I,
)
_UNATTRIBUTED = re.compile(
    r"\b(?:unlabel(?:l)?ed|unmarked|unidentified|indistinguishable|mixed (?:runs?|logs?|results?)|"
    r"one of (?:the |two |these |our )?(?:\d+ )?(?:jobs?|runs?|versions?|workers?|builds?|images?|environments?)|"
    r"(?:no|without|missing|lost|removed|stripped|hid(?:den)?|lacks?) (?:the |its |a |their )?"
    r"(?:(?:package|version|release|run|job|worker|build|kernel|image|container|host|environment) )?"
    r"(?:label|tag|metadata|id(?:entifier)?|digest|version|banner|release|header|prefix)s?|"
    r"(?:can.t|cannot|couldn.t|could not|don.t|do not|unable to) (?:tell|identify|remember|say|recover|"
    r"distinguish|pin|determine|trace|work out|link|attribute|match|map) (?:from .{0,25} )?"
    r"(?:the (?:job|failure|error|version|output|trace|log|build)|which|whether|what release)|"
    r"not sure (?:which(?! (?:change|commit|patch|line|part|fix|behavior)\b)|whether)|"
    r"only one (?:failed|fails|broke|crashed))\b",
    re.I,
)


def _mentions(text: str, package: str) -> list[_Mention]:
    """Ignore URLs, dependency constraints, Python and other package versions."""
    known = {row["version"] for row in release_info(package)}
    majors = {v.split(".")[0] for v in known}
    items: list[_Mention] = []
    clean = _URL.sub(lambda m: " " * len(m[0]), text)
    other_end: int | None = None
    package_end: int | None = None
    # An unpinned declared major can anchor a bare comparison in either order.
    for match in _VERSION.finditer(clean):
        if _DECLARED[package].search(clean[max(0, match.start() - 80) : match.start()]):
            majors.add(match[1].split(".")[0])
    for match in _VERSION.finditer(clean):
        left = clean[max(0, match.start() - 80) : match.start()]
        own = bool(
            _DECLARED[package].search(left)
            or _VERSION_HEADING.search(left)
            or _NOTEBOOK[package].search(clean[max(0, match.start() - 256) : match.start()])
        )
        # PEP 503-style names in pip's "Successfully installed" output and
        # name/value columns are environment evidence, not prose comparisons.
        dist = _PIN_NAME.search(left) or _ENV_COLUMN.search(left)
        owns_neighbor = (
            package_end is not None
            and match.start() - package_end < 28
            and _JOIN.fullmatch(clean[package_end : match.start()])
        )
        other = not own and (
            _OTHER.search(left)
            or _BANNER.search(left)
            or _RUNTIME_LIST.search(left)
            or any(p != package and name.search(left) for p, name in _DECLARED.items())
            or _ASSIGN.search(left)
            or (_METADATA.search(left) and not _PACKAGE_FIELD.search(left))
            or _OWNER.search(clean[match.end() : match.end() + 90])
            or dist
            and dist[1].lower() not in _NOT_PACKAGE
            or (
                other_end is not None
                and match.start() - other_end < 28
                and _JOIN.fullmatch(clean[other_end : match.start()])
            )
        )
        other_end = match.end() if other else None
        if other or _BOUND.search(left):
            continue
        value = match[1]
        if (
            not own
            and not owns_neighbor
            and value not in known
            and value.split(".")[0] not in majors
            and not _GENERIC.search(left)
        ):
            continue
        package_end = match.end()
        items.append(_Mention(value, match.start(), match.end(), own))
    return items


def _quote(text: str, item: _Mention) -> str:
    start = max(text.rfind("\n", 0, item.start) + 1, item.start - 77)
    return text[start : item.end + 112].split("\n", 1)[0].strip()


def _roles(text: str, entries: list[_Mention]) -> tuple[dict[str, _Mention], set[str]]:
    failing: dict[str, _Mention] = {}
    passing: set[str] = set()
    for i, item in enumerate(entries):
        prior = entries[i - 1] if i else None
        following = entries[i + 1] if i + 1 < len(entries) else None
        start = max(item.start - 98, prior.end if prior else 0)
        stop = min(item.end + 124, following.start if following else len(text))
        left = _AND.split(_BREAK.split(text[start : item.start])[-1])[-1]
        right = _AND.split(_BREAK.split(text[item.end : stop])[0])[0]
        if (
            following
            and "(" in right
            and right.rstrip().lower().endswith(("with", "in", "on", "click", "pydash", "jsonpath-ng"))
        ):
            # A version field can have a parenthesized working comparison.
            right = right.rsplit("(", 1)[0]
        if prior and _JOIN.fullmatch(text[prior.end : item.start]) and prior.value != item.value:
            relative = re.search(r"\b(?:the )?(latter|former)(?: (?:one|release|version))?\b", right, re.I)
            if relative and _FAILURE.search(right):
                failed, control = (item, prior) if relative[1].lower() == "latter" else (prior, item)
                passing.add(control.value)
                failing[failed.value] = failed
                continue
        # Split "A fails, B works" at the comma without dropping "On A, ...".
        if prior and "," in left:
            left = left.rsplit(",", 1)[-1]
        if following and "," in right:
            prefix, suffix = right.rsplit(",", 1)
            if prefix.strip() or re.search(
                r"\b(?:works?|passes|fails|broken) (?:on|in|with)\s*$", suffix, re.I
            ):
                right = prefix
        if (
            following
            and following.start - item.end <= 40
            and _EDGE.fullmatch(text[item.end : following.start])
        ):
            # Let the destination consume the transition once. Otherwise a
            # preceding "fails after upgrading ... from" also blames the origin.
            continue
        if prior and item.start - prior.end <= 40 and _EDGE.fullmatch(text[prior.end : item.start]):
            # A successful destination is a repair, even if it is newer.
            # "I upgraded from A to B and it works" implicates A, not B.
            if _SUCCESS.search(right) and not _FAILURE.search(right):
                passing.add(item.value)
                failing[prior.value] = prior
            else:
                passing.add(prior.value)
                failing[item.value] = item
            continue
        # In "A and B fail" the predicate applies to a group. In "A
        # failed and B passed" keep the failure on A's side of the boundary.
        if prior and prior.end >= item.start - len(left):
            left = re.split(r"\band\b", left, flags=re.I)[-1]
        if following and following.start <= item.end + len(right):
            right = re.split(r"\band\b", right, flags=re.I)[0]
        clause = re.sub(
            r"\b(?:bug|error) (?:report )?(?:form|template)\b", "form", left + " " + right, flags=re.I
        )
        # Installing a wheel successfully says nothing about its behavior.
        success = _SUCCESS.search(re.sub(r"\bsuccessfully (?:un)?installed\b", "", clause, flags=re.I))
        negative = _FAILURE.search(clause)
        if (
            success and success[0].lower().startswith(("no ", "without ", "does", "never "))
        ) or _OLD.search(left):
            passing.add(item.value)
        elif negative or (_NEW.search(left) and not success):
            failing[item.value] = item
        elif success:
            passing.add(item.value)
    return failing, passing


_NOW = re.compile(
    r"(?:^|\n)[ \t]*(?:and )?(?:now|currently|after(?: the)? upgrade)\s*:\s*"
    r"(?:[`$> \t]*)(?:(?:python(?:3)? -m )?pip(?:3)? install )?[\w.-]{2,48}\s*==\s*$",
    re.I,
)
_MAJOR_UPGRADE = re.compile(
    r"\b(?:after|with|since|following) (?:the |my |our )?upgrad(?:e|ing) to (?:version |v)(\d{1,3})\b(?!\.\d)",
    re.I,
)


def _current_target(primary: str, items: list[_Mention]) -> _Mention | None:
    """Use a paired before/now transcript or an explicit major transition.

    This only disambiguates *existing* full versions. Never synthesize a
    patch number or take the larger number as evidence of what failed.
    """
    if len({m.value for m in items}) != 2:
        return None
    choices = {
        m.value: m for m in items if m.explicit and _NOW.search(primary[max(0, m.start - 110) : m.start])
    }
    for major in _MAJOR_UPGRADE.findall(primary):
        for m in items:
            if m.value.startswith(major + ".") and (
                m.explicit or re.search(r"\bversion\s+$", primary[max(0, m.start - 12) : m.start], re.I)
            ):
                choices[m.value] = m
    if len(choices) == 1:
        return next(iter(choices.values()))
    return None


_INSTALLED_FIELD = {
    key: re.compile(r"(?:^|\n)\s*[-+*`|\s]{0,12}" + pattern + r"\s*(?:version)?\s*[`*:=|]+\s*[`*v]*$", re.I)
    for key, pattern in PACKAGES.items()
}
_HISTORY = re.compile(
    r"\b(?:since|regression from|regressed from|before|previously|implementation (?:on|in)|"
    r"introduced in|started (?:in|with|after)|until|working (?:on|in|with))\s+[^.;:!?]{0,30}$",
    re.I,
)


def _current_install(text: str, package: str, items: list[_Mention]) -> _Mention | None:
    """Resolve a current environment field against comparisons *only*.

    A valid field is not enough to override two possible jobs, competing
    explicit failures, or an unexplained version elsewhere.
    """
    fields: dict[str, _Mention] = {}
    history: set[str] = set()
    for item in items:
        before = text[max(0, item.start - 94) : item.start]
        if _INSTALLED_FIELD[package].search(before):
            fields[item.value] = item
        elif _HISTORY.search(before):
            history.add(item.value)
    if len(fields) == 1:
        item = next(iter(fields.values()))
        if {m.value for m in items} - {item.value} <= history:
            return item
    return None


def attribute(primary: str, package: str, selected: str | None) -> Attribution:
    """Inspect the original primary report, preserving exact evidence spans."""
    heading = primary.split("\n", 1)[0][:180]
    if (
        _PLANNING.search(heading)
        or _RELEASE_TITLE.fullmatch(heading)
        or (
            re.fullmatch(PACKAGES[package] + r"\s+v?\d+(?:\.\d+){1,2}\s*", heading, re.I)
            and _RELEASE_STEPS.search(primary)
        )
    ):
        return Attribution("none")
    items = _mentions(primary, package)
    for item in items:
        if _MALFORMED_PEER.match(primary[item.end : item.end + 50]):
            return Attribution("ambiguous", excerpt=_quote(primary, item))
    result = _select(primary, package, selected, items)
    several = len({m.value for m in items}) > 1
    gap = uncertainty(primary, package, result.version, several=several)
    if gap:
        return Attribution("none", excerpt=gap.excerpt, gap=gap)
    return result


def _select(primary: str, package: str, selected: str | None, items: list[_Mention]) -> Attribution:
    versions = {m.value: m for m in items}
    if not items:
        return Attribution("none")
    bad, good = _roles(primary, items)
    if len(versions) == 1:
        item = items[0]
        if (
            item.value in good
            and item.value not in bad
            and not (selected == item.value and _FAILURE.search(primary))
        ):
            return Attribution("none")
        if item.value == selected or item.value in bad or item.explicit:
            return Attribution("clear", item.value, _quote(primary, bad.get(item.value, item)))
        return Attribution("none")

    # A shared record cannot tell which worker failed. Neither a package label
    # nor the fact that a wheel is installed distinguishes the participants.
    undecided = [version for version in versions if version not in good]
    unknown = _UNATTRIBUTED.search(primary)
    current = _current_install(primary, package, items)
    if (
        current
        and current.value not in good
        and not (
            unknown
            and re.search(
                r"\b(?:logs?|build|version|release|job|worker|run|host|image|failed|which (?:one|of))\b",
                primary[unknown.start() : unknown.end() + 25],
                re.I,
            )
        )
    ):
        return Attribution("clear", current.value, _quote(primary, current))
    if unknown and len(undecided) > 1:
        quote = primary[max(0, unknown.start() - 73) : unknown.end() + 80].strip()
        return Attribution("ambiguous", excerpt=quote)
    if len(bad) == 1:
        choice = next(iter(bad.values()))
        # Reject bare enumerations even if the trailing predicate happens
        # to sit closer to the last number. An explicit control can settle it.
        for a, b in zip(items, items[1:]):
            if (
                a.value != b.value
                and choice.start in (a.start, b.start)
                and b.start - a.end < 48
                and _JOIN.fullmatch(primary[a.end : b.start])
                and not _EDGE.fullmatch(primary[a.end : b.start])
                and a.value not in good
                and b.value not in good
            ):
                return Attribution("ambiguous", excerpt=_quote(primary, a))
        return Attribution("clear", choice.value, _quote(primary, choice))
    if not bad and len(undecided) == 1:
        item = versions[undecided[0]]
        return Attribution("clear", item.value, _quote(primary, item))
    if not bad and not undecided:
        return Attribution("none")
    if not bad and not unknown and (item := _current_target(primary, items)):
        return Attribution("clear", item.value, _quote(primary, item))
    # A specific comparison can describe expected results without literal
    # pass/fail words ("only ... in the new build", "as the old one does").
    if (
        not bad
        and selected in versions
        and re.search(
            r"\b(?:only (?:see|saw|happens?|occurs?) (?:this )?(?:in|on|with) the new|"
            r"(?:which|that) is (?:exactly )?what|(?:expected|desired) (?:behavior|result|value) (?:in|on)|"
            r"used to|previously|the (?:older|previous) (?:version|release|build))\b",
            primary,
            re.I,
        )
    ):
        return Attribution("clear", selected, _quote(primary, versions[selected]))
    return Attribution("ambiguous", excerpt=_quote(primary, items[0]))
