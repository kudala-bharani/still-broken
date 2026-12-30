"""Ground the runner's bounded fields in report text, without evaluating snippets."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..runner import validate_params


class NeedsDetail(ValueError):
    """There is not enough information to construct a faithful check."""


class OutOfScope(ValueError):
    """The report requests behavior this template cannot exercise."""


@dataclass
class Fields:
    values: dict = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    note: str = ""

    def put(self, key: str, value, match: re.Match | str) -> None:
        self.values[key] = value
        if isinstance(match, str):
            self.sources[key] = match.strip()[:220]
            return
        # Keep the actual declaration readable, not half of a regex match.
        raw = match.string
        a = raw.rfind("\n", 0, match.start()) + 1
        b = raw.find("\n", match.end())
        line = raw[a:b if b >= 0 else len(raw)].strip()
        self.sources[key] = line if len(line) <= 210 else match[0].strip()[:210]


def _find(regex: str, text: str) -> re.Match | None:
    return re.search(regex, text, re.I)


def _either(fields: Fields, name: str, a: str, left: re.Match | None,
            b: str, right: re.Match | None) -> None:
    if left and right:
        first, last = sorted((left, right), key=lambda m: m.start())
        combined = first.string[first.start():last.end()]
        fields.put(name, "both", combined if "\n" not in combined and len(combined) <= 110 else first)
    elif left:
        fields.put(name, a, left)
    elif right:
        fields.put(name, b, right)


# Only count literal, flat collections. Commas and brackets in quoted values
# cannot silently change the size. Do not parse programs, nested data or calls.
_LITERAL_ITEM = re.compile(
    r"""\s*(?:-?\d+(?:\.\d+)?|True|False|None|'[^'\\\n]{0,50}'|"[^"\\\n]{0,50}")\s*(,|$)"""
)
_NUMBERS = "zero one two three four five six seven eight nine ten".split()
_QUANTITY = r"(\d{1,9}|" + "|".join(_NUMBERS) + ")"


def _size(fields: Fields, text: str, prefix: str, *, count_items: bool = False) -> None:
    values = _find(prefix + r"\s*[\[(]([^\n\]\)]{0,500})[\])]", text)
    if values:
        contents, count, start = values[1].strip(), 0, 0
        while start < len(contents):
            item = _LITERAL_ITEM.match(contents, start)
            if not item:
                break
            start = item.end()
            count += 1
        else:
            fields.put("size", count, values)
            return
    number = _find(
        r"\b(?:length|(?:list|tuple|array|collection|input) size)(?:\s+of)?\b"
        r"\s*(?:[=:]\s*)?" + _QUANTITY + r"\b", text)
    if not number:
        number = _find(
            r"\b" + _QUANTITY + r"[- ](?:element|item|entry|value|number)[- ]"
            r"(?:list|array|tuple|input|collection)\b", text)
    if not number:
        number = _find(
            r"\b(?:from|list of|array of|tuple of|input of|collection of)\s+"
            + _QUANTITY + r"\b(?!\.\d)", text)
    if not number and count_items:
        # In a sample-size report an item count can refer to the requested
        # sample instead of the collection, so use this form only for indexing.
        number = _find(
            r"(?<![.\w-])" + _QUANTITY + r"\s+(?:elements?|items?|entries|entry|values?)\b",
            text)
    if number:
        n = number[1].lower()
        fields.put("size", int(n) if n.isdigit() else _NUMBERS.index(n), number)


def _jsonpath(fields: Fields, probe: str, text: str) -> None:
    if probe == "jsonpath-negative-index":
        index = _find(r"(?:\[\s*|\b(?:index|indexerror|offset|position)\b\s*(?:[:=(]\s*)?)(-\d{1,9})\b", text)
        if not index:
            index = _find(r"(?<![.\w-])(-\d{1,9})\s+(?:array |list )?(?:index|offset|position)\b", text)
        if index:
            fields.put("index", int(index[1]), index)
        _size(fields, text, r"\.find\(", count_items=True)
        if "size" in fields.values and "index" not in fields.values:
            # Preserve the out-of-range condition if size alone is specified.
            fields.put("index", -fields.values["size"] - 1, fields.sources["size"])
            fields.note = "The test uses one position before the start of the list."
        return
    if probe == "jsonpath-full-path":
        path = _find(r"\[\s*\*\s*\]\.([a-z][\w-]*)", text)
        if path:
            fields.put("field", path[1], path)
        return

    name = _find(r"""(?:\bparse|\bFields?)\(\s*['"]([^'"\n]{1,160})['"]""", text)
    if not name:
        name = _find(r"""\b(?:key|field|property)\s+['"](\w+)['"]""", text)
    if name:
        fields.put("field", name[1].removeprefix("$."), name)
    update = _find(r"\b(?:update[ds]?|updating|mutate[ds]?|set(?:ting)?|assign(?:ment)?)\b", text)
    filtering = _find(r"\b(?:filter(?:s|ed|ing)?|remov(?:e[ds]?|ing)|delet(?:e[ds]?|ing))\b", text)
    if not (update or filtering):
        raise NeedsDetail("Does the failure happen in update, filter, or both?")
    _either(fields, "operations", "update", update, "filter", filtering)
    array = _find(r"\b(?:lists?|arrays?)\b|\.update\(\s*\[|\.filter\([^)\n]{1,140},\s*\[", text)
    scalar = _find(
        r"""(?<!of )(?<!not )\b(?:strings?|str|plain text)\b|\.update\(\s*['"]|\.filter\([^)\n]{1,140},\s*['"]""",
        text)
    if not (array or scalar):
        if _find(r"\bdict(?:ionary)?\b|\.update\(\s*\{", text):
            raise OutOfScope("This probe tests non-mapping inputs, not dictionary updates.")
        if not _find(r"non[ -]?mapping|non[ -]?object|scalar|(?:not|isn.t) a mapping", text):
            raise NeedsDetail("Is the affected input a list, a string, or both?")
    _either(fields, "inputs", "list", array, "string", scalar)


def _click(fields: Fields, probe: str, text: str) -> None:
    if probe == "click-exit-stderr":
        code = _find(
            r"\b(?:exit|SystemExit|exit[_ ]?(?:code|status)|status|(?:exiting|exits?)\b.{0,20}?\bcode)"
            r"\b\s*(?:(?:\(|:|=|of|with )\s*)?(-?\d{1,9})\b", text)
        if code:
            fields.put("exit_code", int(code[1]), code)
        return
    if probe == "click-float-clamp":
        if _find(r"\bclamp\s*=\s*False|(?:min|max)_open\s*=\s*True", text):
            raise OutOfScope("Only closed FloatRange intervals with clamping are supported.")
        if _find(r"\bFloatRange\([^\n)]{0,100}\d\.\d", text):
            raise OutOfScope("This check requires integer limits.")
        bounds = _find(
            r"\b(?:FloatRange\s*\(\s*(?:min\s*=\s*)?|(?:from|between|range|bounds?|clamped at)\s+)"
            r"(-?\d{1,9})\s*(?:,|\.\.|to|and|or)\s*(?:max\s*=\s*)?(-?\d{1,9})\b", text)
        if bounds:
            fields.put("minimum", int(bounds[1]), bounds)
            fields.put("maximum", int(bounds[2]), bounds)
        else:
            for key, word in [("minimum", r"min(?:imum)?|lower(?: bound)?"),
                              ("maximum", r"max(?:imum)?|upper(?: bound)?")]:
                bound = _find(rf"\b(?:{word})\b\s*(?:[:=]\s*)?(-?\d{{1,9}})\b", text)
                if bound:
                    fields.put(key, int(bound[1]), bound)
        return

    # Prefer the relevant declaration over command transcripts and help messages.
    snippets = re.findall(r"(?i)\boption\s*\([^)]{1,620}\)", text)
    feature = {
        "click-typed-flag": r"type\s*=\s*(?:click\.)?bool|is_flag\s*=\s*True",
        "click-optional-value": r"flag_value\s*=|is_flag\s*=\s*False",
        "click-parameter-source": r"type\s*=",
    }[probe]
    relevant = [line for line in snippets if _find(feature, line)]
    declaration = relevant[0] if relevant else ""
    if len(relevant) > 1:
        examples = re.sub(r"(?i)\boption\s*\([^)]{1,620}\)", "", text)
        for line in relevant:
            switch = _find(r"--[a-z][\w-]*", line)
            if switch and switch[0] in examples:
                declaration = line
                break
        fields.note = "The report has several declarations. This test checks one option."
    option = _find(r"(?<![\w-])--([a-z][\w-]*)", declaration)
    if option is None:
        option = _find(r"(?<![\w-])--([a-z][\w-]*)", text)
    if not option and probe == "click-parameter-source":
        option = _find(r"""get_parameter_source\(\s*['"]([\w-]+)['"]""", text)
    if option:
        fields.put("name", option[1], option)
    if probe == "click-typed-flag":
        if _find(r"\bdefault\s*=\s*True\b", declaration or text):
            raise OutOfScope("The flag probe expects a False default.")
        explicit = _find(r"type\s*=\s*(?:click\.)?bool\b", declaration or text)
        if not explicit and _find(r"\btype\s*=\s*[a-z]", declaration or text):
            raise OutOfScope("The switch in this check must have a boolean type.")
        if not explicit and _find(r"\bflag[ _]value\b", declaration or text):
            raise NeedsDetail("Does the flag have a boolean type or accept an optional value?")
        inferred = _find(r"\b(?:untyped|inferred|implicit type|no explicit type)\b", text)
        if explicit:
            fields.put("typed", True, explicit)
        elif inferred or declaration and not _find(r"\btype\s*=", declaration):
            fields.put("typed", False, inferred or declaration)
        elif typed := _find(r"(?:typed|explicit(?:ly)?(?: set)? (?:type|bool))", text):
            fields.put("typed", True, typed)
    elif probe == "click-optional-value":
        value = _find(
            r"""flag_value\s*(?:=|:|\b(?:of|is)\b(?=\s*[-\d"']))\s*("[^"\n]*"|'[^'\n]*'|[\w.-]+)""",
            declaration or text)
        if value:
            if value[1][0] in ("'", '"'):
                fields.put("kind", "string", value)
            elif re.fullmatch(r"-?\d+", value[1]):
                fields.put("kind", "integer", value)
            else:
                raise OutOfScope("The optional-value check accepts only integer or string values.")
        elif words := _find(r"\b(?:strings?|str|text)\b", text):
            fields.put("kind", "string", words)
        elif numeric := _find(r"\b(?:numbers?|int(?:eger)?|numeric)\b", text):
            fields.put("kind", "integer", numeric)
        fields.note = (fields.note + " Tests use representative values of this type.").strip()


def _sample(fields: Fields, text: str) -> None:
    _size(fields, text, r"\bsample_size\(")
    n = _find(
        r"\bsample_size\(\s*(?:\[[^\]\n]{0,500}\]|\([^)\n]{1,500}\)|\w+)"
        r"\s*,\s*(?:n\s*=\s*)?([^,\n)]{1,64})", text)
    if n and not re.fullmatch(r"-?\d{1,9}\s*", n[1]):
        raise NeedsDetail("What integer count was passed to sample_size?")
    if not n:
        n = _find(r"\b(?:count|n|sample size)\s{0,8}(?:of|=|:|is| )\s*(-?\d{1,9})\b(?!\.\d)", text)
    if not n:
        n = _find(r"(?<![.\w-])(-?\d{1,9})\s+samples?\b", text)
    if n:
        fields.put("count", int(n[1]), n)
    elif zero := _find(r"\b(?:zero|no (?:samples|items)|request(?:ed)? none|0 (?:items|values))\b", text):
        fields.put("count", 0, zero)
    else:
        raise NeedsDetail("How many values did you ask sample_size to return?")


def _range(fields: Fields, text: str) -> None:
    seq = _find(r"\brange\(\s*(-?\d{1,9})(?:\s*,\s*(-?\d{1,9}))?(?:\s*,\s*(-?\d{1,9}))?\s*\)", text)
    if seq:
        start, stop, step = seq.groups()
        fields.put("start", int(start) if stop else 0, seq)
        fields.put("stop", int(stop or start), seq)
        fields.put("step", int(step or "1"), seq)
    target = _find(
        r"\bindex_of\(\s*(?:range\([^)]{1,80}\)|[\w.]+)\s*,\s*(?:value\s*=\s*)?(-?\d{1,9})"
        r"(?:\s*,\s*(?:from_index\s*=\s*)?(-?\d{1,9}))?", text)
    if target:
        fields.put("target", int(target[1]), target)
        if target[2]:
            fields.put("from_index", int(target[2]), target)
    if offset := _find(r"\bfrom[ _]index\b\s*(?:[:=]\s*)?(-?\d{1,9})\b", text):
        fields.put("from_index", int(offset[1]), offset)


def extract(probe: str, text: str) -> Fields:
    """Return a fully runner-validated plan or stop before scheduling a check."""
    fields = Fields()
    if probe.startswith("click-"):
        _click(fields, probe, text)
    elif probe.startswith("jsonpath-"):
        _jsonpath(fields, probe, text)
    elif probe == "pydash-sample-size":
        _sample(fields, text)
    elif probe == "pydash-range-index":
        _range(fields, text)
    else:
        raise OutOfScope("There is no parameter extractor for this probe.")
    try:
        fields.values = validate_params(probe, fields.values)
    except ValueError as exc:
        raise OutOfScope(str(exc)) from exc
    return fields
