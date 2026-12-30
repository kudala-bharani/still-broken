"""Human-readable measurement contracts and hard mismatches for Claim check.

The learned reviewer can ask a question. Only explicit incompatible inputs
or an incompatible operation can rule out a test.
"""

from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Contract:
    measures: str
    excludes: str
    question: str
    mismatch: str


CONTRACTS = {
    "click-typed-flag": Contract(
        "Whether a supplied boolean flag with a false default prints True.",
        "Paired flags, prompts, aliases and defaults from the environment are outside this test.",
        "Which single switch did you pass? Include its declaration, default and explicit or inferred type.",
        r"\b(?:prompt\w*|confirmation|negated|dual|tri.state|toggle|counting|aliases|secondary flag|"
        r"envvar|default_map|multiple\s*=\s*True|default\s*=\s*(?:None|True|1)|"
        r"is_flag\s*=\s*(?:False|None)|flag_value|callback\s*=|required\s*=\s*True)\b|"
        r"--[\w-]+\s*/\s*--[\w-]+|--[\w-]+=(?:true|false)\b|"
        r"\b(?:explicitly )?defaults? (?:to |is )?(?:true|none|null|on)\b",
    ),
    "click-optional-value": Contract(
        "Whether a bare named option falls back to its integer or string flag value.",
        "The check uses fixed examples of that type. It cannot test token consumption or required options.",
        "What is the option declaration, including is_flag and flag_value, and what happens with the bare name?",
        r"\b(?:prompt\w*|variadic|subcommands?|envvar|multiple\s*=\s*true|required\s*=\s*true|"
        r"is_flag\s*=\s*true|flag_value\s*=\s*(?:true|false|None)|"
        r"default_map|last one wins|next token|(?<!no )(?<!without a )following (?:option|argument)|greedy|nargs)\b|"
        r"flag_value\s*=\s*(?:-?\d+\.\d+|[\[({])",
    ),
    "click-exit-stderr": Contract(
        "Whether text on stderr survives a nonzero exit in CliRunner’s combined output.",
        "The test does not inspect the separate stderr property, formatting or interleaving.",
        "Which nonzero exit status did you use, and is the error text missing from Result.output?",
        r"\b(?:stderr_bytes|result\.stdout|mix_stderr|"
        r"interleav\w*|out of order|duplicate[sd]?|twice|traceback formatting|"
        r"logging|logger\.|subprocess|no CliRunner|outside (?:of )?(?:the )?runner|"
        r"ANSI|isati?ty|escape sequences?|terminal emulator|"
        r"KeyboardInterrupt|BrokenPipeError|click\.(?:Abort|UsageError|ClickException)|"
        r"ctx\.(?:abort|exit)|os\._exit|flush timing|"
        r"exit(?:ed|s)? (?:with )?(?:code )?zero)\b|"
        r"\b(?:abort|sys\.exit)\(\s*\)|\b(?!sys\.)\w+\.stderr(?:_bytes)?\b"
        r"(?!\s+(?:(?:still|already) )?(?:contains|shows|includes|has|works)\b)",
    ),
    "click-parameter-source": Contract(
        "Whether the converter can distinguish a command-line value from a default.",
        "Environment variables, configuration maps, forwarding and nested commands are outside this test.",
        "Which named option is involved, and what source does get_parameter_source return inside convert()?",
        r"\b(?:env(?:ironment)?[_ -]?vars?|environment|default[_ -]?map|config(?:uration)? file|"
        r"prompts?|positional|subcommands?|parent context|multiple\s*=\s*True|"
        r"no (?:custom )?(?:converter|conversion)|(?:ctx|context)\.(?:invoke|forward)|"
        r"after (?:the )?(?:conversion|callback)|process_value|shell completion)\b",
    ),
    "click-float-clamp": Contract(
        "Whether crossing either closed integer bound returns the endpoint as a float.",
        "This test excludes open or one-sided ranges, decimal limits and non-finite values.",
        "What are the two integer limits? Is clamp enabled on a closed FloatRange?",
        r"\b(?:IntRange|nan|inf(?:inity)?|non.finite|(?:half[ -])?open (?:range|bound|interval|endpoint)\w*|"
        r"(?:min|max)_open\s*=\s*True|exclusive|one[ -]sided|unbounded|"
        r"clamp\s*=\s*(?:False|None)|(?:min|max)\s*=\s*None|without clamp\w*|"
        r"(?:no|only (?:an? )?) (?:lower|upper) (?:bound|limit)|decimal (?:bounds|endpoints))\b|"
        r"\bFloatRange\([^\n)]{0,120}\bNone\b|\b(?:min(?:imum)?|max(?:imum)?)\s*[:=]\s*-?\d+\.\d",
    ),
    "jsonpath-nonmapping": Contract(
        "Whether updating or filtering one literal field returns an unchanged list or string.",
        "Nested objects, selectors, custom predicates and changes to matching list elements are outside this test.",
        "Which literal field fails? Give the exact update or filter call and the list or string it receives.",
        r"\b(?:dicts|dictionaries|objects|nested fields?|nested (?:data|objects?|paths?)|in.place|"
        r"mutat(?:es?|ion) (?:the )?(?:input|original)|original (?:list|object|dictionary)|"
        r"(?:list|array) of (?:maps?|mappings?)|descendant|recursive|"
        r"wildcard|callable|update_or_create|filter expression|lambda\s+\w+\s*:\s*False|"
        r"(?:on|to|from) (?:an? )?(?:integer|number|float|tuple|null|boolean|None))\b|"
        r"\[\s*(?:[?*{]|\[)|\.\.|\bupdate\([^\n)]{1,100},\s*lambda\b|"
        r"\.(?:update|filter)\(\s*(?:None|True|False|\d+)\b",
    ),
    "jsonpath-negative-index": Contract(
        "Whether reading one negative position returns the right match or an empty result.",
        "Writes, slices, unions, dictionary keys and string indexing are outside this test.",
        "Which negative index did you read, and how many items were in the array?",
        r"\b(?:slic(?:e|es|ing)|union|delete|remove|filter|updat\w*|mutat\w*|writ\w*|"
        r"assignment|replace|negative step|nested arrays?|empty (?:array|list)|"
        r"(?:string|dictionary|object) (?:key|index)|indexing (?:a )?string)\b|"
        r"\[\s*-\d+\s*[:,]|\[\s*-\d+\s*\]\s*(?:\[|\.[a-z_*])|"
        r"\.(?:full_path|context|path)\b|\.find\(\s*[{('\x22]",
    ),
    "jsonpath-full-path": Contract(
        "Whether full_path objects from array wildcard matches work as dictionary keys.",
        "The test does not measure equality, serialization or hashes of the matched values.",
        "Which field follows the array wildcard, and are the full_path objects themselves the dictionary keys?",
        r"\b(?:__eq__|equality|pickle|serializ\w*|collision\w*|ordering|sort\w*|"
        r"pretty.print|render\w*|parent\b|context\b|same hash|stable hash|across (?:runs|processes)|"
        r"(?:repr|str)\(\s*[\w.]*full_path|hash\(\s*[\w.]+\.value|as strings?)\b|"
        r"\[\s*\?|\.\.|(?:\.full_path|\.path)\.(?:find|update|filter)\(|"
        r"\b\w+\.value\b\s+as (?:an? |the )?(?:dict(?:ionary)? )?key",
    ),
    "pydash-sample-size": Contract(
        "Whether the returned length equals the requested count, capped at the input size.",
        "The test cannot judge which elements were drawn, their ordering or their distribution.",
        "How long is the input list or tuple, how many items did you request, and how many came back?",
        r"\b(?:seed\w*|replacement|shuffle|mutation|mutates?|in.place|"
        r"original (?:list|order)|order (?:of|preserved)|input (?:is )?(?:changes|modified)|"
        r"generator|iterator|iterable|dictionary|dict|frozenset|"
        r"empty (?:input|collection)|weighted|weights|returns? (?:a )?(?:tuple|scalar))\b|"
        r"\bsample_size\(\s*(?:\{|range\(|None\b|['\x22]|\[\s*\])",
    ),
    "pydash-range-index": Contract(
        "Whether the first matching position in an ascending range agrees with a list.",
        "Descending or empty ranges, negative offsets and iterator consumption are outside this test.",
        "Please share the exact range, target integer and starting offset, if any.",
        r"\b(?:last_index_of|find_index|sorted_index|descending|decreasing|reversed?|"
        r"negative (?:step|offset|start index|from.index)|backwards?|generator|iterator|"
        r"empty range|range_|indexOf|sorted search|memory|time complexity)\b|"
        r"\bfrom_index\s*=\s*-\d|\bindex_of\(\s*(?:\[|[({]|['\x22])",
    ),
}

_MISSING = re.compile(
    r"\b(?:not (?:sure|certain|recorded|specified|given|included|provided|shown)|unsure|unknown|"
    r"unclear|forgot\w*|(?:do not|don.t|didn.t|no longer|can.t|cannot) (?:know|have|remember|recall)|"
    r"(?:omits?|missing|lost|lacks?) (?:whether|which|how many|the (?:actual )?"
    r"(?:declaration|field|call|input|arguments?|expression|example|details|snippet|count|length|values?))|"
    r"(?:could|might) (?:be|have been) (?:either|a |an )|"
    r"can.t tell (?:whether|which|if)|(?:was|is) (?:redacted|unavailable)|"
    r"(?:redacted|missing) (?:input|declaration|argument list|snippet|field name|count|length)|"
    r"whether (?:it was |to use )?(?:find|update|filter)|(?:update|filter|find)(?:\(\))? or (?:find|update|filter))\b",
    re.I,
)


def uncertainty(text: str) -> re.Match | None:
    return _MISSING.search(text)


def subject(text: str) -> set[str]:
    """Strong literal anchors to recover a rejected proposal. Never call code in a report."""
    signatures = {
        "click-typed-flag": r"\bis_flag\s*=\s*true|type\s*=\s*(?:click\.)?bool\b",
        "click-optional-value": r"\bflag_value\s*=",
        "click-exit-stderr": r"\b(?:stderr|standard error)\b",
        "click-parameter-source": r"\b(?:get_parameter_source|ParameterSource)\b",
        "click-float-clamp": r"\bFloatRange\b",
        "jsonpath-nonmapping": r"\.(?:update|filter)\s*\(",
        "jsonpath-negative-index": r"\[\s*-\d+\s*\]",
        "jsonpath-full-path": r"\bfull_path\b",
        "pydash-sample-size": r"\bsample_size\b",
        "pydash-range-index": r"\bindex_of\b",
    }
    return {key for key, pattern in signatures.items() if re.search(pattern, text, re.I)}
