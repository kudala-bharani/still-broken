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
from .literals import literal, validate_value

_NAME = r"[A-Za-z_]\w{0,63}"
_PREFIX = r"^[ \t]*(?:>>>[ \t]+|>[ \t]+|In \[\d+\]:[ \t]+|\*\*|`{1,2}(?!`))?"
_ASSIGN = re.compile(_PREFIX + rf"(?P<name>{_NAME})[ \t]*=(?!=)[ \t]*", re.M)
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
_WORKING = re.compile(r"\b(?:works|succeeds|passes|workaround|works fine)\b", re.I)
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


def _args(text, begin, names):
    args = _fragment(text, begin)
    node = _ast("f" + args)
    if not isinstance(node, ast.Call) or node.keywords or len(node.args) > 2:
        raise ValueError("Only positional arguments to JSONPath operations.")
    return [_load(arg, names) for arg in node.args], begin + len(args)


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


def _make(text, path, parser, op, args, evidence, start, end, boost):
    spec = {"operation": op, "parser": parser, "path": path}
    if op not in ("parse", "nodes"):
        if len(args) != (1 if op == "find" else 2):
            raise ValueError("Missing inputs.")
        spec["data"] = args[0].value
        if op != "find":
            spec["value"] = args[1].value
    validate(spec)
    context = text[end : end + 85]
    if _FAILURE.search(context):
        boost += 4
    if _WORKING.search(context.split("\n")[0]):
        boost -= 3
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
    if parser == "both":
        scope += " The parser is unspecified, so core and extended are shown separately."
    return (boost, -start, {"spec": spec, "summary": label, "evidence": pieces, "limit": scope})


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
            for kind, pattern in enumerate((_IMPORT, _ASSIGN, _CALL))
            for m in pattern.finditer(text)
        ],
        key=lambda item: item[:2],
    )
    output = []
    for start, kind, event in events[:384]:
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
        try:
            if name in engines:
                mode, imports = engines[name]
                args, end = _args(text, event.end() - 1, names)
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
                    expressions[assignment["name"]] = (path, mode, evidence)
                chain = re.match(r"\.(find|update|update_or_create)[ \t]*\(", text[end : end + 40])
                if syntax:
                    output.append(_make(text, path, mode, "parse", [], evidence, start, end, 6))
                if not chain:
                    continue
                method = chain[1]
                argstart = end + chain.end() - 1
            elif obj in expressions and method in ("find", "update", "update_or_create"):
                path, mode, evidence = expressions[obj]
                argstart = event.end() - 1
            else:
                continue
            args, end = _args(text, argstart, names)
            output.append(
                _make(text, path, mode, method, args, [*evidence, text[start:end]], start, end, 9)
            )
        except _BAD:
            continue
    if syntax and not output:
        for key, item in names.items():
            if re.fullmatch(r"(?:json_?path_?)?(?:query|expr|path|expression)", key, re.I) and (
                type(item.value) is str and item.value.startswith("$")
            ):
                try:
                    mode, imports = engines["parse"]
                    output.append(
                        _make(text, item.value, mode, "parse", [], [*imports, *item.evidence], 0, 0, 2)
                    )
                except _BAD:
                    continue
    return output


def _inline(text, syntax):
    """For prose, pair only a single labelled or fenced input with a quoted path."""
    documents = []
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
                documents.append(Fragment(data.value, [raw]))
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
    for inline in list(_INLINE.finditer(text))[:14]:
        path = inline["path"]
        if path.endswith(("'", '"')) and inline.group()[1] == path[-1]:
            path = path[:-1]
        mode = "core" if core and not ext else "extended" if ext and not core else "both"
        evidence = [inline.group()]
        if mode != "both":
            evidence.insert(0, (core or ext).group())
        try:
            if shape:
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
    if _DIRECTION.search(text[:95]) and not _SYNTAX.search(text):
        return []
    syntax = bool(_SYNTAX.search(text))
    proposals = _explicit(text, syntax)
    if not proposals:
        proposals = _inline(text, syntax)
    result = []
    for _, _, plan in sorted(proposals, key=lambda p: p[:2], reverse=True):
        if not any(p["spec"] == plan["spec"] for p in result):
            result.append(plan)
            if len(result) == 4:
                break
    return result
