"""Recover small, explicit pydash calls from mixed prose and Python examples.

The Python parser is used only to recognize the structure of isolated expressions.
No statement, name, attribute or function from a report is executed.
"""

from __future__ import annotations

import ast
import json
import re

from .literals import literal, validate_value

_BAD_TOPIC = re.compile(
    r"\b(?:security|vulnerabilit\w*|cve-\d+|ghsa-|exploit\w*|malicious|bypass|"
    r"prototype pollution|path traversal|arbitrary (?:file|code)|denial of service|redos|"
    r"remote code execution|injection attack|privilege escalation)\b",
    re.I,
)
_NON_RUNTIME = re.compile(
    r"\b(?:(?:type|return) annotations?|type (?:hints?|checker|checking)|pylance|mypy|"
    r"feature request|documentation only|overloads?|type inference|"
    r"would you be open to (?:a )?(?:pr|pull request))\b",
    re.I,
)
_IDENTIFIER = r"[a-zA-Z_]\w{0,48}"
_CALL = re.compile(rf"(?<![.\w])(?:(?P<owner>{_IDENTIFIER})\s*\.\s*)?(?P<name>{_IDENTIFIER})\s*\(")
_ASSIGN = re.compile(rf"(?P<name>{_IDENTIFIER})\s*(?::\s*[\w\[\], .]{{1,90}})?=(?!=)\s*")
_MODIFY = re.compile(rf"({_IDENTIFIER})\s*(?:\[|\.\w+\s*(?:\(|=)|[+*/%&|^-]=)")
_IMPORT = re.compile(rf"import\s+(pydash|types|collections)(?:\s+as\s+({_IDENTIFIER}))?")
_FROM = re.compile(
    r"from\s+(pydash(?:\.(?:arrays|collections|numerical|objects|predicates|strings))?|types|collections)"
    r"\s+import\s+(.+)"
)
_SYMBOL = re.compile(rf"({_IDENTIFIER})(?:\s+as\s+({_IDENTIFIER}))?")
_RAISING = re.compile(
    rf"def\s+({_IDENTIFIER})\(\s*({_IDENTIFIER})\s*,\s*({_IDENTIFIER})\s*\):"
    r"[ \t]*\r?\n[ \t]+raise RuntimeError\((?:'[^'\\\n]{0,96}'|\"[^\"\\\n]{0,96}\")?\)[ \t]*(?=\r?\n|$)"
)
_TRANSFORM = re.compile(
    rf"def\s+({_IDENTIFIER})\(\s*({_IDENTIFIER})\s*,\s*\*\s*(,?)\s*({_IDENTIFIER})\s*\):"
    r"[ \t]*\r?\n[ \t]+return[ \t]+([^#\n\r]{1,150})(?=\r?\n|$)"
)
_FALSE_COMPARATOR = re.compile(
    rf"class[ \t]+({_IDENTIFIER}):\s+def __bool__\(self\):\s+return False\s+"
    rf"def __call__\(self,\s*({_IDENTIFIER}),\s*({_IDENTIFIER})\):\s+"
    r"return\s+\3\s*-\s*\2[ \t]*(?=\r?\n|$)"
)
_BUILTINS = {"len": "length", "type": "type", "int": "integer", "bool": "truth", "abs": "absolute"}
# Bare names likely to refer to builtins, methods on unrelated objects, or the stdlib.
_AMBIGUOUS = set(
    "get has keys values size head last eq clean compact lines floor ceil mean median variance "
    "clamp includes range zip sum map min max slice round".split()
)
_CATCH = (SyntaxError, ValueError, TypeError, RecursionError, OverflowError)
_MAX = 1536
_PAIRS = {"(": ")", "[": "]", "{": "}"}


def _end(text: str, start: int) -> int:
    """Find one balanced expression with conservative lexical limits before parsing."""
    stack = []
    quote = ""
    escaped = False
    for i in range(start, min(len(text), start + _MAX)):
        ch = text[i]
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            elif ch in "\r\n":
                break
        elif ch in "'\"":
            if text.startswith(ch * 3, i):
                break
            quote = ch
        elif ch in _PAIRS:
            if len(stack) >= 14:
                break
            stack.append(_PAIRS[ch])
        elif ch in ")]}":
            if not stack or stack.pop() != ch:
                break
            if not stack:
                return i + 1
        elif ch in "#;`\x00\\":
            break
    raise ValueError("Unbalanced or unsupported expression.")


def _parse(source: str):
    if not 1 <= len(source) <= _MAX or source.count("(") + source.count("[") + source.count("{") > 120:
        raise ValueError("Use a smaller expression.")
    if re.search(r"(?:^|[^\w])(?:[rbu]*f|[rbu]*t|[ft]r)['\"]", source, re.I):
        raise ValueError("Interpolation is not supported.")
    tree = ast.parse(source, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 400:
        raise ValueError("Use a smaller expression.")
    return tree.body


def _encode(value):
    if type(value) is tuple:
        return {"$kind": "tuple", "data": [_encode(x) for x in value]}
    if type(value) is list:
        return [_encode(x) for x in value]
    if type(value) is dict:
        if any(k.startswith("$") for k in value):
            raise ValueError("Reserved input marker.")
        return {k: _encode(v) for k, v in value.items()}
    return value


def _callback(node):
    """Recognize a few exact signatures as labels for fixed worker operations."""
    args = node.args
    if args.posonlyargs or args.defaults or args.kwonlyargs or args.vararg or args.kwarg:
        raise ValueError("Unsupported callback signature.")
    names = [a.arg for a in args.args]
    expr = ast.unparse(node.body)
    if len(names) == 1:
        a = names[0]
        if expr == a:
            return "identity"
        if expr == f"{a} is not None":
            return "not_none"
        if expr == f"{a} % 2 == 0":
            return "even"
    if len(names) == 2 and names[0] != names[1]:
        a, b = names
        if expr == "None":
            return "fallback"
        if expr == "True":
            return "true"
        if expr == f"{a} + {b}":
            return "plus"
        if expr == f"{a} - {b}":
            return "ascending"
        if expr == f"{b} - {a}":
            return "descending"
        if "type" not in names and expr == f"type({a}) is type({b}) and {a} == {b}":
            return "strict"
    raise ValueError("Only predefined callback shapes are supported.")


def _expected(suffix: str, asserted: bool, following: str):
    """Accept explicit assertions or a nearby unambiguous expected-literal comment."""
    pattern = r"\s*(?:==|is\b)\s*(.+)" if asserted else r".*?#[^#\n]*?\bexpected\s*:?\s+(.+)"
    match = re.match(pattern, suffix, re.I)
    if not match and not asserted:
        next_line, _, rest = following.partition("\n")
        if re.match(r"\s*#\s*actual\s*:", next_line, re.I):
            next_line = rest.partition("\n")[0]
        match = re.match(r"\s*#\s*expected\s*:?\s+(.+)", next_line, re.I)
    if not match:
        return None
    source = match.group(1).strip().strip("`")
    if len(source) > _MAX:
        return None
    try:
        if source.startswith(("[", "(", "{")):
            stop = _end(source, 0)
            if re.match(r",\s*(?:actually|as with)\b", source[stop:], re.I):
                source = source[:stop]
        node = _parse(source)
        if isinstance(node, ast.Tuple) and not source.startswith("("):
            return None
        value = _encode(literal(node))
        validate_value(value)
        if len(json.dumps(value, ensure_ascii=False).encode()) > 1024:
            return None
        return {"value": value, "evidence": match.group(0).strip()}
    except _CATCH:
        return None


class _Reader:
    def __init__(self, names):
        self.names = names
        self.modules = {"pydash": ""}
        self.symbols = {}
        self.constructors = {}
        self.adders = {}
        self.dash = set()
        self.values = {}
        self.shadowed = set()

    def invalidate(self, line):
        # A source binding is evidence only until the report changes the object.
        if match := _MODIFY.match(line):
            self.values.pop(match.group(1), None)
        if match := re.match(rf"(?:del|for)\s+({_IDENTIFIER})\b", line):
            self._shadow(match.group(1))

    def _shadow(self, name):
        for mapping in (self.values, self.modules, self.symbols, self.constructors, self.adders):
            mapping.pop(name, None)
        self.dash.discard(name)
        for key in list(self.constructors):
            if key.startswith(name + "."):
                del self.constructors[key]
        self.shadowed.add(name)

    def imported(self, line):
        if match := _IMPORT.fullmatch(line):
            module, alias = match.groups()
            alias = alias or module
            self._shadow(alias)
            if module == "pydash":
                self.modules[alias] = line
            else:
                symbols = ("MappingProxyType", "SimpleNamespace") if module == "types" else ("UserDict",)
                for symbol in symbols:
                    self.constructors[alias + "." + symbol] = (symbol, line)
            return
        if match := _FROM.fullmatch(line):
            module, names = match.groups()
            for token in names.strip("()").split(","):
                if not (p := _SYMBOL.fullmatch(token.strip())):
                    continue
                name, alias = p.groups()
                alias = alias or name
                self._shadow(alias)
                if module == "pydash" and name in ("py_", "_"):
                    self.modules[alias] = line
                    self.dash.add(alias)
                elif module.startswith("pydash") and name in self.names:
                    self.symbols[alias] = (name, line)
                elif (module, name) in {
                    ("types", "MappingProxyType"),
                    ("types", "SimpleNamespace"),
                    ("collections", "UserDict"),
                }:
                    self.constructors[alias] = (name, line)
            return
        # Do not mistake a similarly named function from a different import for pydash.
        symbols = line.split(" import ")[-1] if line.startswith("from ") else line[7:]
        for item in symbols.split(","):
            self._shadow(item.strip().split(" as ")[-1].split(".")[0])

    def resolve(self, owner, name):
        if owner:
            if owner in self.dash and name + "_" in self.names:
                name += "_"
            if owner in self.modules and name in self.names:
                return name, self.modules[owner]
            return None
        if name in self.symbols:
            return self.symbols[name]
        if name in self.names and name not in _AMBIGUOUS and name not in self.shadowed:
            return name, ""
        return None

    def argument(self, node, evidence):
        if isinstance(node, ast.Name):
            if node.id in self.values:
                value, proof = self.values[node.id]
                evidence.extend(proof)
                return value
            if node.id in _BUILTINS and node.id not in self.shadowed:
                return {"$fn": _BUILTINS[node.id]}
        if isinstance(node, ast.Lambda):
            key = _callback(node)
            if key == "strict" and "type" in self.shadowed:
                raise ValueError("Redefined type helper.")
            return {"$fn": key}
        if isinstance(node, ast.Call):
            ctor = ast.unparse(node.func)
            if ctor in self.constructors and not node.args:
                symbol, proof = self.constructors[ctor]
                evidence.append(proof)
                if symbol == "false_descending" and not node.keywords:
                    return {"$fn": symbol}
                if symbol == "SimpleNamespace":
                    values = {kw.arg: literal(kw.value) for kw in node.keywords}
                    if None not in values and len(values) == len(node.keywords):
                        return {"$kind": "namespace", "data": _encode(values)}
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                owner, op = node.func.value.id, node.func.attr
                if (
                    owner in self.modules
                    and op in ("partial", "partial_right")
                    and len(node.args) == len(node.keywords) == 1
                ):
                    if isinstance(node.args[0], ast.Name) and node.args[0].id in self.adders:
                        keyword, proof = self.adders[node.args[0].id]
                        if node.keywords[0].arg == keyword:
                            evidence.append(proof)
                            return {
                                "$fn": "partial_add",
                                "increment": literal(node.keywords[0].value),
                                "right": op == "partial_right",
                            }
            if node.keywords:
                raise ValueError("Use a supported constructor.")
            if ctor == "range" and ctor not in self.shadowed and 1 <= len(node.args) <= 3:
                return {"$kind": "range", "data": [literal(n) for n in node.args]}
            if ctor in self.constructors and len(node.args) == 1:
                symbol, proof = self.constructors[ctor]
                if symbol not in ("MappingProxyType", "UserDict"):
                    raise ValueError("Use a supported mapping.")
                evidence.append(proof)
                kind = "proxy" if symbol == "MappingProxyType" else "userdict"
                return {"$kind": kind, "data": self.argument(node.args[0], evidence)}
            if ctor in ("list", "tuple") and ctor not in self.shadowed and len(node.args) <= 1:
                data = literal(node.args[0]) if node.args else []
                if type(data) in (list, tuple):
                    return _encode(list(data) if ctor == "list" else tuple(data))
        names = dict.fromkeys(part.id for part in ast.walk(node) if isinstance(part, ast.Name))
        bindings = {}
        for name in names:
            if name in self.values:
                value, proof = self.values[name]
                bindings[name] = value
                evidence.extend(proof)
        return _encode(literal(node, bindings))

    def assign(self, text, pos, match):
        name = match.group("name")
        self._shadow(name)
        start = pos + match.end()
        stop = text.find("\n", start)
        stop = len(text) if stop < 0 else stop
        rhs = text[start:stop].strip()
        if not rhs or len(rhs) > _MAX:
            return
        if rhs[0] in _PAIRS:
            stop = _end(text, start)
            tail = text[stop:].split("\n", 1)[0].strip()
            if tail and not tail.startswith(("#", "`")):
                return
            rhs = text[start:stop]
        else:
            rhs = rhs.rstrip("`")
        proof = []
        value = self.argument(_parse(rhs), proof)
        validate_value(value)
        snippet = text[pos:stop].strip()
        if sum(map(len, proof)) + len(snippet) <= _MAX:
            self.values[name] = (value, [*proof, snippet])

    def definition(self, text, pos):
        fragment = text[pos : pos + 400]
        if match := re.match(rf"(?:def|class)\s+({_IDENTIFIER})", fragment):
            self._shadow(match.group(1))
        if match := _FALSE_COMPARATOR.match(fragment):
            name, a, b = match.groups()
            if len({a, b, "self"}) == 3:
                self.constructors[name] = ("false_descending", match.group(0))
        if match := _TRANSFORM.match(fragment):
            name, arg, kwonly, other, expr = match.groups()
            expr = expr.strip()
            if kwonly and arg != other and re.fullmatch(rf"{arg}\s*\+\s*{other}", expr):
                self.adders[name] = (other, match.group(0))
            elif not kwonly and "int" not in self.shadowed and "isinstance" not in self.shadowed:
                pattern = (
                    rf"{arg}\s*\*\s*(-?\d{{1,3}})\s+if\s+isinstance\(\s*{arg}\s*,\s*int\)\s+else\s+None"
                )
                if found := re.fullmatch(pattern, expr):
                    value = {"$fn": "scale_int", "factor": int(found.group(1))}
                    self.values[name] = (value, [match.group(0)])
        if match := _RAISING.match(fragment):
            name, left, right = match.groups()
            if left != right and "RuntimeError" not in self.shadowed:
                self.values[name] = ({"$fn": "raise"}, [match.group(0)])

    def candidate(self, source, resolved, validate):
        name, proof = resolved
        evidence = [proof] if proof else []
        call = _parse(source)
        if not isinstance(call, ast.Call) or len(call.args) + len(call.keywords) > 12:
            raise ValueError("Unsupported call.")
        args = [self.argument(a, evidence) for a in call.args]
        kwargs = {a.arg: self.argument(a.value, evidence) for a in call.keywords}
        if None in kwargs or len(kwargs) != len(call.keywords):
            raise ValueError("Use explicit, distinct keyword arguments.")
        spec = {"function": name, "args": args, "kwargs": kwargs}
        validate(spec)
        evidence = list(dict.fromkeys([*evidence, source]))
        if sum(map(len, evidence)) > _MAX:
            raise ValueError("Example requires too much surrounding context.")
        return {
            "spec": spec,
            "evidence": evidence,
            "summary": f"Check the return value or exception from pydash.{name} with the supplied inputs.",
            "limit": "This checks one isolated call. It does not run surrounding application code or compare side effects.",
        }


def proposals(text: str, signatures: dict, validate) -> list[dict]:
    if not isinstance(text, str) or not 1 <= len(text) <= 32_000 or "\0" in text:
        return []
    if _BAD_TOPIC.search(text) or _NON_RUNTIME.search(text.strip()[:350]):
        return []
    reader = _Reader(signatures)
    results = []
    seen = set()
    cursor = 0
    attempts = 0
    skip_block = False
    in_block = False
    for physical in text.splitlines(keepends=True):
        start = cursor
        cursor += len(physical)
        line = physical.strip()
        if line.startswith(("```", "~~~")):
            in_block = not in_block
            skip_block = in_block and line[3:].strip().lower() not in {
                "",
                "py",
                "python",
                "python3",
                "pycon",
                "ipython",
            }
            reader.values.clear()
            continue
        if skip_block or not line or line.startswith("#"):
            continue
        line = re.sub(r"^(?:>>>\s*|>\s+)", "", line)
        if not line:
            continue
        pos = start + physical.index(line)
        if line.startswith(("from ", "import ")):
            declaration, delim, remaining = line.partition(";")
            reader.imported(declaration.split("#", 1)[0].strip())
            if not delim or not remaining.strip():
                continue
            line = remaining.strip()
            pos += len(declaration) + 1 + len(remaining) - len(remaining.lstrip())
        if line.startswith(("def ", "class ")):
            reader.definition(text, pos)
            continue
        reader.invalidate(line)
        if assigned := _ASSIGN.match(line):
            try:
                reader.assign(text, pos, assigned)
            except _CATCH:
                pass
        for match in _CALL.finditer(line):
            resolved = reader.resolve(match.group("owner"), match.group("name"))
            if not resolved:
                continue
            prefix = line[: match.start()].strip()
            if prefix.endswith("`"):
                prefix = ""
            if match.group("owner") and re.fullmatch(
                r"(?:(?:when )?i (?:call|run|try|use)|calling|running|example:|repro:|reproduction:)",
                prefix,
                re.I,
            ):
                prefix = ""
            if prefix and not re.fullmatch(rf"(?:assert\s*|(?:{_IDENTIFIER})\s*=\s*|print\(\s*)", prefix):
                continue
            if attempts >= 48:
                return results
            attempts += 1
            begin = pos + match.start()
            try:
                stop = _end(text, pos + match.end() - 1)
                suffix, _, after = text[stop:].partition("\n")
                if suffix.lstrip().startswith((".", "(", "[", "+", "-", "*", "/", "%")):
                    continue
                source = text[begin:stop]
                proposal = reader.candidate(source, resolved, validate)
                fingerprint = json.dumps(proposal["spec"], ensure_ascii=False, separators=(",", ":"))
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)
                expected = _expected(suffix, prefix == "assert", after)
                if expected and sum(map(len, proposal["evidence"])) + len(expected["evidence"]) <= _MAX:
                    proposal["expected"] = expected
                results.append(proposal)
                if len(results) == 4:
                    return results
            except _CATCH:
                continue
    return results
