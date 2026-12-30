"""Offline second pass over the frozen classifier and keyword planner.

The routes share extraction code, so agreement alone cannot verify a plan. This
module checks the stated behavior and looks for contradictory literal inputs.
"""
from __future__ import annotations

import re
import time

from .planner import MAX_CHARS, _strength, plan
from .planner._extract import _LITERAL_ITEM, _NUMBERS
from .planner._focus import focus
from .planner._policy import concern, injection, unrelated
from .planner._ranker import model
from .planner._versions import version_from_text
from .runner import validate_params

MODEL_VERSION = "evidence-1"


def _has(pattern: str, text: str) -> bool:
    return bool(re.search(pattern, text, re.I))


# Each decision needs both an object of the complaint and a testable condition.
# This is an audit of an existing route. These patterns cannot select a probe.
_WITNESSES = {
    "click-typed-flag": (
        r"flag|switch|option|--[a-z]",
        r"bool|true|false|stuck|disabled|stays off|unset|never turns on",
        "The report describes a boolean switch and its value."),
    "click-optional-value": (
        r"option\b|flag_value|--[a-z]",
        r"is_flag\s*=\s*false|bare|alone|by itself|on its own|optional (?:value|argument)|"
        r"(?:no|without|requires?|missing|omit\w*) (?:an? |the )?(?:explicit )?(?:argument|value)",
        "The report identifies a named option and the case without its value."),
    "click-exit-stderr": (
        r"stderr|standard error|\berr\s*=\s*true|error (?:stream|output|text|message)",
        r"miss|los[et]|lost|empty|drop|blank|disappear|vanish|swallow|truncat|absent|"
        r"\b(?:no|never|without|not|isn.t|doesn.t|cannot|can.t)\b|fail\w* to|ignor|omit",
        "The symptom is lost error output when the command exits."),
    "click-parameter-source": (
        r"source|origin|came from|where",
        r"convert|conversion|paramtype|custom type",
        "The report asks for the source of a value during conversion."),
    "click-float-clamp": (
        r"float|decimal", r"clamp|clip|out.of.bounds|(?:upper|lower) (?:limit|bound)",
        "The report describes a float converted at a boundary."),
    "jsonpath-nonmapping": (
        r"updat|filter|remov|delet|assign|mutat",
        r"""list|array|strings?|\bstr\b|non[ -]?mapping|plain text|\.update\(\s*['"\[]|"""
        r"""\.filter\([^\n]{1,150},\s*['"\[]""",
        "The operation targets a field on a non-mapping input."),
    "jsonpath-negative-index": (
        r"negative|-\d+|from the (?:end|back)|before the (?:start|first)",
        r"index|indices|offset|position|subscript|\[\s*-\d|from the (?:end|back)",
        "The report describes a negative position in a sequence."),
    "jsonpath-full-path": (
        r"full[ _-]?path|(?:match|result).{0,20}\bpath\b",
        r"hash|as (?:an? |the )?(?:dict(?:ionary)? )?keys?\b|key(?:ed|ing) by|"
        r"(?:dict(?:ionary)?|mapping) key|(?:set|dict)\s*\(|\[[\w.]*full_path\]",
        "The report uses the match path as a key or hashes it."),
    "pydash-sample-size": (
        r"sampl|draw|pick|random|choos|select", r"sample_size|count|zero|no (?:items|samples)|\bn\s*=",
        "The report identifies a sampling operation and an explicit count."),
    "pydash-range-index": (
        r"\brange\b|stepped sequence", r"index|offset|position|lookup|search",
        "The lookup targets an item in a range."),
}

# These change the semantics of the test even when a keyword matches exactly.
_DIFFERENT = {
    "click-optional-value": (
        r"positional|callback|ctx\.params|unprocessed|class (?:as|object)|"
        r"(?:multiple|several|many) (?:integers|strings|tokens|values|arguments)|nargs\s*=|"
        r"default\s*=\s*(?:true|false)\b|(?:several|multiple|shared|same) (?:flags?|parameters?)|"
        r"(?:omit\w*|without|leav\w* out) (?:the )?--[a-z]"),
    "click-typed-flag": r"\b(?:flag_value|counter|count\s*=\s*true|unprocessed)\b",
    "click-exit-stderr": (
        r"mix_stderr|click\.File\b|stdin|(?:why|shouldn.t) (?:is it |does it )?exit|"
        r"""\b(?:sys\.exit|SystemExit)\(\s*(?:['"]|[-+]?\d+\.\d)|"""
        r"\b(?:colou?r|encoding|style|ANSI|unicode|ordering|redirection)\b"),
    "click-parameter-source": r"ctx\.(?:invoke|forward)|subcommand|child command|nested command",
    "jsonpath-full-path": (
        r"hash\(\s*\w+\.value\b|(?:repr|str|print)\s*\(\s*[\w.]*full_path|"
        r"__(?:str|repr)__|stringif|serializ|render|"
        r"(?:as|to) a string|print(?:ing|ed)? (?:the )?full|\.update\("),
    "jsonpath-nonmapping": r"\[\s*\?|\.\*|predicate|(?:query|filter) expression|empty list|bool(?:ean)? sibling",
    "jsonpath-negative-index": (
        r"""slice|slicing|\[\s*-\d+\s*:|\.find\(\s*['"]|"""
        r"(?:on|in|into) (?:a |the )?(?:plain )?(?:string|object|dictionary)\b"),
    "pydash-sample-size": (
        r"\b(?:dict(?:ionary)?|generator|iterator|seed|replacement|item order)\b|"
        r"\b(?:a|the|my|input) sets?\b|"
        r"\bsample_size\(\s*\{"),
    "pydash-range-index": r"\b(?:generator|iterator|descending|reverse search)\b",
}
_SCOPE = {
    "click-typed-flag": "This check needs one boolean switch with a false default.",
    "click-optional-value": "This check needs one named option supplied without its value.",
    "click-exit-stderr": "This check measures missing error text after a numeric, nonzero exit.",
    "click-parameter-source": "This check reads the option source inside a type converter.",
    "click-float-clamp": "This check requires clamping with integer boundaries.",
    "jsonpath-full-path": "This check uses a match’s full path as a dictionary key.",
    "jsonpath-nonmapping": "This check applies a single named field to a list or a string.",
    "jsonpath-negative-index": "This check reads one negative position in an array.",
    "pydash-sample-size": "This check measures the number of samples drawn from a list or tuple.",
    "pydash-range-index": "This check searches an ascending Python range.",
}
_OTHER_API = (
    r"\b(?:mix_stderr|positional|ctx\.(?:invoke|forward|params)|unprocessed|"
    r"py\.typed|type check\w*|annotations?|predicate|slicing|autocomplet\w*|"
    r"filter expression|installer|packaging|stdin|shell completion)\b|"
    r"\.\*[\w.]|\[\s*\?|\[\s*-\d+\s*:|hash\(\s*\w+\.value\b|"
    r"\bfilter\b.{0,18}\b(?:tests|compares|checks|matches)\b"
)
_INCOMPLETE = (
    r"\b(?:unknown|unsure|uncertain|forgot\w*|unclear|"
    r"(?:missing|lost) (?:the |my )?(?:trace|steps|details|line|declaration|example|call)|"
    r"(?:trace|log) (?:omits?|drops?|hides?|excludes?)|"
    r"(?:can.t|cannot|don.t|not) (?:tell|recall|remember|know|sure)|"
    r"(?:can|could|need|have to) (?:get|find|ask|request|collect|send|share)|"
    r"no (?:example|details|reproducer)|(?:still )?need (?:the |an? )?(?:example|declaration|code))\b"
)
_FAIL = r"\b(?:fail\w*|breaks?|broken|crash\w*|wrong|incorrect|raises?|throws?|requires?|regress\w*|IndexError)\b"
_PRESENTATION = r"\bhelp (?:text|page|message|screen|output|format\w*|does|shows?)\b|usage (?:text|format)"
_UNCERTAIN = (
    r"\b(?:unsure|uncertain|not sure|forgot|cannot (?:remember|tell)) (?:whether|if)\b"
    r".{0,85}\b(?:supplied|passed|omitted|invoked|called|using|formatting)\b")
_QUESTION = "Which call fails, what input did it receive, and what should it return?"
_LINK = re.compile(r"(?im)^Linked report #\d+[ \t]*$")
_UNTIL = re.compile(r"\b(?:works?|succeeds?|passes) (?:until|except when|except for)\s+", re.I)


class _Conflict(Exception):
    """Incompatible concrete inputs need a decision from the reporter."""


def _quote(match: re.Match) -> str:
    return match[0].strip()[:220]


def _collection_sizes(text: str, method: str):
    """Only follow a direct name to a single flat literal. Never resolve expressions."""
    literal = r"(?:\[([^\]\n]{0,500})\]|\(([^)\n]{0,500})\))"
    calls = re.compile(method + r"\(\s*([\[(]|[A-Za-z_]\w{0,63}\b)")
    argument = re.compile(literal + r"(?=\s*[,)]|$)")
    assignment = r"(?m)^[ \t]*([A-Za-z_]\w{0,63})[ \t]*=(?!=)[ \t]*([^\n]*)$"
    assigned = {}
    for m in re.finditer(assignment, text):
        assigned.setdefault(m[1], []).append(m)
    for call in calls.finditer(text):
        if call[1] in ("[", "("):
            value = literal_match = argument.match(text, call.start(1))
        else:
            referred = assigned.get(call[1], [])
            if len(referred) > 1:
                raise _Conflict("The collection is assigned more than once.")
            if not referred or referred[0].end() > call.start():
                continue
            value = referred[0]
            literal_match = re.fullmatch(literal + r"[ \t]*(?:#.*)?", value[2])
        if not literal_match:
            raise _Conflict("The collection is computed. Its length is unknown.")
        raw = literal_match[1] if literal_match[1] is not None else literal_match[2]
        items, pos, size = raw.strip(), 0, 0
        while pos < len(items):
            item = _LITERAL_ITEM.match(items, pos)
            if not item:
                raise _Conflict("The collection contains an expression or nested data.")
            pos = item.end()
            size += 1
        yield size, _quote(value)


def _typed_switch(text: str) -> dict:
    """Link a supplied option to its declaration, ignoring other value types."""
    declarations = re.compile(r"\boption\s*\([^)]{1,620}\)", re.I)
    names = re.compile(r"(?<![\w-])--([a-z][\w-]*)")
    switches = {}
    for m in declarations.finditer(text):
        explicit = _has(r"\btype\s*=\s*(?:click\.)?bool\b", m[0])
        if not explicit and (_has(r"\btype\s*=", m[0]) or not _has(r"\bis_flag\s*=\s*True", m[0])):
            continue
        if name := names.search(m[0]):
            if name[1] in switches and switches[name[1]][0] != explicit:
                raise _Conflict("The same flag has two type declarations.")
            switches[name[1]] = explicit, _quote(m)
    if len(switches) < 2:
        return {}
    used = set(names.findall(declarations.sub("", text))) & switches.keys()
    if len(used) != 1:
        raise _Conflict("Several boolean declarations fit the report.")
    name = next(iter(used))
    explicit, quote = switches[name]
    return {"name": (name, quote), "typed": (explicit, quote)}


def _facts(probe: str, text: str, params: dict) -> dict[str, tuple]:
    """Extract only facts that the source can support. Multiple values are a conflict."""
    found = {}

    def add(field: str, value, quote: str):
        if field in found and found[field][0] != value:
            raise _Conflict(f"The report gives different values for {field.replace('_', ' ')}.")
        found[field] = value, quote

    if probe == "click-typed-flag":
        return _typed_switch(text)
    if probe in {"pydash-sample-size", "jsonpath-negative-index"}:
        sample = probe == "pydash-sample-size"
        for size, quote in _collection_sizes(text, r"\bsample_size" if sample else r"\.find"):
            add("size", size, quote)
        for m in re.finditer(
            r"\b(?:list|array|tuple|collection)\s+(?:of|with|containing|has|contains)\s+"
            r"(\d{1,6}|" + "|".join(_NUMBERS) + r")\b(?!\.\d)", text, re.I
        ):
            n = m[1].lower()
            add("size", int(n) if n.isdigit() else _NUMBERS.index(n), _quote(m))
        if sample:
            for m in re.finditer(
                r"\bsample_size\(\s*(?:\[[^\]\n]{0,500}\]|\([^)\n]{0,500}\)|\w+)"
                r"\s*,\s*(?:n\s*=\s*)?(-?\d{1,9})\s*[,)]", text,
            ):
                add("count", int(m[1]), _quote(m))
        else:
            selectors = re.sub(r"\.find\(\s*\[[^\]\n]{0,500}\]", "", text)
            indices = list(re.finditer(r"(?:\[\s*|\b(?:index|offset)\s*[:=(]?\s*)(-\d{1,9})\b",
                                       selectors, re.I))
            size = found.get("size", (params["size"],))[0]
            outside = [m for m in indices if int(m[1]) < -size]
            if len({m[1] for m in indices}) > 1:
                # A default array size is never evidence about which index failed.
                failures = [m for m in indices if _has(
                    _FAIL, re.split(r"[.!?,\n]|\[\s*-\d", selectors[m.end():m.end()+65])[0])]
                if len({m[1] for m in failures}) == 1:
                    indices = failures
                elif ("size" in found and len({m[1] for m in outside}) == 1
                      and _has(r"bounds|out of range|before the start", text)):
                    indices = outside
            for m in indices:
                add("index", int(m[1]), _quote(m))
            if "size" in found and not indices and not _has(r"-\d+", text):
                add("index", -size - 1, found["size"][1])
    elif probe == "jsonpath-nonmapping":
        for m in re.finditer(r"""\b(?:parse|Fields?)\(\s*['"](?:\$\.)?(\w+)['"]""", text):
            add("field", m[1], _quote(m))
        if "field" not in found:
            for m in re.finditer(r"\b(?:field|property|key) ([a-z][a-z0-9_]{0,23})"
                                 r"(?= (?:on|in|from|to|of) )", text):
                if m[1] not in {"update", "updates", "filter", "fails", "raises"}:
                    add("field", m[1], _quote(m))
        kinds = {}
        for m in re.finditer(r"""\.(?:update\(\s*|filter\([^\n)]{1,160}?,\s*)(\[|['"])""", text):
            kinds["list" if m[1] == "[" else "string"] = _quote(m)
        if len(kinds) == 1 and not _has(r"(?:lists?|arrays?) (?:or|and) strings?", text):
            kind, quote = next(iter(kinds.items()))
            add("inputs", kind, quote)
    elif probe == "jsonpath-full-path":
        for m in re.finditer(r"\[\s*\*\s*\]\.([\w-]+)", text):
            add("field", m[1], _quote(m))
    elif probe == "click-exit-stderr":
        for m in re.finditer(
            r"\b(?:SystemExit|exit(?:s|ed)?|(?:exit[ _])?(?:status|code)(?: code)?)"
            r"\s*(?:\(|:|=|of |with )?\s*(-?\d{1,9})\b", text, re.I
        ):
            add("exit_code", int(m[1]), _quote(m))
    elif probe == "click-float-clamp":
        for m in re.finditer(
            r"\bFloatRange\(\s*(?:min\s*=\s*)?(-?\d{1,9})\s*,\s*"
            r"(?:max\s*=\s*)?(-?\d{1,9})\b(?!\.\d)", text, re.I
        ):
            add("minimum", int(m[1]), _quote(m))
            add("maximum", int(m[2]), _quote(m))
    elif probe == "click-optional-value":
        for m in re.finditer(r"""flag_value\s*=\s*(['"]|[-+]?\d+\b)""", text):
            add("kind", "string" if m[1] in ("'", '"') else "integer", _quote(m))
    elif probe == "click-parameter-source":
        for m in re.finditer(r"""get_parameter_source\(\s*['"]([\w-]+)['"]\s*\)""", text):
            add("name", m[1], _quote(m))
    elif probe == "pydash-range-index":
        for m in re.finditer(
            r"\brange\(\s*(-?\d{1,9})(?:\s*,\s*(-?\d{1,9}))?(?:\s*,\s*(-?\d{1,9}))?\s*\)", text
        ):
            add("start", int(m[1]) if m[2] else 0, _quote(m))
            add("stop", int(m[2] or m[1]), _quote(m))
            add("step", int(m[3] or "1"), _quote(m))
        for m in re.finditer(
            r"\b(?:index_of\((?:range\([^\n)]{1,75}\)|\w+)\s*,\s*(?:value\s*=\s*)?|"
            r"target\s*[:=]\s*)(-?\d{1,9})\b(?:\s*,\s*(?:from_index\s*=\s*)?(-?\d{1,9}))?", text,
        ):
            add("target", int(m[1]), _quote(m))
            if m[2]:
                add("from_index", int(m[2]), _quote(m))
    return found


def _version(primary: str, row: dict, result: dict):
    """Prefer a unique failing clause when comparing package releases."""
    candidates = {}
    for part in re.split(r"(?<=[.!?;])\s+|\n+|,\s+(?:but|whereas)\s+", primary):
        if not _has(_FAIL, part) or not _has(r"\d+\.\d+\.\d+", part):
            continue
        version, quote = version_from_text(part, row["package"], set(row["releases"]))
        if version:
            candidates[version] = quote
    if len(candidates) == 1 and not result["reported_version"]:
        version, quote = next(iter(candidates.items()))
        result.update(reported_version=version, reported_version_source=quote)


def assess_plan(text: str, catalog: list[dict], package: str | None = None) -> dict:
    """Audit a local proposal and return the regular plan contract. Always offline."""
    started = time.perf_counter()
    local = plan(text, catalog, package=package)
    rules = plan(text, catalog, mode="rules", package=package)
    result = dict(local)
    signals = [
        {"name": "Local", "value": local["probe_id"] or local["status"]},
        {"name": "Keywords", "value": rules["probe_id"] or rules["status"]},
    ]

    def finish(status, reason, question=None, finding="Needs detail"):
        if status != "ready":
            result.update(probe_id=None, params={}, parameter_sources={}, defaults_used=[])
        signals.append({"name": "Evidence", "value": finding if status != "unsupported" else "Out of scope"})
        result.update(status=status, mode="guard", model=MODEL_VERSION, engine="Evidence check",
                      explanation=reason, question=question, signals=signals,
                      duration_ms=round((time.perf_counter() - started) * 1000))
        return result

    if (not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS or injection(text)
            or not any(not local["package"] or row["package"] == local["package"] for row in catalog)):
        return finish(local["status"], local["explanation"], local["question"])

    primary = _LINK.split(text, maxsplit=1)[0]
    scoped = focus(text).active
    candidates = {p["probe_id"] for p in (local, rules) if p["status"] == "ready"}
    if len(candidates) > 1:
        return finish("clarify", "The classifier and the explicit API signature disagree.", _QUESTION)
    if _has(_UNCERTAIN, primary):
        return finish("clarify", "The report leaves the failing invocation uncertain.", _QUESTION)
    chosen = local if local["status"] == "ready" else rules
    if not candidates and (boundary := _UNTIL.search(primary)) and not unrelated(primary):
        # “Works until …” can attach the symptom to an otherwise healthy clause.
        suffix = primary[boundary.end():]
        recovered = plan(suffix, catalog, mode="rules", package=local["package"])
        if recovered["status"] == "ready":
            chosen, scoped = recovered, primary
    if chosen["status"] != "ready":
        if _has(_INCOMPLETE, primary):
            return finish("clarify", "The report leaves the failing call or its input uncertain.", _QUESTION)
        positive = (local["package"] == "jsonpath-ng" and _has(r"\[\s*\d+\s*\]", scoped)
                    and not _has(r"-\d+|negative", scoped))
        if positive or _has(_OTHER_API, scoped) or _has(_PRESENTATION, scoped) or any(
            _has(_WITNESSES[key][0], scoped) and _has(pattern, scoped)
            for key, pattern in _DIFFERENT.items()):
            return finish("unsupported", "The stated operation falls outside the available checks.")
        return finish(local["status"], local["explanation"], local["question"])

    probe = chosen["probe_id"]
    row = next(item for item in catalog if item["id"] == probe)
    result.update(chosen)
    result["confidence"] = local["confidence"]
    if chosen is not local:
        result.update(reported_version=local["reported_version"],
                      reported_version_source=local["reported_version_source"])
    if primary != text:
        # A link can fill a gap, but it must not overwrite a complete primary report.
        own = plan(primary, catalog, package=row["package"])
        if own["probe_id"] == probe and not own["defaults_used"]:
            scoped = focus(primary).active
            result.update(own)
        elif own["probe_id"] and own["probe_id"] != probe:
            return finish("clarify", "The primary and linked reports describe different checks.", _QUESTION)
    target, trigger, reason = _WITNESSES[probe]
    if _has(_PRESENTATION, scoped):
        return finish("unsupported", "The available checks do not measure help or usage formatting.")
    if probe in _DIFFERENT and _has(_DIFFERENT[probe], scoped):
        return finish("unsupported", "The report needs a different check. " + _SCOPE[probe])
    if (probe == "click-optional-value"
            and not _has(r"\boption\b|--[a-z]|\bflag_value\s*=", scoped)):
        return finish("clarify", "The option declaration is missing.", "What option accepts the value?")
    for other in (local, rules):
        if other["status"] == "clarify":
            for alt in other["alternatives"]:
                rival = alt["probe_id"]
                if rival != probe and concern(rival, scoped) is None:
                    return finish("clarify", "Two supported operations could explain the report.", _QUESTION)
    if not (_has(target, scoped) and _has(trigger, scoped)):
        if _has(_INCOMPLETE, primary):
            return finish("clarify", "A necessary condition is unclear in the report.", _QUESTION)
        return finish("unsupported", "The report does not establish this condition. " + _SCOPE[probe])
    if probe == "click-optional-value" and len(set(re.findall(r"--[a-z][\w-]*", scoped))) > 1:
        if _has(r"\b(?:order|shared|priority|first|last|single|one) (?:flag|option|parameter)|"
                r"(?:several|multiple|default) flags?\b", scoped):
            return finish("unsupported", "The interaction between several flags needs a different check.")
        return finish("clarify", "Several options could supply the value.", "Which one fails by itself?")
    try:
        facts = _facts(probe, scoped, result["params"])
        changes = {k: v for k, (v, _) in facts.items() if result["params"][k] != v}
        params = validate_params(probe, {**result["params"], **changes})
    except _Conflict as exc:
        return finish("clarify", str(exc), "Can you isolate one failing call?", "Conflicting inputs")
    except ValueError:
        return finish("unsupported", "A reported input falls outside the allowed values for this check.")
    sources = dict(result["parameter_sources"])
    for key, (_, quote) in facts.items():
        if key in changes or key not in sources:
            sources[key] = quote
    if any(not q or q not in text for q in sources.values()):
        return finish("clarify", "A proposed input could not be traced to one source excerpt.", _QUESTION)
    if changes:
        names = ", ".join(k.replace("_", " ") for k in changes)
        reason += f" Updated {names} from the reported inputs."
    if probe == "click-typed-flag" and "name" in facts:
        signals.append({"name": "Supplied flag", "value": "--" + params["name"]})
        reason += " The invocation identifies which declared boolean flag to test."
    if local["probe_id"] != probe:
        result["confidence"] = _strength(next(m.score for m in model().rank(scoped) if m.probe_id == probe))
    defaults = [k for k in params if k not in sources]
    signals.append({"name": "Inputs", "value": f"{len(sources)} sourced, {len(defaults)} defaulted"})
    excerpts = [sources[k] for k in changes] + result["evidence"]
    result.update(params=params, parameter_sources=sources, defaults_used=defaults,
                  evidence=list(dict.fromkeys(excerpts))[:3])
    before = result["reported_version"]
    _version(primary, row, result)
    if result["reported_version"] != before:
        signals.append({"name": "Version", "value": "From the failing example"})
    return finish("ready", reason, finding="Inputs refined" if changes else "Conditions match")
