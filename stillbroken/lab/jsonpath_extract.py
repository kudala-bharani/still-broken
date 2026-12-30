"""Recover local literal examples from prose, Python calls and small Markdown blocks."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import io
import json
import re
import tokenize
import warnings

from .jsonpath_cases import validate
from .jsonpath_fragments import configured_find, mapping_entry, projected_rows
from .literals import literal, validate_value

_NAME = r"[A-Za-z_]\w{0,63}"
_PREFIX = r"^[ \t]*(?:>>>[ \t]+|>[ \t]+|In \[\d+\]:[ \t]+|\*\*|`{1,2}(?!`))?"
_ASSIGN = re.compile(_PREFIX + rf"(?P<name>{_NAME})[ \t]*=(?!=)[ \t]*", re.M)
_AUTO_ID = re.compile(
    _PREFIX
    + r"(?P<module>jsonpath(?:_ng(?:\.jsonpath)?|_rw)?)\.auto_id_field[ \t]*=(?!=)[ \t]*(?P<field>[^\r\n]*)",
    re.M,
)
_DOUBLED = re.compile(
    rf"""\(\s*(?P<quote>''|"")(?P<path>(?:\$|{_NAME})(?:\.{_NAME}){{1,10}})(?P=quote)\s*\)"""
)
_CALL = re.compile(rf"(?<![\w.])(?P<name>(?:{_NAME}\.){{0,3}}{_NAME})[ \t]*\(")
_IMPORT = re.compile(
    _PREFIX + rf"(?P<pre>from[ \t]+)?(?P<module>jsonpath_ng(?:\.ext)?(?:\.parser)?)"
    rf"(?P<fun>[ \t]+import[ \t]+(?:jsonpath,[ \t]*)?parse)?(?:[ \t]+as[ \t]+(?P<alias>{_NAME}))?"
    rf"|{_PREFIX}import[ \t]+(?P<imported>jsonpath_ng(?:\.ext)?(?:\.parser)?)"
    rf"(?:[ \t]+as[ \t]+(?P<asname>{_NAME}))?",
    re.M,
)
_INLINE = re.compile(r"(?<!`)`(?:['\"])?(?P<path>\$(?:\.|\[)[^`\r\n]{1,318}?)`(?!`)")
_FENCE = re.compile(r"(?m)^[ \t]*```(?:json|py|python)?[ \t]*\r?\n[ \t]*(?=[\[{])")
_SYNTAX = re.compile(
    r"parse\s+error|parser\s+(?:failed|error)|jsonpath(?:lexer|parser)error|(?:can't|cannot|unable to|fail\w* to|doesn.t)\s+parse|unexpected character|syntax error|lexer error|near token|fails? (?:when )?pars",
    re.I,
)
_FAILURE = re.compile(r"traceback|(?:#|//).{0,38}(?:exception|error|fails|bad|wrong)|\braises?\b", re.I)
_WORKING = re.compile(
    r"\b(?:works|succeeds|passes|workaround|working (?:case|example)|"
    r"(?:give|produce|return)s? (?:the )?(?:expected|correct) results?)\b",
    re.I,
)
_BROKEN = re.compile(
    r"\b(?:fails?|failing|(?:parse|syntax) errors?|unexpected (?:output|results?)|"
    r"(?:doesn.t|does not|won.t|will not|not) work(?:ing)?|broken)\b",
    re.I,
)
_BOUNDARY = re.compile(r"(?m)^[ \t]*(?:`{3,}|~{3,})[a-zA-Z0-9_+-]*[ \t]*\r?$")
_DIRECTION = re.compile(
    r"^(?:\[?feature(?: request)?\]?|enhancement|support\b|add support|implement\b)|(?:fix|help|support)\s+for",
    re.I,
)
_BAD = (
    ValueError,
    KeyError,
    SyntaxError,
    LookupError,
    RecursionError,
    TypeError,
    tokenize.TokenError,
    OverflowError,
)


@dataclass
class Fragment:
    value: object
    evidence: list[str]


def _fragment(text: str, start: int) -> str:
    """Read just one expression fragment with a fixed token and length budget."""
    chunk = text[start : start + 4096]
    if not chunk:
        raise ValueError("Expected a literal.")
    if chunk.startswith("$"):
        return chunk.splitlines()[0].split(" #")[0].strip().rstrip("`")
    depth = 0
    lines = chunk.splitlines(keepends=True)
    for index, t in enumerate(tokenize.generate_tokens(io.StringIO(chunk).readline)):
        if index > 768 or depth > 14:
            break
        if t.type == tokenize.OP:
            if t.string in "{([":
                depth += 1
            elif t.string in ")]}":
                depth -= 1
            elif depth == 0:
                break
        elif t.type not in (tokenize.STRING, tokenize.NUMBER, tokenize.NAME) and depth == 0:
            break
        if depth == 0:
            line, col = t.end
            return chunk[: sum(map(len, lines[: line - 1])) + col]
    raise ValueError("No complete example.")


def _ast(chunk: str):
    if len(chunk) > 4096 or len(re.findall(r"[-+*%/&^~]", chunk)) > 120:
        raise ValueError("Use a smaller expression.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        return ast.parse(chunk, mode="eval").body


def _load(node: ast.AST, names: dict[str, Fragment]) -> Fragment:
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "json"
            and node.func.attr == "loads"
            and len(node.args) == 1
            and not node.keywords
        )
    ):
        source = _load(node.args[0], names)
        if type(source.value) is not str:
            raise ValueError("Only decode literal JSON text.")
        value = json.loads(source.value)
        validate_value(value)
        return Fragment(value, source.evidence)
    refs = {name.id for name in ast.walk(node) if isinstance(name, ast.Name)}
    # Avoid mixing a guessed value with a declared constant.
    if any(name in names for name in refs & {"true", "false", "null"}):
        raise ValueError("Ambiguous constant.")
    value = literal(node, {key: names[key].value for key in refs if key in names})
    evidence = [e for name in sorted(refs) if name in names for e in names[name].evidence]
    return Fragment(value, evidence)


def _assign(text, match, names):
    key = match["name"]
    previous = names.copy()
    names.pop(key, None)
    try:
        prefix = re.match(r"json\.loads\s*(?=\()", text[match.end() : match.end() + 40])
        begin = match.end() + (prefix.end() if prefix else 0)
        end = begin + len(_fragment(text, begin))
        fragment = text[match.end() : end]
        tail = text[end : end + 24].split("\n")[0].strip().lstrip("`*")
        if tail and not tail.startswith(("#", ";")):
            return
        item = Fragment(fragment, []) if fragment.startswith("$") else _load(_ast(fragment), previous)
        evidence = [*item.evidence, text[match.start() : end].strip()]
        if len(evidence) <= 8 and sum(map(len, evidence)) <= 1536:
            names[key] = Fragment(item.value, evidence)
    except _BAD:
        return


def _args(text, begin, names, *, allow_debug=False, allow_doubled=False):
    args = _fragment(text, begin)
    end = begin + len(args)
    if (
        allow_doubled
        and (quoted := _DOUBLED.fullmatch(args))
        and re.match(r"\.find[ \t]*\(", text[end : end + 40])
    ):
        return [Fragment(quoted["path"], [])], end, None
    node = _ast("f" + args)
    if not isinstance(node, ast.Call) or len(node.args) > 2:
        raise ValueError("Only direct JSONPath arguments.")
    debug = None
    if node.keywords:
        if not allow_debug or len(node.keywords) != 1 or node.keywords[0].arg != "debug":
            raise ValueError("Only the extended parser's debug flag is supported.")
        debug = literal(node.keywords[0].value)
        if type(debug) is not bool:
            raise ValueError("Expected True or False.")
    return [_load(arg, names) for arg in node.args], end, debug


def _engine(match):
    if match["imported"]:
        module = match["imported"]
        name = (match["asname"] or module) + ".parse"
    elif match["pre"] and match["fun"]:
        module = match["module"]
        name = match["alias"] or "parse"
    else:
        return None
    return name, "extended" if ".ext" in module else "core"


def _context_score(text: str, start: int, end: int) -> int:
    # A passing control can contain more detail than a failing parser call.
    # Compare only the introduction to this block and the call's own output.
    before = text[max(0, start - 4096) : start]
    fences = list(_BOUNDARY.finditer(before))
    intro = ""
    if fences:
        header = before[: fences[-1].start()].rstrip().splitlines()
        if header:
            intro = header[-1][-192:]
    tail = text[end : end + 140].partition("\n")
    inline = tail[0]
    score = 0
    if _BROKEN.search(intro):
        score += 6
    elif _WORKING.search(intro):
        score -= 5
    if _FAILURE.search(inline) or _BROKEN.search(inline):
        score += 6
    elif _WORKING.search(inline):
        score -= 5
    elif re.match(r"(?i)\s*(?:Traceback|(?:jsonpath_ng\.\w+\.)?\w*(?:Error|Exception):)", tail[2]):
        score += 6
    return score


def _make(text, path, parser, op, args, evidence, start, end, boost, debug=None, *, auto_id=None):
    spec = {"operation": op, "parser": parser, "path": path}
    if debug is not None:
        spec["debug"] = debug
    if op == "find" and auto_id:
        field = literal(_ast(auto_id["field"].strip()))
        if field is not None:
            spec["auto_id_field"] = field
        evidence = [*evidence, auto_id[0].strip()]
    if op not in ("parse", "nodes"):
        if len(args) != (1 if op == "find" else 2):
            raise ValueError("Missing inputs.")
        spec["data"] = args[0].value
        if op != "find":
            spec["value"] = args[1].value
    validate(spec)
    boost += _context_score(text, start, end)
    pieces = list(dict.fromkeys([*evidence, *(s for a in args for s in a.evidence)]))
    if sum(map(len, pieces)) > 1536:
        raise ValueError("Example too large.")
    label = {
        "parse": "Parse a path",
        "nodes": "Inspect parsed node types",
        "find": "Find matching values",
        "update": "Update matching values",
        "update_or_create": "Update or create a path",
    }[op]
    scope = {
        "nodes": "Compares the parsed path components. Application validation is outside this check.",
        "parse": "Only syntax acceptance and exception type. No document is queried.",
        "find": "Compares matched values, paths and any change to the in-memory document.",
        "update": "Compares the return value and the document after this one call.",
        "update_or_create": "Compares the return value and the document after this one call.",
    }[op]
    if "auto_id_field" in spec:
        label = "Find values with automatic IDs"
        scope += " Sets jsonpath_ng.jsonpath.auto_id_field for this lookup only."
        if auto_id["module"] in ("jsonpath_rw", "jsonpath_ng"):
            scope += " This adapts the module spelling in the example to jsonpath-ng."
    if op == "find" and any(_DOUBLED.search(piece) for piece in evidence):
        scope += " Treats the doubled quotes around the path as one pair."
    if parser == "both":
        scope += " The parser is unspecified, so core and extended are shown separately."
    return (boost, -start, {"spec": spec, "summary": label, "evidence": pieces, "limit": scope})


def _reduced(text, excerpt, mode="both", evidence=(), debug=None):
    proposal = _make(
        text,
        excerpt.path,
        mode,
        "find",
        [Fragment(excerpt.data, [])],
        [*evidence, *excerpt.proof],
        excerpt.start,
        excerpt.end,
        1,
        debug,
    )
    plan = proposal[2]
    plan.update(summary=excerpt.summary, limit=excerpt.scope + " " + plan["limit"])
    return proposal


def _explicit(text, syntax):
    names, expressions = {}, {}
    engines = {
        "parse": ("both", []),
        "jp.parse": ("both", []),
        "jsonpath_ng.parse": ("core", []),
        "jsonpath_ng.parser.parse": ("core", []),
        "jsonpath_ng.ext.parse": ("extended", []),
        "jsonpath_ng.ext.parser.parse": ("extended", []),
    }
    events = sorted(
        [
            (m.start(), kind, m)
            for kind, pattern in enumerate((_IMPORT, _ASSIGN, _CALL, _AUTO_ID))
            for m in pattern.finditer(text)
        ],
        key=lambda item: item[:2],
    )
    output = []
    excerpts = []
    auto_id = None
    for start, kind, event in events[:384]:
        if kind == 3:
            auto_id = event
            continue
        if kind == 0:
            if pair := _engine(event):
                engines[pair[0]] = (pair[1], [event.group().strip()])
            continue
        name = event["name"]
        if kind == 1:
            expressions.pop(name, None)
            _assign(text, event, names)
            continue
        preceding = text[max(0, start - 350) : start].rsplit("\n", 1)[-1].lstrip()
        if preceding.startswith(("#", "def ", "class ", "//")):
            continue
        obj, _, method = name.rpartition(".")
        if auto_id and _BOUNDARY.search(text, auto_id.end(), start):
            auto_id = None
        try:
            origin = 0
            if name in engines:
                mode, imports = engines[name]
                args, end, debug = _args(
                    text, event.end() - 1, names, allow_debug=mode == "extended", allow_doubled=not syntax
                )
                if len(args) != 1 or type(args[0].value) is not str:
                    continue
                path = args[0].value
                assignment = _ASSIGN.fullmatch(preceding)
                evidence = [
                    *imports,
                    *args[0].evidence,
                    (preceding if assignment else "") + text[start:end],
                ]
                if assignment:
                    expressions[assignment["name"]] = (
                        path,
                        mode,
                        evidence,
                        debug,
                        _context_score(text, start, end),
                    )
                chain = re.match(r"\.(find|update|update_or_create)[ \t]*\(", text[end : end + 40])
                if syntax:
                    output.append(_make(text, path, mode, "parse", [], evidence, start, end, 6, debug))
                if not chain:
                    continue
                method = chain[1]
                argstart = end + chain.end() - 1
            elif obj in expressions and method in ("find", "update", "update_or_create"):
                path, mode, evidence, debug, origin = expressions[obj]
                argstart = event.end() - 1
            else:
                continue
            try:
                args, end, _ = _args(text, argstart, names)
            except _BAD:
                if method == "find" and auto_id is None:
                    if part := mapping_entry(text, path, start, argstart):
                        excerpts.append(_reduced(text, part, mode, evidence, debug))
                continue
            output.append(
                _make(
                    text,
                    path,
                    mode,
                    method,
                    args,
                    [*evidence, text[start:end]],
                    start,
                    end,
                    9 + origin,
                    debug,
                    auto_id=auto_id,
                )
            )
        except _BAD:
            continue
    if not output:
        output.extend(_tables(text, names, engines))
    if syntax and not output:
        output.extend(_forwarded_parse(text, engines))
    if syntax and not output:
        for key, item in names.items():
            if re.fullmatch(
                r"(?:(?:json_?path_?)?(?:query|expr|path|expression)|\w+_json_?path)", key, re.I
            ) and (type(item.value) is str and item.value.startswith("$")):
                try:
                    mode, imports = engines["parse"]
                    # A later "possible solution" may import a different parser.
                    if imports and text.find(imports[-1]) > text.find(item.evidence[-1]):
                        mode, imports = "both", []
                    output.append(
                        _make(text, item.value, mode, "parse", [], [*imports, *item.evidence], 0, 0, 2)
                    )
                except _BAD:
                    continue
    return output or excerpts


_LOOP = re.compile(
    rf"(?m)^[ \t]*for[ \t]+(?P<path>{_NAME})(?:[ \t]*,[ \t]*(?P<expected>{_NAME}))?[ \t]+in[ \t]+(?P<table>{_NAME}):"
)
_PAIRS = re.compile(
    rf"(?P<engine>(?:{_NAME}\.){{0,3}}{_NAME})\((?P<path>{_NAME})\)\.find\((?P<data>{_NAME})\)"
)
_FUNCTION = re.compile(
    rf"(?m)^def[ \t]+(?P<function>{_NAME})\((?P<path>{_NAME})[ \t]*,[ \t]*(?P<data>{_NAME})\)[^\n:]*:"
)
_MAPPING = re.compile(
    rf"\b(?P<function>{_NAME})\((?P<table>{_NAME})\[['\"](?P<key>{_NAME})['\"]\],[ \t]*(?P<data>{_NAME})\)"
)


def _forwarded_parse(text, engines):
    """Read the first literal argument only when it is forwarded unchanged."""
    for func in list(_FUNCTION.finditer(text))[:5]:
        body = text[func.end() : func.end() + 400]
        path = func["path"]
        prefix = rf"[ \t]*\r?\n(?:[ \t]+{_NAME}[ \t]*=[ \t]*json\.loads\({func['data']}\)[ \t]*\r?\n)?"
        pattern = (
            prefix
            + rf"[ \t]+(?:(?:{_NAME}[ \t]*=[ \t]*)|(?:return[ \t]+))?(?P<parser>{_NAME}(?:\.{_NAME}){{0,2}})\({path}\)"
        )
        forwarding = re.match(pattern, body)
        if not forwarding or forwarding["parser"] not in engines:
            continue
        mode, imports = engines[forwarding["parser"]]
        for call in list(_CALL.finditer(text, func.end() + forwarding.end()))[:80]:
            if call["name"] != func["function"]:
                continue
            try:
                raw = _fragment(text, call.end() - 1)
                node = _ast("f" + raw)
                if len(node.args) != 2 or node.keywords:
                    continue
                query = literal(node.args[0])
                if type(query) is not str:
                    continue
                end = call.end() - 1 + len(raw)
                evidence = [*imports, func[0], forwarding[0].strip(), text[call.start() : end]]
                yield _make(text, query, mode, "parse", [], evidence, call.start(), end, 3)
            except _BAD:
                continue


def _tables(text, names, engines):
    """Read a literal path table only with an explicit, unchanged path/data call."""
    proposals = []
    bindings = {}
    for assignment in _ASSIGN.finditer(text):
        bindings.setdefault(assignment["name"], []).append(assignment.start())

    def declared(name, before):
        return name in bindings and len(bindings[name]) == 1 and bindings[name][0] < before

    def candidate(path, data, engine, proof, sequence, failing):
        if type(path) is not str or engine not in engines or data not in names:
            return
        mode, evidence = engines[engine]
        repeated = ("`" + path + "`") in text or ("# parser: " + path) in text
        try:
            plan = _make(
                text,
                path,
                mode,
                "find",
                [names[data]],
                [*evidence, *proof],
                sequence,
                len(text),
                6 if failing else 4 if repeated else 1,
            )
            proposals.append(plan)
        except _BAD:
            return

    # Never interpret the loop body. The direct form has to be visible
    # straight after its header, with the loop variable as the path.
    for loop in list(_LOOP.finditer(text))[:6]:
        table = names.get(loop["table"])
        if (
            not table
            or not declared(loop["table"], loop.start())
            or type(table.value) not in (tuple, list)
            or len(table.value) > 20
        ):
            continue
        line = text[loop.end() : loop.end() + 256].strip().partition("\n")[0]
        pair = _PAIRS.search(line)
        if (
            not pair
            or not declared(pair["data"], loop.start())
            or pair["path"] != loop["path"]
            or "=" in line.split(pair[0])[0].partition("=")[2]
        ):
            continue
        for i, entry in enumerate(table.value):
            if loop["expected"]:
                if type(entry) not in (tuple, list) or len(entry) != 2:
                    continue
                entry = entry[0]
            if type(entry) is not str:
                continue
            proof = [*table.evidence, loop[0].strip(), pair[0]]
            failed = any(
                any(quote + entry + quote in line for quote in ("'", '"')) and _FAILURE.search(line)
                for snippet in table.evidence
                for line in snippet.splitlines()
            )
            candidate(entry, pair["data"], pair["engine"], proof, i, failed)
    # A named helper is identifiable only when the path and data are
    # directly forwarded, with no computation of either argument.
    for func in list(_FUNCTION.finditer(text))[:5]:
        body = text[func.end() : func.end() + 260]
        pair = _PAIRS.search(body)
        if (
            not pair
            or pair["path"] != func["path"]
            or pair["data"] != func["data"]
            or not re.fullmatch(
                r"[\s]*(?:try:\s*)?(?:return\s+|[\w]+\s*=\s*)?(?:\[[\w.]+ for \w+ in )?",
                body[: pair.start()],
            )
        ):
            continue
        for call in list(_MAPPING.finditer(text))[:20]:
            table = names.get(call["table"])
            if (
                not declared(call["data"], call.start())
                or not declared(call["table"], call.start())
                or call["function"] != func["function"]
                or not table
                or type(table.value) is not dict
            ):
                continue
            path = table.value.get(call["key"])
            if type(path) is not str:
                continue
            line = next(
                (
                    line.strip()
                    for snippet in table.evidence
                    for line in snippet.splitlines()
                    if path in line
                ),
                None,
            )
            if line:
                candidate(
                    path,
                    call["data"],
                    pair["engine"],
                    [func[0], pair[0], line, call[0]],
                    call.start(),
                    bool(re.search(r"\bnot\s*$", text[max(0, call.start() - 15) : call.start()])),
                )
    return proposals


def _inline(text, syntax):
    """For prose, pair only a single labelled or fenced input with a quoted path."""
    documents = []
    labelled = []
    for fence in list(_FENCE.finditer(text))[:8]:
        try:
            raw = _fragment(text, fence.end())
            before = text[max(fence.start() - 90, 0) : fence.start()].strip()
            if re.search(
                r"(?:output|returns?|expected|results?|gives?|like for it to return)[^.\n]{0,40}$",
                before,
                re.I,
            ):
                continue
            data = _load(_ast(raw), {})
            if type(data.value) in (dict, list):
                input_item = Fragment(data.value, [raw])
                documents.append(input_item)
                if re.search(
                    r"(?i)(?:^|\n)[ \t*#-]*(?:input|payload|json|data|document|example)[^.\n]{0,46}$",
                    before,
                ):
                    after = fence.end() + len(raw)
                    gap = text[after : after + 380]
                    if re.match(
                        r"\s*```[ \t]*\r?\n[ \t]*(?:(?:attempted|my|the|sample)\s+)?(?:JSON\s*path|path|expression|query)\b",
                        gap,
                        re.I,
                    ):
                        labelled.append((input_item, after, after + len(gap)))
        except _BAD:
            continue
    output = []
    shape = (
        re.search(r"\b(?:node|wildcard|ast)\b", text, re.I)
        and re.search(r"\b(?:parse[sd]?|parser)\b", text, re.I)
        and re.search(r"\b(?:Fields|Slice|Wildcard|Index)\s*\(", text)
    )
    ext = re.search(r"jsonpath_ng\.ext\b(?!\.(?:filter|iterable|arithmetic|string))", text)
    core = re.search(r"(?m)from jsonpath_ng(?:\.parser)? import (?:jsonpath, )?parse\b", text)
    paths = list(_INLINE.finditer(text))[:14]
    if shape or labelled:
        paths.extend(
            list(re.finditer(r"(?<!`)`(?P<path>[a-zA-Z_][\w-]*[.\[][^`\r\n]{1,210})`(?!`)", text))[:14]
        )
        paths.sort(key=lambda m: m.start())
    for inline in paths:
        path = inline["path"]
        if path.endswith(("'", '"')) and inline.group()[1] == path[-1]:
            path = path[:-1]
        mode = "core" if core and not ext else "extended" if ext and not core else "both"
        evidence = [inline.group()]
        if mode != "both":
            evidence.insert(0, (core or ext).group())
        try:
            if not path.startswith("$") and (
                re.search(r"[\s/()]|(?:^|\.)py$", path) or "[" not in path and not labelled
            ):
                continue
            adjacent = [
                data
                for data, start, end in labelled
                if start <= inline.start() <= end
                and "```" not in text[start : inline.start()].partition("```")[2]
                and len(text[start : inline.start()].strip().splitlines()) <= 2
            ]
            if len(adjacent) == 1 and not syntax and not shape:
                output.append(
                    _make(text, path, mode, "find", adjacent, evidence, inline.start(), inline.end(), 4)
                )
            elif shape:
                output.append(
                    _make(text, path, mode, "nodes", [], evidence, inline.start(), inline.end(), 3)
                )
            elif syntax:
                output.append(
                    _make(text, path, mode, "parse", [], evidence, inline.start(), inline.end(), 1)
                )
            elif len(documents) == 1 and re.search(
                r"\b(?:find|missing|returns?|results?|fails?|match(?:es)?)\b", text, re.I
            ):
                output.append(
                    _make(text, path, mode, "find", documents, evidence, inline.start(), inline.end(), 1)
                )
        except _BAD:
            continue
    return output


def extract(text: str) -> list[dict]:
    if (
        re.search(r"\b(?:import|from)\s+(?:jsonpath_rw|jsonpath_rw_ext)\b", text)
        and "jsonpath_ng" not in text
    ):
        return []
    if _DIRECTION.search(text[:95]) and not _SYNTAX.search(text):
        return []
    if re.search(
        r"\b(?:performance|benchmarks?|speed)\b", text.partition("\n")[0], re.I
    ) and not _SYNTAX.search(text):
        return []
    syntax = bool(_SYNTAX.search(text)) or bool(
        re.search(r"(?im)^\s*#\s*(?:gives?\s+)?error[^\n]*\r?\n\s*(?:\w+\.)?parse\(", text)
        and re.search(r"(?i)\bsyntax\b", text)
    )
    proposals = _explicit(text, syntax)
    if not proposals:
        proposals = _inline(text, syntax)
    if not proposals:
        for examples in (projected_rows(text, lambda row: literal(_ast(row))), configured_find(text)):
            try:
                proposals.extend(_reduced(text, example) for example in examples)
            except _BAD:
                continue

    # A complete call includes the same parse attempt. Keep its phase and
    # exception information without crowding out other paths in the picker.
    def same_call(spec):
        return spec["parser"], spec["path"], spec.get("debug")

    full = {same_call(p["spec"]) for _, _, p in proposals if p["spec"]["operation"] != "parse"}
    result = []
    for _, _, plan in sorted(proposals, key=lambda p: p[:2], reverse=True):
        if plan["spec"]["operation"] == "parse" and same_call(plan["spec"]) in full:
            continue
        if not any(p["spec"] == plan["spec"] for p in result):
            result.append(plan)
            if len(result) == 4:
                break
    return result
