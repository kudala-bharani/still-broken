"""Trace required measurements to literal fragments. No execution or object deserialization."""

from __future__ import annotations

import re

from ..planner._extract import _LITERAL_ITEM, _NUMBERS, NeedsDetail, OutOfScope
from ..runner import validate_params

_COUNT = r"(\d{1,9}|" + "|".join(_NUMBERS) + r")\b(?!\.\d)"
_NAME = r"[a-z][a-z0-9_]{0,23}"
_FIELD = re.compile(
    r"""(?:\b(?:parse|Fields?)\(\s*(?:r)?|\b(?:key|field|property)(?: name)?\s*(?:is |[:=]\s*)?)"""
    r"""(['"`])([^'"`\n]{1,120})\1""",
    re.I,
)
_WILDCARD = re.compile(r"""\[\s*\*\s*\]\s*(?:\.\s*|\[\s*)(?:['"`]([^'"`\n]{1,120})['"`]|([\w-]+))""")
_SIMPLE = re.compile(
    r"""\b(?:field|property|key)\s+([a-z][\w-]{0,60})(?=[.?!,](?:\s|$)|\s+(?:on|in|from|to|of)\b|$)"""
)
_UNNAMED = frozenset(
    "update updates filter filters access fails raises with called named is of from to in on for "
    "gets causes name operation should the and as a was errors doesn breaks targeting that objects".split()
)


def quantity(s: str) -> int:
    return int(s) if s.isdigit() else _NUMBERS.index(s.lower())


def _flat_size(body: str) -> int | None:
    n = start = 0
    items = body.strip()
    while start < len(items):
        m = _LITERAL_ITEM.match(items, start)
        if not m:
            return None
        n += 1
        start = m.end()
    return n


def _unique(facts: list[tuple], field: str):
    if len({v for v, _ in facts}) > 1:
        raise NeedsDetail(f"The report has conflicting values for {field.replace('_', ' ')}.")
    return facts[0]


def _array_facts(t: str, sample: bool) -> list[tuple]:
    # A bare [-5] may be the selector. Accept an isolated positive-length
    # literal only with input context. Do not interpret an expected output.
    facts = []
    for m in re.finditer(
        r"""(?:\b(?:array|input|items|list|data|sequence|values|collection)\s*(?:is|=|:|of)?|"""
        r"""(?:on|in|for|with|from|given|and)\s+)\s*"""
        r"""\[([^\]\n]{0,500})\]""",
        t,
        re.I,
    ):
        if not sample and re.fullmatch(r"\s*-?\d+\s*", m[1]):
            # A single number can be an array or an unrelated selector.
            if not re.search(r"(?:[=:]|array|list|data|input|from)\s*\[", m[0], re.I):
                continue
        size = _flat_size(m[1])
        if size is not None:
            facts.append((size, m[0]))
    for m in re.finditer(
        r"\b(?:on|in|over|with|for|from|contains?|consists of|has)\s+"
        + _COUNT
        + r"[- ](?:input )?(?:entries|items|elements|members|values|numbers|strings)\b",
        t,
        re.I,
    ):
        facts.append((quantity(m[1]), m[0]))
    return facts


def _path(probe: str, shared: str) -> list[tuple]:
    values = []
    if probe == "jsonpath-full-path":
        for m in _WILDCARD.finditer(shared):
            tail = shared[m.end() : m.end() + 90].removeprefix("]")
            if re.match(r"(?:\.[a-zA-Z_*]|\[)", tail):
                raise OutOfScope("The wildcard is followed by another selector or a nested field.")
            values.append((m[1] or m[2], m[0]))
        if not values and re.search(r"(?:\[\s*\*|\$\.)", shared):
            raise OutOfScope("The given path does not select a single field after an array wildcard.")
        return values

    for m in _FIELD.finditer(shared):
        values.append((m[2].removeprefix("$."), m[0]))
    if not values:
        for m in _SIMPLE.finditer(shared):
            if m[1] not in _UNNAMED:
                values.append((m[1], m[0]))
    return values


def _bounds(text: str):
    # Read both named or positional limits, including bracketed prose. A
    # fractional bound must never be truncated at the decimal separator.
    interval = re.compile(
        r"(?:FloatRange\s*\(\s*(?:min\s*=\s*)?|"
        r"\b(?:limits?|bounds?|interval|range|between)\b\s*[:=]?\s*[\[(]?\s*)"
        r"(-?\d{1,9}(?:\.\d+)?)\s*(?:,|\.\.|to|and)\s*(?:max\s*=\s*)?"
        r"(-?\d{1,9}(?:\.\d+)?)\b",
        re.I,
    )
    for m in interval.finditer(text):
        if any("." in v for v in m.groups()):
            raise OutOfScope("At least one endpoint is a decimal. This test uses two integer bounds.")
        yield int(m[1]), int(m[2]), m[0]


def _range(text: str, add) -> None:
    literal = re.compile(
        r"\bindex_of\s*\(\s*(?:range\s*\([^)]{1,90}\)|\w+)\s*,\s*"
        r"(?:value\s*=\s*)?(-?\d{1,9})\s*(?:,\s*(?:from_index\s*=\s*)?(-?\d{1,9})\s*)?,?\s*\)"
    )
    for match in re.finditer(r"\bindex_of\s*\(\s*(?:range\s*\(|\w+\s*,)", text):
        if not (m := literal.match(text, match.start())):
            raise NeedsDetail("Only a literal integer target and offset can be traced here.")
        add("target", int(m[1]), m[0])
        if m[2]:
            add("from_index", int(m[2]), m[0])
    if re.search(r"\bfrom[ _-]?index\s*[:=]?\s*-?\d+\.\d+", text, re.I):
        raise OutOfScope("The offset for this range must be an integer.")
    for m in re.finditer(
        r"\b(?:look(?:ing)? (?:up|for)|search(?:ing)? for|index(?:_of)? (?:of|for)|"
        r"(?:needle|target|value)(?:\s+of)?)\s*[:=]?\s*(-?\d{1,9})\b(?!\.\d)",
        text,
        re.I,
    ):
        add("target", int(m[1]), m[0])
    for m in re.finditer(
        r"\b(?:from[ _-]?index|(?:starting )?offset|start(?:ing)? (?:at |from )(?:position |index )?)"
        r"\s*(?:is|of|=|:)?\s*(-?\d{1,9})\b(?!\.\d)",
        text,
        re.I,
    ):
        add("from_index", int(m[1]), m[0])


def _click(probe: str, text: str, add, params: dict) -> None:
    if probe == "click-float-clamp":
        for call in re.finditer(r"\bFloatRange\s*\(([^()\n]{1,180})\)", text, re.I):
            items = [v.strip() for v in call[1].rstrip(" ,").split(",")]
            limits = [arg for arg in items if not re.match(r"(?:clamp|min_open|max_open)\s*=", arg)]
            if len(limits) != 2 or not all(
                re.fullmatch(r"(?:(?:min|max)\s*=\s*)?-?\d{1,9}", arg) for arg in limits
            ):
                raise OutOfScope("The FloatRange declaration must contain two literal integer endpoints.")
            if not re.search(r"\bclamp\s*=\s*True\b", call[1], re.I):
                raise NeedsDetail("The FloatRange call does not specify clamp=True.")
        bounds = list(_bounds(text))
        for minimum, maximum, quote in bounds:
            add("minimum", minimum, quote)
            add("maximum", maximum, quote)
        if bounds:
            lo, hi, _ = bounds[0]
            converted = []
            for call in re.finditer(
                r"""\.convert\(\s*(?:'([^']{1,30})'|"([^"]{1,30})"|([^,)\n]{1,30}))""", text
            ):
                value = next(x for x in call.groups() if x is not None).strip()
                if not re.fullmatch(r"[+-]?\d{1,9}(?:\.\d{1,9})?", value):
                    raise NeedsDetail("The conversion is not a literal decimal value.")
                converted.append(float(value))
            if converted and all(lo <= value <= hi for value in converted):
                raise OutOfScope("The conversion is inside the range. The test checks clamping outside it.")
        return
    if probe == "click-exit-stderr":
        for m in re.finditer(r"\b(?:sys\.exit|SystemExit)\(([^)\n]{0,100})\)", text, re.I):
            if not re.fullmatch(r"\s*-?\d{1,9}\s*,?\s*", m[1]):
                raise OutOfScope("The exit status must be a literal nonzero integer.")
        if re.search(r"\b(?:status|exit|code)\s*(?:=|:|of)?\s*-?\d+\.\d+", text, re.I):
            raise OutOfScope("The exit status must be an integer.")
        for m in re.finditer(
            r"\b(?:sys\.exit|SystemExit|exit(?:s|ed)?(?: with)?(?: (?:status|code))?|"
            r"(?:exit[ _])?(?:status|code)(?: code)?)\s*(?:[:=(]|of |with )?\s*"
            r"(-?\d{1,9})\b(?!\.\d)",
            text,
            re.I,
        ):
            add("exit_code", int(m[1]), m[0])
        return

    names = set(re.findall(r"(?<![\w-])--([a-z][\w-]*)", text, re.I))
    if probe == "click-parameter-source":
        sources = set(re.findall(r"""\bget_parameter_source\(\s*['"]([\w-]+)['"]""", text))
        canonical = {n.replace("-", "_") for n in names}
        if sources and names and any(s.replace("-", "_") not in canonical for s in sources):
            raise NeedsDetail("The option name and the source lookup refer to different parameters.")
        if len(names) == 1 and params["name"] not in names:
            # Click converts an option's hyphens to underscores for the context lookup.
            name = next(iter(names))
            params["name"] = name
            add("name", name, "--" + name)
    if len(names) > 1:
        declarations = re.compile(r"\boption\s*\([^)]{1,620}\)", re.I)
        outside = set(re.findall(r"--([a-z][\w-]*)", declarations.sub("", text)))
        if outside != {params["name"]}:
            raise NeedsDetail("The report mentions more than one possible option.")
    # Unsupported punctuation cannot be silently dropped from a switch.
    for m in re.finditer(r"(?<![\w-])--([\w-]+(?:\.[\w-]+)*)", text):
        if m[1].lower().startswith(params["name"].lower()) and m[1] != params["name"]:
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", m[1]):
                raise OutOfScope("The option cannot be represented by a lowercase long name.")

    if probe == "click-typed-flag":
        if m := re.search(
            r"\b(?:no (?:explicit )?type|without (?:an? )?(?:explicit )?type|leave out the type|"
            r"infer(?:red|s)? (?:its |the )?(?:bool(?:ean)? )?type|type (?:is )?(?:inferred|omitted)|"
            r"type\s*=\s*None|(?:omit|omitted|omitting) (?:the )?type)\b",
            text,
            re.I,
        ):
            add("typed", False, m[0])
    elif probe == "click-optional-value" and re.search(
        r"""\bflag_value\s*=\s*(?![\s'"]|-?\d+\b(?![+*/-]))\S+""",
        text,
    ):
        raise NeedsDetail("The option’s flag value is not a literal integer or string.")


def complete(probe: str, text: str, shared: str, params: dict, sources: dict) -> tuple[dict, dict]:
    """Fill or correct explicit inputs. Refuse to invent the actual measurement."""
    params = dict(params)
    facts: dict[str, list[tuple]] = {}

    def add(field, value, quote):
        facts.setdefault(field, []).append((value, quote))

    if probe in ("jsonpath-full-path", "jsonpath-nonmapping"):
        for name, quote in _path(probe, shared):
            if not re.fullmatch(_NAME, name):
                raise OutOfScope(
                    "The literal field cannot be represented by this test. "
                    "A substitute name would test a different path."
                )
            add("field", name, quote)
        if probe == "jsonpath-nonmapping":
            for call in re.finditer(r"\.filter\(\s*([^,\n]{1,170}),", text):
                if not re.fullmatch(r"lambda\s+\w+\s*:\s*True\s*", call[1]):
                    raise OutOfScope("The filter in this check always matches. The predicate differs.")
            methods = set(re.findall(r"\.(update|filter)\(", text))
            kinds = set()
            for m in re.finditer(
                r"""\.(?:update\(\s*|filter\([^\n)]{1,180}?,\s*)(\[|['"])""",
                text,
            ):
                kind = "list" if m[1] == "[" else "string"
                kinds.add(kind)
            # The catalog expands two independent inputs into their product.
            if len(methods) == len(kinds) == 2:
                pairs = set()
                for m in re.finditer(
                    r"""\.(update|filter)\(\s*(?:lambda[^,\n]{1,100},\s*)?(\[|['"])""",
                    text,
                ):
                    pairs.add((m[1], "list" if m[2] == "[" else "string"))
                if len(pairs) != 4:
                    raise NeedsDetail("Two different calls would expand into unreported combinations.")

    if probe in ("pydash-sample-size", "jsonpath-negative-index") and "size" not in sources:
        for size, quote in _array_facts(shared, probe == "pydash-sample-size"):
            add("size", size, quote)
    if probe == "jsonpath-negative-index":
        for item in re.finditer(r"\.find\(\s*([a-z_]\w*)\s*\)", text, re.I):
            name = re.escape(item[1])
            if "size" not in sources and not re.search(rf"\b{name}\s*=\s*\[", shared):
                raise NeedsDetail("The array in the lookup has no known length.")
        for item in re.finditer(
            r"\b(?:input |array |list )?(?:length|size)\s*[:=]?\s*"
            + _COUNT
            + r"|\b"
            + _COUNT
            + r"\s+(?:items?|elements?|entries) (?:in (?:the )?(?:array|list)|long)",
            text,
            re.I,
        ):
            add("size", quantity(item[1] or item[2]), item[0])
        if not re.search(r"(?:-\s*\d+|\bbefore (?:the )?(?:first|start|beginning))", text, re.I):
            raise NeedsDetail("The requested negative position is missing.")
        if re.search(r"\[\s*-\d+\.\d+|(?:index|offset)\s*-\d+\.\d+", text, re.I):
            raise OutOfScope("Only whole-number array positions are supported.")
    if probe == "pydash-sample-size":
        action = (
            r"request(?:ed|ing)?|ask(?:ed|ing)? for"
            if "count" in sources
            else r"request(?:ed|ing)?|draw(?:ing)?|ask(?:ed|ing)? for|pick(?:ing)?|take|sample"
        )
        for m in re.finditer(
            rf"\b(?:{action})\s+" + _COUNT + r"(?:\s+(?:items?|samples?|values?|entries)\b|\s+from\b)",
            text,
            re.I,
        ):
            add("count", quantity(m[1]), m[0])
    if probe == "pydash-range-index":
        _range(text, add)
    if probe.startswith("click-"):
        _click(probe, text, add, params)

    revised, excerpts = dict(params), dict(sources)
    for field, options in facts.items():
        value, quote = _unique(options, field)
        if field in sources and params[field] != value and field != "field":
            raise NeedsDetail(f"Two readings of {field.replace('_', ' ')} disagree.")
        revised[field], excerpts[field] = value, quote[:220]
    missing = set(revised) - excerpts.keys()
    # The runner always compares the unshifted range lookup too. If the report
    # requests an offset its value must be explicit, even if it is the default.
    if missing == {"from_index"} and not re.search(r"from[ _-]index|offset|start(?:ing)? at", text, re.I):
        missing.clear()
    if missing:
        names = ", ".join(k.replace("_", " ") for k in sorted(missing))
        raise NeedsDetail(f"This check would have to assume the following input — {names}.")
    return validate_params(probe, revised), excerpts
