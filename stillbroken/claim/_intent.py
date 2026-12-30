"""Identify an observable in the complaint, separate from setup and comparisons."""

from __future__ import annotations

import re

from ..planner._extract import NeedsDetail, OutOfScope
from ._contracts import CONTRACTS

# A literal call alone is a setup. Each candidate still needs a symptom or
# request involving the value the runner actually observes.
_WITNESS = {
    "click-typed-flag": (
        r"\b(?:false|true|enable\w*|disable\w*|on|off|stays|stuck|bool(?:ean)?|wrong value)\b"
    ),
    "click-optional-value": (
        r"\b(?:bare|alone|just --[\w-]+|by itself|standalone|on its own|no (?:argument|value)|"
        r"without (?:an? |the )?(?:explicit )?(?:argument|value)|"
        r"(?:requires?|missing|asks? for|needs?) (?:an? )?(?:argument|value)|"
        r"missingparameter|(?:argument|value) (?:is )?required|only (?:the )?--[\w-]+)\b"
    ),
    "click-exit-stderr": (
        r"\b(?:CliRunner|invoke|Result\.output|[\w_]+\.output|combined (?:stream|output)|"
        r"(?:captur\w*|runner|test) (?:error )?(?:stream|output)|captur(?:e|ed|ing))\b"
    ),
    "click-parameter-source": (r"\b(?:convert(?:s|er|ed|ing)?|conversion|paramtype)\b"),
    "click-float-clamp": (
        r"\b(?:type|int|integers?|floats?|clipp\w*|cast\w*|isinstance|is_integer)\b|"
        r"\b(?:return\w*|get|got|yields?|outputs?)\s*(?:me\s+)?-?\d+"
    ),
    "jsonpath-nonmapping": (
        r"TypeError|unchanged|untouched|skip|ignore|leave|no.op|mutat|(?:update|filter)\s*\(|"
        r"\b(?:crash|fail|rais|throw|error|delet|remov|break|modif)\w*\b"
    ),
    "jsonpath-negative-index": (
        r"\b(?:returns?|match(?:es)?|result|indexerror|raises?|throws?|crash\w*|"
        r"errors?|fail\w*|empty|out (?:of )?(?:bounds|range)|before the (?:first|start)|"
        r"break\w*|wrong|expect\w*|nothing|instead|exception)\b|=="
    ),
    "jsonpath-full-path": (r"hash|\b(?:dictionary|dict|keys?|keyed|mapping)\b|\.full_path\s*:"),
    "pydash-sample-size": (
        r"\b(?:len|length|counts?|how many|too (?:few|many)|number of|empty|"
        r"indexerror|valueerror|typeerror|wrong (?:size|number)|fewer|more than|"
        r"no (?:items|values|samples)|\w+[- ](?:items?|entries|elements?|samples?|rows?))\b|"
        r"(?:==|expect\w*|requested|return\w*)\s*\[\s*\]|"
        r"\b(?:expect\w*|request\w*|return\w*|gives?|gets?|got|draws?|picked|picks?)\s+"
        r"(?:exactly |just |only )?(?:zero|one|none|\d+)\b"
    ),
    "pydash-range-index": (
        r"\b(?:returns?|should|fail\w*|throws?|raises?|errors?|[a-z]+error|"
        r"exception|crash\w*|wrong|expect\w*|nothing|instead|miss\w*|compare|"
        r"finds?|found|result|break\w*|gives?|inconsistent|disagree\w*|matches?)\b|==|!=|->"
    ),
}
assert _WITNESS.keys() == CONTRACTS.keys()

# Only remove stand-alone disclaimers. Never erase an embedded negation such
# as "doesn't pass --quiet" or the primary symptom "no output was captured".
_DISCLAIMER = re.compile(
    r"^(?:i (?:do(?:n.t| not) care about|am not (?:trying|asking))|i.m not (?:trying|asking)|"
    r"this (?:isn.t about|is not (?:about|an? ))|"
    r"(?:(?:there (?:is|are) )?no|without) (?:environment (?:variables?|values?)|envvars?|"
    r"prompts?|aliases|paired flags?|open (?:bounds?|endpoints?)|nested (?:objects?|paths?)|"
    r"wildcards?|custom predicates?|seeds?|sorting|callbacks?)\b|"
    r"(?:i.m )?not sure (?:why|what changed)|--help (?:looks|displays|works).{0,24}\bfine\b)",
    re.I,
)
_DECLARATION = re.compile(r"\boption\s*\([^)]{1,620}\)", re.I)


def relevant(text: str) -> str:
    pieces = re.split(r"(?<=[.!?;])\s+|\n", text)
    cleaned = [s for s in pieces if not _DISCLAIMER.match(s.strip())]
    return "\n".join(cleaned) if cleaned and len(cleaned) != len(pieces) else text


def require_observable(probe: str, text: str) -> None:
    if re.search(
        r"\b(?:memory (?:leak|usage|use)|performance (?:problem|regression)|time complexity|"
        r"slower|speedup|throughput|latency|profiling|benchmarks?|"
        r"(?:consumes?|uses?|takes?) (?:about |over )?[\d.]+\s*(?:[gmk]i?b|[mun]?s|seconds?))\b",
        text,
        re.I,
    ):
        raise OutOfScope("This test checks functional behavior. It does not measure resource use.")
    if probe in ("click-typed-flag", "click-optional-value"):
        rest = _DECLARATION.sub("", text)
        if re.search(
            r"\b(?:never|don.t|didn.t|do not|without|did not)\s+(?:pass\w*|supply\w*|provid\w*)\s+--\w|"
            r"(?:pass(?:ing)?|with|supply\w*)\s+-[a-z]\b|--[\w-]+\s+(?:twice|multiple times)|"
            r"--[\w-]+=|(?:explicit|empty string) argument (?:fails?|raises?)",
            rest,
            re.I,
        ):
            raise OutOfScope("The failing invocation is different from a single bare long option.")
        if (
            probe == "click-optional-value"
            and _DECLARATION.search(text)
            and not re.search(
                r"\bis_flag\s*=\s*False",
                text,
                re.I,
            )
        ):
            raise NeedsDetail("The declaration does not explicitly set is_flag=False.")
    elif probe == "pydash-sample-size":
        rest = text
        if re.search(
            r"\b(?:right|correct|expected) (?:number|length|size|count)\b|"
            r"\b(?:count|length|size|that.s|that is) (?:is |was |looks )?(?:right|correct)\b",
            text,
            re.I,
        ) and re.search(r"\?|but\b|however\b|yet\b|instead\b", text, re.I):
            raise NeedsDetail("The length appears to be correct. The test only measures length.")
    elif probe == "click-float-clamp":
        rest = re.sub(r"\bFloatRange\s*\([^)]{0,180}\)", "", text, flags=re.I)
    else:
        rest = text
    if not re.search(_WITNESS[probe], rest, re.I):
        raise NeedsDetail("The report gives a setup without identifying the behavior this test measures.")
