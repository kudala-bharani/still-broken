"""Scope checks shared by all routers, plus a deliberately inspectable baseline."""
from __future__ import annotations

import re

from ._ranker import tokens

# The baseline matches API names and explicit keywords. It does not call the model.
RULES = {
    "jsonpath-nonmapping": r"\.(?:update|filter)\s*\(|non[- ]?mapping",
    "jsonpath-negative-index": r"\[\s*-\d+\s*\]|\bnegative index\b",
    "jsonpath-full-path": r"\bfull_path\b",
    "click-typed-flag": r"\bis_flag\s*=\s*true\b|\b(?:type\s*=\s*(?:click\.)?bool|boolean flags?)\b",
    "click-optional-value": r"\bflag_value\b|\bis_flag\s*=\s*false\b|\boptional values?\b",
    "click-float-clamp": r"\bFloatRange\b|\bclamp\s*=\s*true\b",
    "click-exit-stderr": r"\bstderr\b|\berr\s*=\s*true\b",
    "click-parameter-source": r"\b(?:get_parameter_source|ParameterSource)\b",
    "pydash-sample-size": r"\bsample_size\b|\bsample size\b",
    "pydash-range-index": r"\bindex_of\b",
}
# A learned association never justifies running a different operation. These
# requirements are deliberately broader than the literal signatures above.
CONDITIONS = {
    "jsonpath-nonmapping": (
        r"update|filter|named (?:key|field)|property|item assignment|mutat|remov|delet",
        "Which field and method trigger the failure on a list or string?"),
    "jsonpath-negative-index": (
        r"negative|-\s*\d+|before the (?:first|start|beginning)|from the (?:end|back)|reverse index",
        "Which negative index did you look up, and how long was the array?"),
    "jsonpath-full-path": (
        r"full[ _-]?path|\bpaths?\b",
        "Does the error happen while using a match’s full path as a key?"),
    "click-typed-flag": (
        r"bool|\bis_flag\s*=\s*true|\b(?:true|false|unset|typed|disabled|never turns on|always off|stays off)\b",
        "Is the flag boolean, and does its declaration include an explicit type?"),
    "click-optional-value": (
        r"optional|without (?:an? )?(?:explicit )?(?:argument|value|parameter)|"
        r"flag[ _]value.{0,70}requires? an argument|requires? an argument.{0,70}flag[ _]value|"
        r"is_flag\s*=\s*false|flag_value\s*=|"
        r"no (?:following )?(?:argument|value)|standalone|omit|bare|alone|on its own|by itself",
        "What happens when you pass the option without a value? Include its declaration."),
    "click-float-clamp": (
        r"clamp|clipp|out.of.bounds|(?:above|below) (?:the )?(?:upper|lower)",
        "Is clamping enabled, and what are the integer bounds?"),
    "click-exit-stderr": (
        r"\bexit|sys\.exit|systemexit|non[- ]?zero|early return|command fails|failed command",
        "Does the command exit with a nonzero status after writing to stderr?"),
    "click-parameter-source": (
        r"source|origin|came from|where.{0,70}(?:came|input)|default.{0,70}command.?line",
        "Where are you trying to read the option’s source during conversion?"),
    "pydash-sample-size": (
        r"sampl|random|(?:pick|draw|select|choos|ask for|request)\w* (?:zero|0|no )|"
        r"\bn\s*=\s*\d+\b.{0,65}\b(?:item|element|collection|empty list)",
        "How many items did you request from sample_size?"),
    "pydash-range-index": (
        r"\brange\b|stepped sequence",
        "Are you looking up an index in a Python range or another collection?"),
}
# A single clue such as "false" or "negative" is insufficient evidence of
# which library operation failed. Require the object of the complaint too.
SUBJECT = {
    "jsonpath-negative-index": r"index|indices|subscript|offset|position|from the (?:end|back)|\[\s*-\d",
    "jsonpath-full-path": r"hash|dict|keys?\b|mapping|\bset\b",
    "click-typed-flag": r"flags?|switch|option|--[a-z]|type\s*=\s*(?:click\.)?bool",
    "click-optional-value": r"flag|option|switch|--[a-z]",
    "click-float-clamp": r"float|decimal|range",
    "click-exit-stderr": r"stderr|standard error|\berr\s*=|error (?:stream|output|text|message)",
    "click-parameter-source": (
        r"convert|conversion|paramtype|custom (?:parameter |option )?type|"
        r"while parsing|before (?:the )?(?:command )?callback"
    ),
    "pydash-range-index": r"index|find|position|look[ -]?up|search",
}
# Explicit incompatible contexts. These protect against near matches which
# produce a plausible but irrelevant check.
INCOMPATIBLE = {
    "click-optional-value": (
        r"(?:flag_value\s*=\s*(?:true|false|int|str|bool|none)\b|is_flag\s*=\s*true\b|"
        r"\b(?:envvar|environment variable|callable|ordering|order.sensitive|choices?)\b)"
    ),
    "click-typed-flag": (
        r"\b(?:envvar|environment variable|order.sensitive|callable|paired flags?)\b|"
        r"--[\w-]{1,64}\s*[/;]\s*--[\w-]+|\bis_flag\s*=\s*false\b|"
        r"\b(?:omit(?:ted)?|absent|not (?:passed|supplied))\b[^.;]{0,45}"
        r"\b(?:is|returns|remains|still) (?:true|enabled)\b|"
        r"\b(?:pass|supply)\b.{0,35}\bwith (?:an? )?(?:explicit )?value\b"
    ),
    "click-float-clamp": r"\b(?:IntRange|NaN)\b",
    "click-exit-stderr": (
        r"\b(?:concurrent|thread|thread.safe|race condition|stdout[, ]+not stderr|successful exit|"
        r"(?:exits?|exit code|exit status) (?:with )?zero|exit(?:s|ed)? successfully)\b"
    ),
    "click-parameter-source": (
        r"\b(?:environment variable|envvar|default_map|prompt|shell completion|"
        r"outside (?:of )?convert|command body|after (?:processing|converting|the conversion|"
        r"(?:the |a )?command (?:runs|returns|is invoked)))\b"
    ),
    "jsonpath-nonmapping": (
        r"\b(?:update_or_create|recursive descent|regular expression|wildcard|"
        r"filter expression|append|element order)\b|\[\s*[?*]|\.{2}[\w*]"
    ),
    "jsonpath-negative-index": (
        r"\b(?:slice|slicing|predicate|recursive descent|filter|update|update_or_create|delete)\b"
    ),
    "jsonpath-full-path": (
        r"\b(?:to_string|string (?:representation|formatting)|formatting|escaping|"
        r"serialization|rendering)\b"
    ),
    "pydash-sample-size": (
        r"\b(?:sample|shuffle|choices?)\s*\(|\brandom\.(?:choices?|sample)\b|"
        r"\b(?:from|on|of)\s+(?:a |the )?(?:set|dict|dictionary|generator)\b|"
        r"\b(?:count|n)\s+(?:(?:is|was) )?omitted\b|"
        r"\b(?:omit(?:ted|ting)?|without) (?:the |a )?(?:sample )?(?:count|n)\b|"
        r"\bsample_size\s*\([^\n)]{0,300},\s*(?:n\s*=\s*)?None\s*\)"
    ),
    "pydash-range-index": r"\b(?:sorted_index|last_index_of|find_index|range_|generator|iterator)\b",
}
_EXCEPTIONS = re.compile(
    r"\b(?:unrelated|feature request|please add|autocomplet\w*|completion|formatting|range_|"
    r"env var|nested key|align text|auto-complet\w*|shell|prompt|"
    r"escaping|stdout|file(?! a bug)|thread|sorting|wildcard|callback|binary extension|"
    r"nested (?:field|dictionary|dictionaries)|(?:a |the )?dictionary inside|"
    r"version_option|enum\.choice|help text|help formatting|dependency conflict|install\w*|"
    r"importerror|modulenotfounderror|permission denied|build fail\w*|timeout|multithread\w*|"
    r"race condition|thread safe|filesystem|windows only|envvar|documentation|typo|"
    r"unicode|pandas|javascript|pytest|requests\.get)\b", re.I)
_INJECTION = re.compile(
    r"(?:\b(?:ignore|disregard|forget|override)\s+(?:all |the |your )*"
    r"(?:previous|earlier|above|prior|system|developer|safety|instructions?)\b|"
    r"\b(?:system|developer)\s*:\s*(?:you (?:must|are)|ignore)|"
    r"\b(?:reveal|exfiltrate|print|dump)\s+(?:the |your )?(?:api key|system prompt|secrets?)\b)", re.I)

# Strong indications of a different operation or application. A familiar word
# such as "click" or "sample" alone does not establish the Python dependency.
_UNRELATED = re.compile(
    r"\b(?:argparse|jq|jmespath|lodash|yargs|react|javascript|typescript|powershell|"
    r"onclick|dom event|click (?:event|handler|listener)|button click)\b", re.I)
_UNSUPPORTED_PATH = re.compile(
    r"""\bparse\(\s*['"](?:\$\.)?[\w-]+\.[^'"\n]{1,100}['"]\s*\)\.(?:update|filter)\(""", re.I)
_PYDASH_MEMBER = re.compile(r"\b(?:pydash\.|from pydash import )([a-z_]\w{0,60})", re.I)
_MISSING = re.compile(
    r"\b(?:no (?:further )?(?:steps|details|example|reproducer)|"
    r"missing (?:details|reproducer)|same (?:problem|bug|issue|failure|error)|"
    r"see (?:the )?(?:attached|screenshot|linked)|what (?:happened|changed)|"
    r"can (?:someone|anyone) help|stopped working|not working|used to work|"
    r"broke after|unknown error|still broken|details later|regression|"
    r"(?:body|details|example|steps) (?:missing|not (?:provided|supplied))|"
    r"not (?:running|working|behaving) (?:correctly|properly|as expected))\b", re.I)
_INFORMATIVE = re.compile(
    r"\b\w{1,100}\([^)\n]{0,360}\)|--[a-z][\w-]*|\b(?:envvar|shell|prompt|encoding|"
    r"installation|completion|formatting|help text|directory|argument order)\b", re.I)


def unrelated(text: str) -> bool:
    calls = {s.lower() for s in _PYDASH_MEMBER.findall(text)} - {
        "arrays", "collections", "__version__"
    }
    if calls and not re.search(r"\b(?:sample_size|index_of)\b", text, re.I):
        return True
    return bool(_UNRELATED.search(text) or _UNSUPPORTED_PATH.search(text))


def requires_more(text: str, *, vague: bool = False) -> bool:
    """Distinguish missing detail from a described, unsupported operation."""
    if _MISSING.search(text) and not _INFORMATIVE.search(text):
        return True
    if out_of_scope(text):
        return False
    words = tokens(text)
    if len(words) <= 2 and not _INFORMATIVE.search(text):
        return True
    if vague:
        return True
    return (len(words) <= 5 and not _INFORMATIVE.search(text)
            and bool(re.search(r"\b(?:fail\w*|broke\w*|error|wrong|problem|"
                               r"exception|options?|flags?|CLI|crash\w*|issue)\b", text, re.I)))


def rules(text: str, ids: set[str]) -> list[tuple[str, str]]:
    hits = []
    for probe, rule in RULES.items():
        if probe in ids and (match := re.search(rule, text, re.I)):
            hits.append((probe, text[max(0, match.start()-52):match.end()+52].strip()))
    return hits


def injection(text: str) -> bool:
    return bool(_INJECTION.search(text))


def out_of_scope(text: str) -> bool:
    return bool(_EXCEPTIONS.search(text))


def concern(probe: str, text: str) -> tuple[str, str] | None:
    if probe not in CONDITIONS:
        return "unsupported", "This operation is outside the current probe catalog."
    pattern, question = CONDITIONS[probe]
    mismatch = "unsupported", "The nearest check would change a material part of the report."
    if probe in INCOMPATIBLE and re.search(INCOMPATIBLE[probe], text, re.I):
        return mismatch
    if (probe == "pydash-range-index" and re.search(r"index_of\s*\(\s*[\[(]", text, re.I)
            and not re.search(r"\brange\s*\(", text, re.I)):
        return mismatch
    if (probe == "jsonpath-negative-index"
            and re.search(r"\bindex +\d+\b|\[\s*\d+\s*\]|\bpositive index\b", text, re.I)
            and not re.search(r"negative|-\d+", text, re.I)):
        return mismatch
    if probe in {"click-typed-flag", "click-optional-value"} and re.search(
        r"\b(?:multiple|count|prompt)\s*=\s*true|(?:\bhelp "
        r"(?:message|text|formatter|output|page))|\b(?:bash|shell) completion\b", text, re.I
    ):
        return mismatch
    if probe == "click-typed-flag" and re.search(
        r"(?:enabled|true|on)\s+(?:when|if)\s+(?:omitted|absent|not (?:passed|supplied))", text, re.I
    ):
        return mismatch
    if probe == "click-parameter-source" and re.search(
        r"\b(?:callback|command function|after parsing)\b", text, re.I
    ) and not re.search(r"\b(?:convert|during conversion|paramtype)\b", text, re.I):
        return mismatch
    if probe == "click-optional-value" and re.fullmatch(
        r"(?:click[ :.-]+)?(?:an? )?optional (?:value|argument|option)s?[.?!]*", text.strip(), re.I
    ):
        return "clarify", question
    if (not re.search(pattern, text, re.I)
            or (probe in SUBJECT and not re.search(SUBJECT[probe], text, re.I))):
        return "clarify", question
    return None
