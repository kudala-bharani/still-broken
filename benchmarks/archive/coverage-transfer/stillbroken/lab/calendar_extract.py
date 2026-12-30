"""Recognize dateutil examples by syntax, without importing or running report code."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import re
import tokenize
import warnings

from .calendar_cases import FIELDS, FREQUENCIES, METHODS, PARSERS, WEEKDAYS, validate
from .jsonpath_extract import _fragment
from .literals import literal, validate_value

_BAD = (
    TypeError,
    ValueError,
    OverflowError,
    RecursionError,
    KeyError,
    IndexError,
    SyntaxError,
    tokenize.TokenError,
)
_LEADER = re.compile(r"^\s*(?:(?:>>>|\.\.\.|>|In \[\d+\]:|\.{3}:)\s+)?")
_REFERENCE = re.compile(r"^(?:from |import |assert |print\(|[A-Za-z_]\w{0,60}\s*(?:[.=(+-]|:\s*\w+ *=))")
_INLINE = re.compile(r"(?<!`)`([^`\r\n]{4,768})`(?!`)")
_PARSER_CALL = re.compile(
    r"(?<![\w.])(?:(?:dateutil\.)?parser\.)?(?:parse|isoparse|parse_isodate|parse_isotime|parse_tzstr)\s*\("
)
_FAILURE = re.compile(
    r"\b(?:fails?|expected|bug|broken|error|incorrect\w*|unexpected|problem|wrong|issue|raises|doesn.t|does not|regression)\b",
    re.I,
)
_WORKING = re.compile(r"\b(?:works|working|correct|workaround|succeeds|as expected)\b", re.I)
_SUGGESTION = re.compile(
    r"^(?:\[?(?:feature(?: request)?|enhancement|proposal|docs?|typing)\b|(?:please )?(?:add|support for|how (?:to|do|can)))",
    re.I,
)
_CALLS = {
    **{v: v for v in ("parse", "isoparse", "isoparser", "parserinfo")},
    **{"parser." + v: v for v in ("parse", "isoparse", "isoparser", "parserinfo")},
    **{"dateutil.parser." + v: v for v in ("parse", "isoparse", "isoparser", "parserinfo")},
    "relativedelta": "relativedelta",
    "relativedelta.relativedelta": "relativedelta",
    "dateutil.relativedelta.relativedelta": "relativedelta",
    "rrule": "rrule",
    "rrule.rrule": "rrule",
    "dateutil.rrule.rrule": "rrule",
    "rrulestr": "rrulestr",
    "rrule.rrulestr": "rrulestr",
    "dateutil.rrule.rrulestr": "rrulestr",
}


def _require(valid):
    if not valid:
        raise ValueError("Use explicit calendar inputs.")


def _statement(source):
    if len(source) > 2304 or len(re.findall(r"[-+~*/&|%]", source)) > 100:
        raise ValueError("Reduce the calendar example.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        return ast.parse(source, mode="exec")


def _statements(text):
    """Bounded REPL, code block and inline statements with literal source spans."""
    lines = text.splitlines(keepends=True)
    count = 0
    skip = 0
    for i, raw in enumerate(lines[:1200]):
        if i < skip or count > 260:
            continue
        line = _LEADER.sub("", raw).strip()
        if not line or line.startswith(("#", "Traceback", "File ", "```", "~~~")):
            continue
        # Never substitute an earlier literal after a local definition,
        # deletion, augmented assignment or unsupported destructuring write.
        hidden = re.match(r"(?:async\s+def|def|class|del)\s+([A-Za-z_]\w{0,62})\b", line)
        if hidden:
            yield None, hidden[1]
            continue
        if _REFERENCE.match(line):
            count += 1
            source = line
            for j in range(i, min(i + 9, len(lines))):
                if j > i:
                    follow = re.sub(r"^\s*(?:\.\.\.|>|\.{3}:)[ \t]", "", lines[j]).rstrip("\r\n")
                    source += "\n" + follow
                try:
                    tree = _statement(source)
                except SyntaxError as e:
                    if any(
                        detail in str(e)
                        for detail in (
                            "was never closed",
                            "unexpected EOF",
                            "unterminated triple-quoted string",
                        )
                    ):
                        continue
                    break
                except _BAD:
                    break
                if len(tree.body) <= 8:
                    for statement in tree.body:
                        yield statement, "".join(lines[i : j + 1]).strip()
                skip = j + 1
                break
            if skip > i:
                continue
        if re.match(r"^[A-Za-z_]\w*\s*(?:[+*/-]?=|:)(?!=)", line):
            # A nonliteral or malformed reassignment must still expire an
            # earlier value with this name.
            yield None, line
            continue
        inline = list(_INLINE.finditer(raw))[:5]
        for match in inline:
            try:
                for statement in _statement(match[1]).body[:3]:
                    if isinstance(statement, (ast.Expr, ast.Assign)):
                        yield statement, match[0]
            except _BAD:
                continue
        if inline or re.search(r"(?i)\b(?:expected|should (?:return|produce)|output|workaround)\b", line):
            continue
        # Inline calls in prose without code delimiters.
        for match in list(_PARSER_CALL.finditer(line))[:3]:
            try:
                end = match.end() - 1
                part = match[0][:-1] + _fragment(line, end)
                tree = _statement(part)
                if len(tree.body) == 1:
                    yield tree.body[0], part
            except _BAD:
                continue


@dataclass
class Bound:
    value: object
    proof: list[str]


@dataclass
class Recipe:
    spec: dict


@dataclass(frozen=True)
class ParserInfo:
    fields: dict


@dataclass(frozen=True)
class Constant:
    name: str


def _day_argument(value):
    if type(value) is int:
        return value
    _require(type(value) is Constant)
    return value.name


@dataclass
class Reader:
    names: dict[str, Bound]
    aliases: dict[str, tuple[str, str]]
    proof: list[str]

    def symbol(self, node):
        if isinstance(node, ast.Name):
            name = node.id
            if name in self.aliases:
                qualified, source = self.aliases[name]
                self.proof.append(source)
                return qualified
            return name if name not in self.names else ""
        if isinstance(node, ast.Attribute):
            left = self.symbol(node.value)
            return left + "." + node.attr if left else ""
        return ""

    def read(self, node, depth=0):
        _require(depth <= 8)
        if isinstance(node, ast.Name) and node.id in self.names:
            item = self.names[node.id]
            self.proof.extend(item.proof)
            return item.value
        if isinstance(node, ast.Attribute) and node.attr in FIELDS:
            return self.projection(node.value, node.attr, depth + 1)
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = self.symbol(node)
            if name in ("timezone.utc", "datetime.timezone.utc", "datetime.UTC"):
                return timezone.utc
            short = name.rsplit(".", 1)[-1]
            if short in WEEKDAYS + FREQUENCIES and name in {
                short,
                "rrule." + short,
                "relativedelta." + short,
                "dateutil.rrule." + short,
                "dateutil.relativedelta." + short,
            }:
                return Constant(short)
        if isinstance(node, (ast.Tuple, ast.List)):
            _require(len(node.elts) <= 32)
            return [self.read(a, depth + 1) for a in node.elts]
        if isinstance(node, ast.Dict):
            data = {}
            _require(len(node.keys) <= 16)
            for k, v in zip(node.keys, node.values, strict=True):
                key = literal(k)
                _require(type(key) is str and key not in data)
                # Dicts in report code are numeric time zone maps only. Do not
                # let a literal dict masquerade as a date or parser constructor.
                data[key] = self.read(v, depth + 1)
                _require(type(data[key]) is int)
            return data
        if isinstance(node, ast.Call):
            return self.call(node, depth + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            left, right = self.read(node.left, depth + 1), self.read(node.right, depth + 1)
            side = "subtract" if isinstance(node.op, ast.Sub) else "add"
            if isinstance(left, Recipe) and side == "add":
                left, right = right, left
                side = "left_add"
            _require(
                isinstance(right, Recipe)
                and right.spec.get("operation") == "relativedelta"
                and "base" not in right.spec
            )
            return Recipe({**right.spec, "apply": side, "base": left})
        return literal(node)

    def projection(self, source, field, depth):
        obj = self.read(source, depth)
        _require(isinstance(obj, Recipe) and "observe" not in obj.spec)
        return Recipe({**obj.spec, "observe": field})

    def call(self, node, depth):
        _require(len(node.args) <= 10 and len(node.keywords) <= 17 and depth <= 8)
        name = self.symbol(node.func)
        # Transparent wrappers describe a readout. No report format strings
        # or loop bodies are interpreted by this reader.
        if name in ("print", "list", "repr", "str", "tuple", "pprint"):
            _require(len(node.args) == 1 and not node.keywords)
            return self.read(node.args[0], depth)
        args = [self.read(arg, depth) for arg in node.args]
        opts = {}
        for keyword in node.keywords:
            _require(keyword.arg and keyword.arg not in opts)
            opts[keyword.arg] = self.read(keyword.value, depth)
        if name in ("datetime", "datetime.datetime", "datetime.date", "date"):
            constructor = date if name in ("date", "datetime.date") else datetime
            _require(all(type(a) is int for a in args))
            _require(
                all(type(v) is int or (k == "tzinfo" and type(v) is timezone) for k, v in opts.items())
            )
            _require("fold" not in opts)
            return {constructor.__name__: constructor(*args, **opts).isoformat()}
        if name in ("datetime.timezone", "timezone"):
            _require(len(args) == 1 and type(args[0]) is timedelta and not opts)
            return timezone(args[0])
        if name in ("datetime.timedelta", "timedelta"):
            _require(all(type(x) is int and abs(x) <= 86400 for x in args + list(opts.values())))
            return timedelta(*args, **opts)
        day = name.split(".")[-1]
        if day in WEEKDAYS:
            _require(
                self.read(node.func, depth) == Constant(day)
                and len(args) == 1
                and not opts
                and type(args[0]) is int
            )
            return Constant(f"{day}({args[0]})")
        op = _CALLS.get(name)
        if op == "parserinfo":
            _require(
                not args
                and opts.keys() <= {"dayfirst", "yearfirst"}
                and all(type(v) is bool for v in opts.values())
            )
            return ParserInfo(opts)
        if op == "isoparser":
            _require(len(args) <= 1 and set(opts) <= {"sep"} and not (args and opts))
            return ("iso", {"sep": args[0]} if args else opts)
        if name in {"parser.parser", "dateutil.parser.parser"}:
            _require(len(args) <= 1 and opts.keys() <= {"info"} and not (args and opts))
            info = args[0] if args else opts.get("info")
            return ("general", {} if info is None else {"parserinfo": info})
        if isinstance(node.func, ast.Attribute) and not op:
            method = node.func.attr
            if method in METHODS:
                _require(not args and not opts)
                return self.projection(node.func.value, method, depth)
            if method == "normalized":
                obj = self.read(node.func.value, depth)
                _require(isinstance(obj, Recipe) and not args and not opts)
                _require(obj.spec.get("operation") == "relativedelta" and "base" not in obj.spec)
                return Recipe({**obj.spec, "normalize": True})
            if method in ("after", "before", "between"):
                obj = self.read(node.func.value, depth)
                _require(isinstance(obj, Recipe) and obj.spec["operation"] in ("rrule", "rrulestr"))
                _require("query" not in obj.spec and opts.keys() <= {"inc"})
                size = 2 if method == "between" else 1
                if len(args) == size + 1:
                    _require("inc" not in opts)
                    opts["inc"] = args.pop()
                query = {"method": method, "inclusive": opts.get("inc", False), "dates": args}
                return Recipe({**obj.spec, "query": query})
            if method in PARSERS:
                existing = self.read(node.func.value, depth)
                _require(type(existing) is tuple and len(existing) == 2)
                _require((existing[0] == "general") == (method == "parse"))
                _require(not opts.keys() & existing[1].keys())
                opts.update(existing[1])
                op = method
        if op in PARSERS:
            if op == "parse" and len(args) == 2:
                _require(name in _CALLS and "parserinfo" not in opts)
                if (info := args.pop()) is not None:
                    opts["parserinfo"] = info
            _require(len(args) <= 1 and not (args and "timestr" in opts))
            if op == "parse" and "parserinfo" in opts:
                info = opts.pop("parserinfo")
                if info is not None:
                    _require(type(info) is ParserInfo)
                    opts["parserinfo"] = info.fields
            text = args[0] if args else opts.pop("timestr")
            return Recipe({"operation": op, "text": text, "options": opts})
        if op == "relativedelta":
            if not args and "dt1" in opts and "dt2" in opts:
                args = [opts.pop("dt1"), opts.pop("dt2")]
            if args:
                _require(len(args) == 2 and not opts)
                return Recipe({"operation": op, "difference": args})
            if "weekday" in opts:
                opts["weekday"] = _day_argument(opts["weekday"])
            return Recipe({"operation": op, "fields": opts})
        if op == "rrulestr":
            _require(len(args) == 1)
            return Recipe({"operation": "rrulestr", "text": args[0], "options": opts})
        if op == "rrule":
            _require(len(args) <= 2)
            for label, x in zip(("freq", "dtstart"), args):
                _require(label not in opts)
                opts[label] = x
            freq = opts.pop("freq")
            _require(type(freq) is Constant)
            if "wkst" in opts:
                opts["wkst"] = _day_argument(opts["wkst"])
            if "byweekday" in opts:
                field = opts["byweekday"]
                opts["byweekday"] = (
                    [_day_argument(v) for v in field] if type(field) is list else _day_argument(field)
                )
            return Recipe(
                {
                    "operation": "rrule",
                    "frequency": freq.name,
                    "start": opts.pop("dtstart"),
                    "options": opts,
                }
            )
        raise ValueError("Unknown date call.")

    def process(self, statement, raw):
        if statement is None:
            self.invalidate(raw.partition("=")[0].partition(":")[0].rstrip(" +-*/\t"))
            return
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            for name in statement.names:
                if name.name == "*":
                    continue
                key = name.asname or name.name.split(".")[0]
                value = name.name if name.asname else key
                if isinstance(statement, ast.ImportFrom):
                    value = (statement.module or "") + "." + name.name
                self.names.pop(key, None)
                self.aliases[key] = (value, raw)
            return
        key = None
        if isinstance(statement, ast.AugAssign):
            if isinstance(statement.target, ast.Name):
                self.invalidate(statement.target.id)
            return
        if isinstance(statement, ast.Assign):
            if len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
                for target in statement.targets:
                    for child in ast.walk(target):
                        if isinstance(child, ast.Name):
                            self.invalidate(child.id)
                return
            key = statement.targets[0].id
        elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            key = statement.target.id
        elif isinstance(statement, ast.Assert):
            statement = ast.Expr(value=statement.test)
        elif not isinstance(statement, ast.Expr):
            return
        value = statement.value
        if isinstance(value, ast.Compare):
            value = value.left
        self.proof = []
        try:
            result = self.read(value)
            proof = list(dict.fromkeys([*self.proof, raw]))
            _require(0 < len(proof) <= 12 and sum(map(len, proof)) <= 1536)
            if isinstance(result, Recipe):
                validate(result.spec)
            elif type(result) is list and all(type(v) is Constant for v in result):
                _require(len(result) <= 12)
            elif type(result) not in (timezone, timedelta, tuple, ParserInfo, Constant):
                validate_value(result)
        except _BAD:
            if key:
                self.invalidate(key)
            return
        if key:
            self.aliases.pop(key, None)
            self.names[key] = Bound(result, proof)
        if isinstance(result, Recipe):
            return result.spec, proof

    def invalidate(self, name):
        self.names.pop(name, None)
        self.aliases[name] = ("", "")


def _proposal(spec, evidence):
    validate(spec)
    op = spec["operation"]
    if op in ("rrule", "rrulestr"):
        summary = "Generate the requested calendar occurrences"
        limit = "Compares the bounded occurrence list in order, including skipped calendar dates."
        if query := spec.get("query"):
            summary = "Query calendar occurrences with " + query["method"]
            limit = "Compares the returned occurrence, absence or list for the supplied bounds."
        if op == "rrulestr":
            limit += " Each release reads the original recurrence string."
    elif op == "relativedelta":
        summary = "Apply a calendar difference" if "base" in spec else "Compute a calendar difference"
        limit = "Compares the resulting date or the difference fields. Local time zone rules are outside this check."
    else:
        summary = "Parse the timestamp with " + op
        limit = "Compares the parsed value, offset and warning types, or the exception type."
        if op == "parse":
            limit += (
                " Unspecified fields use 2026-01-01 at midnight."
                if "default" not in spec["options"]
                else " Missing fields use the supplied default."
            )
            limit += " Two-digit years use 2026 as the reference year."
    if field := spec.get("observe"):
        summary += " and inspect " + field
        limit += " The requested field is included as observed."
        if field in ("utcoffset", "dst"):
            limit += " Offsets are reported in seconds."
    return {"spec": spec, "evidence": evidence, "summary": summary, "limit": limit}


def _reported_strings(text):
    if not _FAILURE.search(text) or not re.search(
        r"\b(?:parse|parse[rsd]|parsing|isoparse|dateutil)\b", text, re.I
    ):
        return
    if re.search(
        r"(?i)\b(?:tzinfos|ignoretz|dayfirst|yearfirst|fuzzy|parserinfo|default|dateparser)\b|(?:iso)?parse\s*\(",
        text,
    ):
        return
    op = "isoparse" if re.search(r"\bisoparse\b", text) else "parse"
    expr = re.compile(r"(?P<q>['\"`])(?P<t>[^\n'\"`]{3,100})(?P=q)")
    for match in list(expr.finditer(text))[:10]:
        s = match["t"]
        prefix = text[max(0, match.start() - 60) : match.start()].rsplit("\n", 1)[-1]
        if (
            not re.search(r"\d", s)
            or not re.search(r"[:/]|[0-9]-[0-9]|[a-zA-Z]{3,}\s+[0-9]", s)
            or re.search(r"[=(){}]|https?:", s)
        ):
            continue
        if re.search(r"\b(?:expected|instead of|returns?|output|result|should|gives?)\b", prefix, re.I):
            continue
        if re.search(
            r"(?:\b(?:parse|parsing|parser|input|fails? on|example|date|timestamp|string|isoparse)\b)",
            prefix,
            re.I,
        ):
            yield _proposal({"operation": op, "text": s, "options": {}}, [prefix + match[0]])


def extract(text):
    heading = text.strip().partition("\n")[0][:512].strip(" #")
    if _SUGGESTION.search(heading) and not _FAILURE.search(heading):
        return []
    reader = Reader({}, {}, [])
    items = []
    for i, (stmt, proof) in enumerate(_statements(text)):
        if i > 340:
            break
        try:
            result = reader.process(stmt, proof)
            if not result:
                continue
            spec, sources = result
            proposal = _proposal(spec, sources)
            tail = proof.partition("#")[2]
            priority = 4 * (
                "base" in spec or "normalize" in spec or "difference" in spec or "query" in spec
            )
            if "observe" in spec:
                priority += 3
            if _FAILURE.search(tail):
                priority += 10
            elif _WORKING.search(tail):
                priority -= 10
            if "operation" in spec and re.search(rf"\b{spec['operation']}\b", heading):
                priority += 2
            items.append((priority, -i, proposal))
        except _BAD:
            continue
    if not items:
        try:
            return list(_reported_strings(text))[:4]
        except _BAD:
            return []
    final = []
    for _, _, item in sorted(items, key=lambda x: x[:2], reverse=True):
        if not any(c["spec"] == item["spec"] for c in final):
            final.append(item)
            if len(final) == 4:
                break
    return final
