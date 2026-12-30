"""Check a proposed measurement against the primary report, before a run.

These checks are shared by every planner and reviewer. The historical input
checks remain separate so the original workflow can still be replayed.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from . import preflight
from .preflight import Reservation
from .releases import Attribution, attribute
from .runner._catalog import find_probe


@dataclass(frozen=True)
class Limit:
    name: str
    reason: str
    question: str
    cue: re.Pattern[str]


# The distinction follows the assertions in runner/_recipes.py. A test can
# identify the right API but still erase the difference the report describes.
_CONTENTS = Limit(
    "Output contents",
    "This test checks whether a message survives a nonzero exit. It cannot tell whether the command produced the right records or how often a particular string appeared.",
    "Did the command produce the expected output before it exited? What did Result.output contain?",
    re.compile(
        r"\b(?:\w+\.)?(?:output|stdout|stderr)\s*\.\s*count\s*\(|"
        r"\b(?:expects?|expected|returns?|printed|got|writes?|wrote|produces?|produced|missing)\s+"
        r"(?:exactly |only |all )?\d+\s+(?:records?|items?|features?|rows?|matches?|occurrences?)\b|"
        r"\b(?:wrong|missing|incorrect|fewer|too many)\s+(?:number of )?(?:records?|rows?|items?)\b",
        re.I,
    ),
)
_FORMAT = Limit(
    "Output formatting",
    "The check strips whitespace before comparing the captured text. It cannot tell whether the final newline, indentation or surrounding spaces changed.",
    "Is the error text missing from Result.output, or is the text present with different spacing or line endings?",
    re.compile(
        r"\b(?:new[ -]?lines?|line[ -]?(?:breaks?|endings?|terminators?|feeds?)|carriage returns?|"
        r"white[ -]?space|CRLF|LF|indentation|trailing (?:spaces?|tabs?|blanks?|characters?)|"
        r"leading (?:spaces?|tabs?|blanks?)|empty lines?|blank lines?|trims?|trimmed|"
        r"endswith|lstrip|rstrip|output_bytes|byte[ -]for[ -]byte|extra spaces?)\b|"
        r"\\[nrt](?=[\s'\"`.]|$)|\b(?:end|nl)\s*=\s*(?:''|\"\"|False)",
        re.I,
    ),
)
_CALLS = Limit(
    "Conversion count",
    "The test records the parameter source inside convert() and the callback. It does not count how many times the converter runs.",
    "Does get_parameter_source return the wrong source inside convert(), or is the issue how many times conversion runs?",
    re.compile(
        r"\b(?:call_count|assert_called_once\w*|call_args_list|conversion_count|"
        r"(?:convert(?:er|ing|ed|s)?|conversion|call(?:s|ed|ing)?|invokes?|invoked|invocations?|executed|runs?)\b"
        r"(?:(?![!?;\n]|\.\s).){0,44}\b(?:twice|thrice|again|(?:more than|at (?:most|least)) once|"
        r"(?:[2-9]\d*|two|three|four|multiple|several|many|too many) times|per (?:call|value|option)|"
        r"second time|(?:call|invocation) count|more than one|repeatedly)|"
        r"(?:how (?:often|many times)|how many|double|duplicate[sd]?|extra|second|redundant|"
        r"another|repeated|unnecessary|multiple|two|three|number of|count(?:ing)? (?:the )?)"
        r"[\s_-]+(?:\w{1,18}[\s_.-]+){0,3}(?:calls?|conversions?|convert(?:ers?)?|invocations?|passes|executions?)|"
        r"(?:call|conversion|invocation) count|re[ -]?(?:convert(?:s|ed)?|ent(?:er|ry))|"
        r"(?:never|not) (?:called|invoked)|only (?:called |invoked )?once)\b",
        re.I,
    ),
)
_REPRESENTATION = Limit(
    "Source representation",
    "The test checks the name of the parameter source. It cannot check how the enum is formatted or serialized.",
    "Is the parameter source itself wrong inside convert(), or is only its printed or serialized form different?",
    re.compile(
        r"\b(?:(?:repr|str|format|int)\s*\(\s*(?:(?:ctx|context)\.)?(?:get_parameter_source|source|src|origin|parameter_source)\b|"
        r"(?:serializ\w*|serialis\w*|representation|render\w*|formatting|stringific\w*|numeric|enum value|enum name)\b"
        r".{0,45}\b(?:origin|source|ParameterSource|enum|value|name)|"
        r"(?:source|ParameterSource|enum)\b.{0,50}\b(?:prints?|renders?|as a string|numeric|formatting|serializ\w*)|"
        r"prints? (?:a |the )?(?:number|integer)|(?:json|pickle)\.dumps?)\b",
        re.I,
    ),
)
_SIDE_EFFECT = Limit(
    "Context mutation",
    "The test compares only source names. It cannot detect a change to the surrounding Click context.",
    "Is the parameter source wrong during conversion, or does reading it change other context state?",
    re.compile(
        r"\b(?:(?:ctx|context)\.(?:params|obj|meta)\b.{0,45}\b(?:mutat\w*|chang\w*|modif\w*|overwrit\w*|reset\w*|empt\w*)|"
        r"(?:mutat\w*|chang\w*|modif\w*|overwrit\w*|reset\w*|clear\w*|leave\w*|affect\w*)\b.{0,34}"
        r"\b(?:(?:ctx|context)\.(?:params|obj|meta)|(?:context|state) (?:untouched|unchanged)|context state)|"
        r"side effects?)\b",
        re.I,
    ),
)

_OPTION_CALLBACK = Limit(
    "Option callback",
    "The test observes conversion and the command callback. The separate option callback runs between them and is never inspected.",
    "Is get_parameter_source wrong inside the converter, or specifically inside an option or parameter callback?",
    re.compile(
        r"\b(?:(?:option|parameter|param)(?:['’]s)?\s+(?:own )?callback|"
        r"callback (?:of|on|for|attached to) (?:the |my |an? )?(?:option|parameter|click\.option)|"
        r"(?:before|prior to) (?:entering |running )?(?:the )?command callback)\b|\bcallback\s*=",
        re.I,
    ),
)
_DEFAULT_CALLBACK = Limit(
    "Default in callback",
    "The check reads the source of the default during conversion. The callback control runs only with an explicit option.",
    "Does the default source go missing inside convert(), or only later in the command callback?",
    re.compile(
        r"\b(?:callback\b[^\n;.!?]{0,65}\b(?:None|wrong|absent|missing|lost|incorrect|unknown|unavailable)|"
        r"(?:None|wrong|absent|missing|lost|incorrect|unknown|unavailable)\b[^\n;.!?]{0,55}\b(?:in|inside|by|during|from) (?:the )?(?:command )?callback)\b",
        re.I,
    ),
)
_DEFAULT_USED = re.compile(
    r"\b(?:omitted|no arguments|without (?:any )?(?:arguments|options)|(?:the |my |that |a )?default(?:ed)?|left (?:it|out)|leave .{0,18}out)\b",
    re.I,
)

_LOOKUP = Limit(
    "Key lookup",
    "The check builds one dictionary and reads its values. It cannot check whether separately parsed paths retrieve the same entries.",
    "Does building the dictionary fail, or does the failure first appear when looking up a key from another parse?",
    re.compile(
        r"\b(?:(?:look(?:s|ed|ing)?[ -]?up(?!\s*(?:=|table\b|dict\b|\$\.))|retriev\w*|reus\w*|keyerror|get\()\b.{0,70}"
        r"(?:keys?|path|full_path|match|pars\w*)|(?:second|another|independent|fresh|different|separate|new)"
        r"[ -]+(?:parse\w*|(?:full_)?paths?|match(?:es)?|expression|query)|"
        r"(?:parse[ds]?|find|run) (?:it )?(?:twice|again)|re-?pars\w+|(?:in|across) (?:two|different) (?:parses|runs))\b",
        re.I,
    ),
)
_STATEFUL = Limit(
    "Reuse across calls",
    "Each check parses a new path and makes one call. It cannot observe a later call on that same expression.",
    "Does this happen with a newly parsed path, or only after another call on the same path?",
    re.compile(
        r"\b(?:(?:reus\w*|same|freshly parsed|previously used)\s+(?:the |that |a |one )?"
        r"(?:(?:parsed|compiled|same|expression|path) )?(?:path|selector|expression|parser|instance|object)|"
        r"reus\w*\b.{0,40}\b(?:across|between|for both|multiple|again)|"
        r"(?:first|previous|earlier|second|subsequent|prior|next) (?:call|invocation|operation|update|filter)\b.{0,46}"
        r"\b(?:affect\w*|chang\w*|fail\w*|depends?|return\w*|matter\w*|break\w*)|"
        r"(?:state|changes?) (?:leaks?|persists?|carries over)|(?:between|across) (?:multiple |these |two )?calls)\b",
        re.I,
    ),
)
_IDENTITY = Limit(
    "Object identity",
    "The check compares returned contents. It does not inspect the original object after the call or check whether the same object was returned.",
    "Are the returned values wrong, or is the problem that an object was copied or changed in place?",
    re.compile(
        r"\b(?:(?:object|reference) identity|identity check|same (?:object|instance|reference)|"
        r"(?:different|new) (?:object|instance|reference)|(?:a |shallow |deep )copy|assertIs(?:Not)?|"
        r"in[ -]place|mutat\w* (?:my |the )?(?:source|input|original)|original (?:list|input|object) (?:is |was )?(?:changed|modified|mutated)|"
        r"(?:result|out|returned|actual) is (?:not )?(?:data|obj|original|input|items|source)|id\(\w+\)\s*[!=]=\s*id\()",
        re.I,
    ),
)
_PERFORMANCE = Limit(
    "Performance",
    "These assertions check the output. They cannot measure throughput, latency or memory use.",
    "Is the result itself incorrect, or is the problem how long the operation takes or how much memory it uses?",
    re.compile(
        r"\b(?:too slow|slow(?:er|down)|(?<!-)(?:speed|throughput|performance|latency)|takes? [\w .]{0,32}(?:as long|seconds|minutes)|"
        r"(?:slow|time|memory|performance) regression|memory usage|time complexity|profiling)\b",
        re.I,
    ),
)
_LIMITS = {
    "click-exit-stderr": (_CONTENTS, _FORMAT),
    "click-parameter-source": (_CALLS, _REPRESENTATION, _SIDE_EFFECT, _OPTION_CALLBACK, _DEFAULT_CALLBACK),
    "jsonpath-full-path": (_LOOKUP,),
    "jsonpath-nonmapping": (_IDENTITY, _STATEFUL),
}

# Distinguish incidental wording from the failure. In particular, a string
# literal ending in \n is perfectly compatible with missing *all* the text.
_MISSING_ALL = re.compile(
    r"\b(?:no (?:captured )?(?:output|text|message)|(?:entire|whole) (?:output|message|line|text)|"
    r"nothing (?:appears|is captured|comes|in|at all)|(?:output|result|capture|it|stream)[`*]* (?:is |was |comes back |stays |remains )?empty|"
    r"empty (?:string|output)|not (?:a )?single (?:byte|character)|no stderr (?:text|output|at all))\b|"
    r"(?:\.output\s*==|(?:got|gets?|received|returns?|produces?)\s+)[\s`]*(?:\"\"|'')",
    re.I,
)
_EXPECTED_CONTROL = re.compile(
    r"\b(?:not (?:concerned |worried )?about|not (?:asking|complaining) about|"
    r"ignore|regardless of|independent of|unrelated to|do(?:n't| not) care about|isn.t about)\b",
    re.I,
)
_COUNT_CONTROL = re.compile(
    r"\b(?:I|we) (?:ran|run|invoke[d]?|call(?:ed)?|executed|tried) (?:the |my )?"
    r"(?:cli|tool|command|test|example|script|program|runner|suite)\b|"
    r"\b(?:each|both) (?:invocations?|times|runs|calls)|"
    r"\b(?:once|twice) (?:as expected|by design|correctly)\b",
    re.I,
)
_COMPETING_TYPES = re.compile(
    r"\b(?:infer(?:s|red|ring|ence)?|implicit(?:ly)?|leaves? (?:the )?type (?:off|out)|no explicit type|untyped)\b",
    re.I,
)
_MISSING_INPUT = re.compile(
    r"\b(?:los[te]|missing|unavailable|not saved|discarded|unsure|unknown|unrecorded|either|which|unclear)\b",
    re.I,
)


def _property_gap(primary: str, probe: str) -> Reservation | None:
    if probe == "click-typed-flag" and re.search(r"\btype\s*=\s*(?:click\.)?bool\b", primary, re.I):
        if (other := _COMPETING_TYPES.search(primary)) and _MISSING_INPUT.search(primary):
            return Reservation(
                "Competing declarations",
                "Click can infer the type or use an explicit boolean type. The report gives both possibilities for the failing invocation.",
                "Did the failing command declare a boolean type explicitly, or was the type inferred?",
                preflight._excerpt(primary, other),
            )
    for limit in _LIMITS.get(probe, ()):
        if issue := _check_limit(primary, limit):
            return issue
    return _check_limit(primary, _PERFORMANCE)


def _check_limit(primary: str, limit: Limit) -> Reservation | None:
    if limit is _DEFAULT_CALLBACK and not _DEFAULT_USED.search(primary):
        return None
    missing_all = limit is _FORMAT and _MISSING_ALL.search(primary)
    for match in limit.cue.finditer(primary):
        before = primary[max(0, match.start() - 70) : match.start()]
        after = primary[match.end() : match.end() + 55]
        previous = re.split(r"[;!?\n]|\.\s|, (?:but|however) ", before, flags=re.I)[-1]
        following = re.split(r"[;!?\n]|\.\s|, (?:but|however) ", after, flags=re.I)[0]
        if _EXPECTED_CONTROL.search(previous) or re.match(
            r"\s+(?:(?:is|was|are|were) )?(?:fine|correct|intact|preserved|unchanged|irrelevant|not (?:the |an? )?(?:issue|problem))\b",
            following,
            re.I,
        ):
            continue
        if (
            limit is _FORMAT
            and match[0].lower() in {"trim", "trims", "trimmed"}
            and re.match(
                r"\s+(?:(?:our|the|my|this|a|failing|minimal|original)\s+){0,4}(?:test|repro|example|script|snippet|code)\b",
                following,
                re.I,
            )
        ):
            continue
        if (
            limit is _FORMAT
            and match[0].startswith("\\")
            and re.search(
                r"\b(?:body|input|payload|source|data|content)\s*=\s*[^;]*$",
                previous,
                re.I,
            )
        ):
            continue
        if missing_all:
            if re.search(
                r"\b(?:after|despite|even after)\s+(?:stripping|removing|trimming)\s+(?:the )?$",
                previous,
                re.I,
            ):
                continue
            # A quoted expected string alone is not a formatting complaint.
            if match[0].startswith("\\") or re.search(
                r"\b(?:even|including|with|and|not just)\s+(?:the |its )?(?:trailing |final )?$",
                previous,
                re.I,
            ):
                continue
        if limit is _CALLS and _COUNT_CONTROL.search(previous + match[0] + following):
            continue
        return Reservation(limit.name, limit.reason, limit.question, preflight._excerpt(primary, match))
    return None


def _gap(primary: str, probe: str, attribution: Attribution) -> Reservation | None:
    # A precise release cannot make an unrelated assertion relevant. Ask
    # about the observation first if both the test and version are in doubt.
    if scope := _property_gap(primary, probe):
        return scope
    if attribution.gap:
        return attribution.gap
    if attribution.status == "ambiguous":
        return Reservation(
            "Unattributed release",
            "More than one release could have produced the failure. The package name alone cannot identify the failing run.",
            "Which exact package version produced this failure? Please pair the error with the version from that same run.",
            attribution.excerpt or "",
        )
    return None


def review_gap(primary: str, probe: str) -> Reservation | None:
    """Apply the same limits to a reviewer of a manually selected recipe."""
    return _gap(primary, probe, attribute(primary, find_probe(probe)["package"], None))


_STRING_KEY = re.compile(
    r"\bindex(?:ing|ed|es)? (?:the |that |a |my |this )?(?:(?:list|array|it) )?(?:by|with|using) (?:a |the )?(?:field )?(?:string|str)\b|"
    r"\b(?:list |array )?(?:indices|indexes) must be integers(?: or slices)?,? not (?:a )?(?:str|string)\b",
    re.I,
)
_STRING_INPUT = re.compile(
    r"\b(?:str|strings?|plain text)\b|[.](?:update\(\s*|filter\([^)\n]{1,140},\s*)['\"]",
    re.I,
)


def _input_roles(primary: str, result: dict) -> dict:
    """List indexing by a string is one input, not two different calls."""
    if result["probe_id"] != "jsonpath-nonmapping" or result["params"].get("inputs") != "both":
        return result
    container = re.search(r"\b(?:list|array)s?\b", primary, re.I)
    stripped, count = _STRING_KEY.subn(" ", primary)
    if not (container and count) or _STRING_INPUT.search(stripped):
        return result
    return dict(
        result,
        params={**result["params"], "inputs": "list"},
        parameter_sources={**result["parameter_sources"], "inputs": container[0]},
        defaults_used=[key for key in result["defaults_used"] if key != "inputs"],
        signals=[*result["signals"], {"name": "Input evidence", "value": "The string is the list index"}],
    )


def checked(text: str, primary: str, proposal: dict) -> dict:
    result = preflight.check_inputs(text, proposal)
    if result["status"] != "ready":
        return result
    result = _input_roles(primary, result)
    probe = result["probe_id"]
    version = attribute(primary, find_probe(probe)["package"], result["reported_version"])
    gap = _gap(primary, probe, version)
    if not gap:
        if version.version == result["reported_version"]:
            return result
        return dict(
            result,
            reported_version=version.version,
            reported_version_source=version.excerpt,
            signals=[
                *result["signals"],
                {"name": "Release evidence", "value": version.version or "No affected release"},
            ],
        )
    held = dict(
        result,
        status="clarify",
        probe_id=None,
        params={},
        parameter_sources={},
        defaults_used=[],
        reported_version=version.version,
        reported_version_source=version.excerpt if version.version else None,
        explanation=gap.reason,
        question=gap.question,
        evidence=[gap.excerpt],
        signals=[{"name": "Scope check", "value": gap.finding}],
    )
    if "claim" in held:
        held["claim"] = dict(
            result["claim"], finding=gap.finding, question=gap.question, excerpt=gap.excerpt
        )
    return held
