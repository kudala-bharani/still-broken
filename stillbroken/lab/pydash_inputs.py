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
    r"it(?:'ll| would) be (?:very )?useful to (?:be able to )?(?:pass|support|add|have)\b|"
    r"would you be open to (?:a )?(?:pr|pull request))\b",
    re.I,
)
_OPTIONAL_REQUEST = re.compile(
    r"\b(?:could|can|maybe|please|would|propose)\b[^.\n]{0,80}\b(?:add(?:ing)?|support|include)\b"
    r"[^.\n]{0,60}\b(?:optional (?:parameter|argument)|new option|optional flag)\b",
    re.I,
)
_FAILURE = re.compile(
    r"\b(?:traceback|assert|actual(?:ly)?\s*:|expected|unexpected|regression|broken|breaks|bug|fails?|"
    r"failure|wrong|\w*error|exception)\b",
    re.I,
)
_IDENTIFIER = r"[a-zA-Z_]\w{0,48}"
_CALL = re.compile(
    rf"(?<![.\w])(?:(?P<owner>{_IDENTIFIER}(?:\.{_IDENTIFIER})?)\s*\.\s*)?(?P<name>{_IDENTIFIER})\s*\("
)
_ASSIGN = re.compile(rf"(?P<name>{_IDENTIFIER})\s*(?::\s*[\w\[\], .]{{1,90}})?=(?!=)\s*")
_MODIFY = re.compile(rf"({_IDENTIFIER})\s*(?:\[|\.\w+\s*(?:\(|=)|[+*/%&|^-]=)")
_MODULES = {
    "arrays": (
        "chunk compact concat difference drop drop_right drop_right_while drop_while duplicates find_index "
        "find_last_index flatten flatten_deep flatten_depth head index_of initial interleave intersection last "
        "last_index_of nth pull_all_by pull_all_with slice_ sort sorted_index sorted_index_of sorted_last_index "
        "sorted_last_index_of sorted_uniq sorted_uniq_by tail take take_right take_right_while take_while "
        "union uniq uniq_by unzip unzip_with xor zip_ zip_with difference_by difference_with intersection_by "
        "intersection_with union_by union_with xor_by xor_with uniq_with"
    ),
    "collections": (
        "count_by every filter_ find find_last flat_map group_by includes key_by map_ order_by pluck reduce_ "
        "reduce_right reject size some sort_by partition"
    ),
    "numerical": (
        "add ceil clamp divide floor max_ max_by mean median min_ min_by multiply round_ std_deviation "
        "subtract sum_ variance sum_by mean_by"
    ),
    "objects": (
        "clone_deep_with clone_with defaults defaults_deep find_key find_last_key get has keys map_values merge merge_with omit pick "
        "pick_by to_dict to_list to_pairs values to_boolean to_number to_integer to_string "
        "invert invert_by omit_by"
    ),
    "predicates": (
        "eq in_range is_boolean is_dict is_empty is_equal is_equal_with is_integer is_list is_match "
        "is_match_with is_none is_number is_string is_tuple is_float is_iterable is_nan is_object is_set"
    ),
    "strings": (
        "camel_case chars chop chop_right clean count_substr deburr ends_with has_substr kebab_case lines "
        "lower_case lower_first number_format prune slugify snake_case start_case starts_with substr_left "
        "substr_left_end substr_right substr_right_end swap_case to_lower to_upper trim trim_end trim_start "
        "truncate upper_case upper_first words"
    ),
    "utilities": "conforms to_path random retry",
}
_ORIGIN = {fn: module for module, methods in _MODULES.items() for fn in methods.split()}
_IMPORT = re.compile(
    rf"import\s+(pydash(?:\.{_IDENTIFIER})?|types|collections)(?:\s+as\s+({_IDENTIFIER}))?"
)
_FROM = re.compile(rf"from\s+(pydash(?:\.{_IDENTIFIER})?|types|collections)\s+import\s+(.+)", re.S)
_SYMBOL = re.compile(rf"({_IDENTIFIER})(?:\s+as\s+({_IDENTIFIER}))?")
_RAISING = re.compile(
    rf"def\s+({_IDENTIFIER})\(\s*({_IDENTIFIER})\s*,\s*({_IDENTIFIER})\s*\):"
    r"[ \t]*\r?\n[ \t]+raise RuntimeError\((?:'[^'\\\n]{0,96}'|\"[^\"\\\n]{0,96}\")?\)[ \t]*(?=\r?\n|$)"
)
_MERGE_ARRAYS = re.compile(
    rf"def\s+({_IDENTIFIER})\(\s*({_IDENTIFIER})\s*,\s*({_IDENTIFIER})\s*\):\s+"
    r"if\s+isinstance\(\s*\2\s*,\s*list\)\s+and\s+isinstance\(\s*\3\s*,\s*list\):\s+"
    r"return\s+difference\(\s*\2\s*\+\s*\3\s*\)[ \t]*(?=\r?\n|$)"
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
    "clamp includes range zip sum map min max slice round add multiply divide subtract slugify merge partition random retry".split()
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
    # A quoted field named 'f' is data. Check string prefixes only outside
    # quoted spans, before allowing the parser to examine interpolation syntax.
    outer = re.sub(r"""(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")""", "''", source)
    if re.search(r"(?:^|[^\w])(?:[rbu]*f|[rbu]*t|[ft]r)['\"]", outer, re.I):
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


def _exact_integer(node, threshold):
    """One integer or small-base power, optionally shifted by a small integer.

    The bounds apply *before* exponentiation. In particular, neither operand
    of a power can be another power, a call, a string or a collection.
    """
    shift = 0
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        shift = literal(node.right)
        if type(shift) is not int or abs(shift) > 1_000_000:
            raise ValueError("Use a small integer offset.")
        if isinstance(node.op, ast.Sub):
            shift = -shift
        node = node.left
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        if isinstance(node.op, ast.USub):
            sign = -1
        node = node.operand
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        base, exponent = literal(node.left), literal(node.right)
        if not (type(base) is type(exponent) is int and 2 <= base <= 16 and 0 <= exponent <= 512):
            raise ValueError("Use a bounded power of a small integer.")
        number = base**exponent
    elif isinstance(node, ast.Constant) and type(node.value) is int and 0 <= node.value < 10**512:
        number = node.value
    else:
        raise ValueError("Use a literal integer.")
    value = sign * number + shift
    return value if abs(value) <= threshold else {"$kind": "integer", "data": str(value)}


def _integer_sample(node):
    if not isinstance(node, (ast.List, ast.Tuple)) or not 1 <= len(node.elts) <= 32:
        raise ValueError("Use a short sequence of exact integers.")
    items = [_exact_integer(n, 10**14) for n in node.elts]
    return items if isinstance(node, ast.List) else {"$kind": "tuple", "data": items}


def _callback(node):
    """Recognize a few exact signatures as labels for fixed worker operations."""
    args = node.args
    if args.posonlyargs or args.defaults or args.kwonlyargs or args.kwarg:
        raise ValueError("Unsupported callback signature.")
    names = [a.arg for a in args.args]
    expr = ast.unparse(node.body)
    if args.vararg:
        if len(names) == 1 and names[0] != args.vararg.arg and expr == names[0]:
            return "first_arg"
        raise ValueError("Only a fixed first-argument callback is supported.")
    if not names and isinstance(node.body, ast.Constant):
        return {"$fn": "constant", "value": literal(node.body)}
    if len(names) == 1:
        a = names[0]
        if expr == a:
            return "identity"
        if expr == f"{a} is not None":
            return "not_none"
        if expr == f"{a} % 2 == 0":
            return "even"
        if expr == f"{a} % 2 != 0":
            return "odd"
        if expr == f"{a} * {a}":
            return "square"
        if expr == "None":
            return "none"
        body = node.body
        if isinstance(body, ast.Subscript) and isinstance(body.value, ast.Name) and body.value.id == a:
            return {"$fn": "item", "key": literal(body.slice)}
        if (
            isinstance(body, ast.Call)
            and isinstance(body.func, ast.Attribute)
            and body.func.attr == "get"
            and isinstance(body.func.value, ast.Name)
            and body.func.value.id == a
            and not body.keywords
            and len(body.args) == 1
        ):
            return {"$fn": "get", "key": literal(body.args[0])}
        if (
            isinstance(body, ast.Compare)
            and isinstance(body.left, ast.Name)
            and body.left.id == a
            and len(body.ops) == 1
            and isinstance(body.ops[0], ast.Eq)
        ):
            return {"$fn": "equals", "value": literal(body.comparators[0])}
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


def _expected(suffix: str, asserted: bool, following: str, line: str):
    """Accept explicit assertions or a nearby unambiguous expected-literal comment."""
    prose = re.match(r"expected(?: behaviou?r)?\s*:", line, re.I)
    if not (asserted or prose) and not re.fullmatch(r"\s*(?:\)|`{1,3})?\s*(?:#[^\n]*)?", suffix):
        # A comparison or other operation on the result changes the target.
        return None
    pattern = r"\s*(?:==|is\b)\s*(.+)" if asserted else r".*?#[^#\n]*?\bexpected\s*:?\s+(.+)"
    match = re.match(pattern, suffix, re.I)
    if not match and not asserted:
        next_line, _, rest = following.partition("\n")
        if re.match(r"\s*#\s*actual\s*:", next_line, re.I):
            next_line = rest.partition("\n")[0]
        match = re.match(r"\s*#\s*expected\s*:?\s+(.+)", next_line, re.I)
    if not match and not asserted and suffix.strip() == "":
        match = re.match(
            r"\s*```\s*(?:#{1,4}\s*)?expect(?:ed)?\s*:?\s*```(?:py(?:thon)?|json)?[ \t]*\r?\n"
            r"([^\r\n]+)\r?\n\s*```",
            following[:_MAX],
            re.I,
        )
    if not match and not asserted and prose:
        match = re.fullmatch(
            r"expected(?: behaviou?r)?\s*:\s*`[^`]+`\s+(?:will|should|would) return `([^`]+)`\.?",
            line,
            re.I,
        )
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
    def __init__(self, names, text):
        self.names = names
        self.modules = {"pydash": "", "py_": ""}
        self.submodules = {}
        self.symbols = {}
        self.constructors = {"defaultdict": ("defaultdict", "")}
        self.adders = {}
        self.dash = {"py_"}
        self.values = {}
        self.shadowed = set()
        self.controls = {}
        self.python_syntax = False
        self.lodash = bool(re.search(r"\b(?:lodash|javascript|node\.js)\b", text, re.I))
        self.context = set(re.findall(r"\b[A-Za-z_]\w*\b", text.partition("\n")[0])) & {"merge"}
        self.context.update(re.findall(r"\bpydash\.(\w+)", text))

    def invalidate(self, line):
        # A source binding is evidence only until the report changes the object.
        if (match := _MODIFY.match(line)) and not re.match(
            rf"{_IDENTIFIER}\.(?:get|items|keys|values)\s*\(", line
        ):
            self.modified(match.group(1))
        if match := re.match(rf"(?:del|for)\s+({_IDENTIFIER})\b", line):
            self._shadow(match.group(1))

    def modified(self, name):
        if name not in self.values:
            return
        # Invalidate aliases derived from the same literal as well as the name.
        proofs = set(self.values[name][1])
        for bound, (_, source) in list(self.values.items()):
            if proofs.intersection(source):
                self.values.pop(bound)
                self.controls.pop(bound, None)

    def _shadow(self, name):
        for mapping in (
            self.values,
            self.modules,
            self.symbols,
            self.constructors,
            self.adders,
            self.submodules,
            self.controls,
        ):
            mapping.pop(name, None)
        self.dash.discard(name)
        for key in list(self.constructors):
            if key.startswith(name + "."):
                del self.constructors[key]
        self.shadowed.add(name)

    def imported(self, line):
        if match := _IMPORT.fullmatch(line):
            module, alias = match.groups()
            root, _, submodule = module.partition(".")
            alias = alias or root
            self._shadow(alias)
            if submodule:
                if submodule in _MODULES:
                    if match.group(2):
                        self.submodules[alias] = (submodule, line)
                    else:
                        self.modules[alias] = line
            elif module == "pydash":
                self.modules[alias] = line
            else:
                symbols = (
                    ("MappingProxyType", "SimpleNamespace")
                    if module == "types"
                    else ("UserDict", "defaultdict")
                )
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
                elif module == "pydash" and name in _MODULES:
                    self.submodules[alias] = (name, line)
                elif name in self.names and module in ("pydash", "pydash." + _ORIGIN[name]):
                    self.symbols[alias] = (name, line)
                elif (module, name) in {
                    ("types", "MappingProxyType"),
                    ("types", "SimpleNamespace"),
                    ("collections", "UserDict"),
                    ("collections", "defaultdict"),
                }:
                    self.constructors[alias] = (name, line)
            return
        # Do not mistake a similarly named function from a different import for pydash.
        symbols = line.split(" import ")[-1] if line.startswith("from ") else line[7:]
        for item in symbols.split(","):
            self._shadow(item.strip().split(" as ")[-1].split(".")[0])

    def resolve(self, owner, name):
        if owner:
            if "." in owner:
                root, _, submodule = owner.partition(".")
                if root not in self.modules or root in self.dash:
                    return None
                if submodule in ("py_", "_"):
                    owner = root
                    if name + "_" in self.names:
                        name += "_"
                elif _ORIGIN.get(name) == submodule:
                    return name, self.modules[root]
                else:
                    return None
            if owner in self.submodules:
                submodule, proof = self.submodules[owner]
                return (name, proof) if _ORIGIN.get(name) == submodule else None
            if owner not in self.shadowed and owner not in self.modules:
                if owner == "_" and self.python_syntax and not self.lodash:
                    if name + "_" in self.names:
                        name += "_"
                    return (name, "") if name in self.names else None
                if _ORIGIN.get(name) == owner and (self.python_syntax or owner == "objects"):
                    return name, ""
            if owner in self.dash and name + "_" in self.names:
                name += "_"
            if owner in self.modules and name in self.names:
                return name, self.modules[owner]
            return None
        if name in self.symbols:
            return self.symbols[name]
        if (
            name in self.names
            and (name not in _AMBIGUOUS or name in self.context)
            and name not in self.shadowed
        ):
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
            if type(key) is dict:
                return key
            if key == "strict" and "type" in self.shadowed:
                raise ValueError("Redefined type helper.")
            return {"$fn": key}
        if isinstance(node, ast.GeneratorExp) and len(node.generators) == 1:
            bind = node.generators[0]
            if (
                not bind.ifs
                and not bind.is_async
                and isinstance(bind.target, ast.Name)
                and isinstance(node.elt, ast.Name)
                and bind.target.id == node.elt.id
            ):
                return {"$kind": "generator", "data": self.argument(bind.iter, evidence)}
        if isinstance(node, ast.Dict) and any(isinstance(v, ast.Lambda) for v in node.values):
            # Only worker-approved operation slots accept a named callback token.
            values = {}
            for key, item in zip(node.keys, node.values, strict=True):
                k = literal(key)
                if type(k) is not str or k.startswith("$") or k in values:
                    raise ValueError("Use distinct public field names.")
                values[k] = self.argument(item, evidence)
            return values
        if isinstance(node, ast.Call):
            ctor = ast.unparse(node.func)
            if ctor in self.constructors and self.constructors[ctor][0] == "defaultdict":
                if node.keywords or not 1 <= len(node.args) <= 2 or not isinstance(node.args[0], ast.Name):
                    raise ValueError("Use a supported default factory.")
                factory = node.args[0].id
                if factory not in ("dict", "list", "int") or factory in self.shadowed:
                    raise ValueError("Use a supported default factory.")
                if proof := self.constructors[ctor][1]:
                    evidence.append(proof)
                data = self.argument(node.args[1], evidence) if len(node.args) == 2 else {}
                return {"$kind": "defaultdict", "factory": factory, "data": data}
            if ctor == "dict" and ctor not in self.shadowed and not node.args:
                data = {kw.arg: self.argument(kw.value, evidence) for kw in node.keywords}
                if None not in data and len(data) == len(node.keywords):
                    return data
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "values"
                and not node.args
                and not node.keywords
            ):
                return {"$kind": "dict_values", "data": self.argument(node.func.value, evidence)}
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
            if ctor == "iter" and ctor not in self.shadowed and len(node.args) == 1:
                return {"$kind": "iterator", "data": self.argument(node.args[0], evidence)}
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
        if match := _MERGE_ARRAYS.match(fragment):
            name, left, right = match.groups()
            if (
                len({left, right, "difference", "list", "isinstance"}) == 5
                and not self.shadowed.intersection({"list", "isinstance"})
                and (resolved := self.resolve(None, "difference"))
            ):
                proof = ([resolved[1]] if resolved[1] else []) + [match.group(0)]
                self.values[name] = ({"$fn": "difference_concat"}, proof)

    def control(self, line):
        """Remember a literal assertion against a previously bound partial."""
        if not (
            match := re.fullmatch(rf"assert\s+({_IDENTIFIER})\(([^()]{{1,32}})\)\s*==\s*([-\d.]+)", line)
        ):
            return
        name, arg, expected = match.groups()
        value = self.values.get(name, (None,))[0]
        if type(value) is dict and value.get("$fn") == "partial_add":
            direct = literal(_parse(arg.strip()))
            target = literal(_parse(expected))
            if type(direct) in (int, float) and type(target) in (int, float):
                self.controls[name] = (direct, line)

    def candidate(self, source, resolved, validate, standalone):
        name, proof = resolved
        if name == "retry":
            raise ValueError("Include the recorded attempts and the fixed failure.")
        evidence = [proof] if proof else []
        call = _parse(source)
        if not isinstance(call, ast.Call) or len(call.args) + len(call.keywords) > 12:
            raise ValueError("Unsupported call.")
        positional = call.args
        if name == "conforms":
            if not (
                isinstance(call.func, ast.Call)
                and not call.func.keywords
                and not call.keywords
                and len(call.func.args) == len(call.args) == 1
            ):
                raise ValueError("Include both the predicate and the object under test.")
            positional = [*call.func.args, *call.args]

        def read(node, slot):
            if name == "chunk" and slot in (1, "size"):
                try:
                    size = self.argument(node, evidence)
                except ValueError:
                    return _exact_integer(node, 1024)
                if type(size) is int and size > 1024:
                    return {"$kind": "integer", "data": str(size)}
                return size
            if name in ("variance", "std_deviation") and slot in (0, "array"):
                try:
                    return self.argument(node, evidence)
                except ValueError:
                    return _integer_sample(node)
            return self.argument(node, evidence)

        args = [read(a, i) for i, a in enumerate(positional)]
        kwargs = {a.arg: read(a.value, a.arg) for a in call.keywords}
        if None in kwargs or len(kwargs) != len(call.keywords):
            raise ValueError("Use explicit, distinct keyword arguments.")
        spec = {"function": name, "args": args, "kwargs": kwargs}
        summary = f"Check the return value or exception from pydash.{name} with the supplied inputs."
        limit = "This checks one isolated call. It does not run surrounding application code or compare side effects."
        first = args[0] if args else kwargs.get("obj")
        named = {a.arg: a.value for a in call.keywords}
        if name == "chunk" and type(args[1] if len(args) > 1 else kwargs.get("size")) is dict:
            spec["observe"] = "chunk_outcome"
            summary = "Check the chunks or overflow from a large integer size on a short sequence."
            limit = "The decimal size is passed as an exact integer. The input sequence contains at most 128 items."
        if name == "random":
            if len(args) != 1 or type(args[0]) not in (int, float) or kwargs:
                raise ValueError("Only a single positional bound can be observed.")
            spec["observe"] = "bounds"
            summary = f"Inspect the sampler bounds requested by pydash.random({args[0]})."
            limit = "Fixed recorders replace randint and uniform. This checks the requested bounds without drawing samples."
        if name in ("pull_all_by", "pull_all_with") and standalone:
            array = positional[0] if positional else named.get("array")
            if isinstance(array, ast.Name):
                spec["observe"] = "array"
                summary = f"Check the contents of the original list after pydash.{name}."
                limit = "Each run uses a fresh list. The result is its final contents, without the function’s return value."
        if name in ("get", "has") and type(first) is dict and first.get("$kind") == "defaultdict":
            spec["observe"] = "mapping"
            summary = f"Check pydash.{name} and inspect the default dictionary after the read."
            limit = "Each lookup starts from the supplied dictionary, independently of previous reads."
        if name == "map_":
            callback = args[1] if len(args) > 1 else kwargs.get("iteratee")
            fn = positional[1] if len(positional) > 1 else named.get("iteratee")
            if type(callback) is dict and callback.get("$fn") == "partial_add":
                factory = "partial_right" if callback["right"] else "partial"
                summary = f"Map a pydash.{factory} with a bound keyword-only increment."
                limit = "A fixed addition function reproduces the keyword-only signature. Other callbacks are excluded."
                if isinstance(fn, ast.Name) and fn.id in self.controls:
                    value, assertion = self.controls[fn.id]
                    evidence.append(assertion)
                    spec["observe"] = {"direct": value}
                    summary = f"Compare a direct call with map_ using the same pydash.{factory} and keyword-only increment."
        if name == "is_match_with" and {"$fn": "raise"} in [*args, *kwargs.values()]:
            summary = "Check whether is_match_with propagates a RuntimeError from the comparison function."
            limit = "The comparison always raises RuntimeError. The check records the exception class or the returned value."
        if name == "conforms":
            summary = "Apply the pydash.conforms predicate to the supplied object."
            limit = "Only literal equality predicates on public fields are supported."
        if name == "merge_with":
            summary = "Check whether merge_with applies the supplied list comparison in nested objects."
            limit = "The fixed adapter calls difference on the two concatenated lists. All input objects are fresh copies."
        if name == "omit" and len(args) == 2 and type(args[1]) is dict and "$fn" in args[1]:
            summary = "Pass the original positional identity callback to pydash.omit on a fresh list."
            limit = "Releases may treat that argument as a selector. This calls omit exactly, without switching to omit_by."
        if name in ("min_", "max_") and "callback" in kwargs:
            limit = "This preserves the original callback keyword. A release may reject that keyword before reading the values."
        if name == "order_by" and type(args[1] if len(args) > 1 else kwargs.get("keys")) is str:
            limit = "The supplied string stays a string. The package may interpret each character as a separate sort key."
        validate(spec)
        evidence = list(dict.fromkeys([*evidence, source]))
        if sum(map(len, evidence)) > _MAX:
            raise ValueError("Example requires too much surrounding context.")
        return {
            "spec": spec,
            "evidence": evidence,
            "summary": summary,
            "limit": limit,
        }


def _series(reader, header, following, validate):
    """Split a literal table of samples. Never interpret a loop or reference implementation."""
    loop = re.fullmatch(rf"for\s+({_IDENTIFIER})\s+in\s+(.+):", header)
    line = following.partition("\n")[0]
    if not loop or len(line) > _MAX or not line.startswith((" ", "\t")) or "print" in reader.shadowed:
        return []
    var, expression = loop.groups()
    samples = _parse(expression)
    if not isinstance(samples, (ast.List, ast.Tuple)) or not 1 <= len(samples.elts) <= 4:
        return []
    display = _parse(line.strip())
    if not (
        isinstance(display, ast.Call)
        and isinstance(display.func, ast.Name)
        and display.func.id == "print"
        and not display.keywords
        and 1 <= len(display.args) <= 3
    ):
        return []
    selected = None
    for field in display.args:
        if isinstance(field, ast.Name) and field.id == var:
            continue
        if not (
            isinstance(field, ast.Call)
            and not field.keywords
            and len(field.args) == 1
            and isinstance(field.args[0], ast.Name)
            and field.args[0].id == var
        ):
            return []
        symbol = ast.unparse(field.func)
        if symbol in ("statistics.pvariance", "statistics.pstdev"):
            continue
        if selected or not (match := _CALL.fullmatch(symbol + "(")):
            return []
        selected = reader.resolve(match["owner"], match["name"])
        if not selected or selected[0] not in ("variance", "std_deviation"):
            return []
    if not selected:
        return []
    name, proof = selected
    evidence = ([proof] if proof else []) + [header, line.strip()]
    if sum(map(len, evidence)) > _MAX:
        return []
    rows = []
    for index, sample in enumerate(samples.elts, 1):
        spec = {"function": name, "args": [_integer_sample(sample)], "kwargs": {}}
        validate(spec)
        rows.append(
            {
                "spec": spec,
                "evidence": evidence,
                "summary": f"Check pydash.{name} on integer sample {index} of {len(samples.elts)}.",
                "limit": "Each sample runs separately with exact integer inputs. The loop and any reference calculation are excluded.",
            }
        )
    return rows


# Only a literal truth value, an append of the attempt number, and a fixed
# failing function qualify. All names and source remain local to this reader.
_RETRY = re.compile(
    rf"class[ \t]+(?P<cls>{_IDENTIFIER}):[ \t]*\r?\n"
    r"(?P<i>[ \t]+)def __bool__\(self\):[ \t]*\r?\n"
    r"(?P=i)(?P<j>[ \t]+)return (?P<truth>True|False)[ \t]*\r?\n"
    rf"(?P=i)def __call__\(self,[ \t]*(?P<error>{_IDENTIFIER}),[ \t]*(?P<attempt>{_IDENTIFIER})\):[ \t]*\r?\n"
    rf"(?P=i)(?P=j)(?P<log>{_IDENTIFIER})\.append\((?P=attempt)\)[ \t]*\r?\n"
    r"(?:\r?\n)?@(?P<decorator>[^\r\n]{1,256})\r?\n"
    rf"def (?P<fail>{_IDENTIFIER})\(\):[ \t]*\r?\n"
    r"[ \t]+raise ValueError\((?:'[^'\\\r\n]{0,96}'|\"[^\"\\\r\n]{0,96}\")?\)[ \t]*\r?\n"
    r"try:[ \t]*\r?\n[ \t]+(?P=fail)\(\)[ \t]*\r?\nexcept ValueError:[ \t]*\r?\n"
    r"[ \t]+pass[ \t]*(?=\r?\n|$)"
)


def _retry(reader, before, source, validate):
    if not (match := _RETRY.match(source)) or "ValueError" in reader.shadowed:
        return []
    if len({match["log"], match["error"], match["attempt"], "self"}) != 4:
        return []
    if len({match["log"], match["cls"], match["fail"], "ValueError"}) != 4:
        return []
    log, proof = reader.values.get(match["log"], (None, []))
    if log != [] or not proof or not before.rstrip().endswith(proof[-1]):
        return []
    decorator = match["decorator"]
    if not (fn := _CALL.match(decorator)):
        return []
    resolved = reader.resolve(fn["owner"], fn["name"])
    root = (fn["owner"] or fn["name"]).partition(".")[0]
    if not resolved or resolved[0] != "retry" or root == match["cls"]:
        return []
    call = _parse(decorator)
    if not isinstance(call, ast.Call) or call.args or len(call.keywords) != 3:
        return []
    if ast.unparse(call.func) != fn.group()[:-1].strip():
        return []
    fields = {kw.arg: kw.value for kw in call.keywords}
    if (
        set(fields) != {"attempts", "delay", "on_exception"}
        or ast.unparse(fields["on_exception"]) != match["cls"] + "()"
    ):
        return []
    kwargs = {
        "attempts": literal(fields["attempts"]),
        "delay": literal(fields["delay"]),
        "on_exception": {"$fn": "record_attempts", "truthy": match["truth"] == "True"},
    }
    spec = {"function": "retry", "args": [], "kwargs": kwargs, "observe": "attempts"}
    validate(spec)
    evidence = ([resolved[1]] if resolved[1] else []) + proof + [match.group()]
    if sum(map(len, evidence)) > _MAX:
        return []
    proposal = {
        "spec": spec,
        "evidence": evidence,
        "summary": f"Record the attempts pydash.retry reports to a callback whose truth value is {match['truth']}.",
        "limit": "A fixed function always raises ValueError. Delay is zero and only the callback’s attempt numbers are measured.",
    }
    # Only an immediate assertion on the very same log supplies a target.
    assertion = re.match(
        rf"\r?\nassert[ \t]+({_IDENTIFIER})[ \t]*==[ \t]*(\[[0-9, \t]{{0,64}}\])[ \t]*(?=#|\r?\n|$)",
        source[match.end() :],
    )
    if (
        assertion
        and assertion[1] == match["log"]
        and sum(map(len, evidence)) + len(assertion.group()) <= _MAX
    ):
        try:
            expected = literal(_parse(assertion[2]))
        except _CATCH:
            return [proposal]
        if len(expected) <= 5 and all(type(n) is int and n <= 5 for n in expected):
            proposal["expected"] = {"value": expected, "evidence": assertion.group().strip()}
    return [proposal]


_PROMPT = re.compile(r"^(?:>>>\s*|>\s+|In \[\d{1,5}\]:\s*)")
_CONTROL = re.compile(
    r"\b(?:this (?:is fine|works)|working (?:case|example)|control case|works as expected|works correctly)\b"
    r"|#\s*(?:works|ok|passes)\s*$",
    re.I,
)
_WORKAROUND = re.compile(
    r"^(?:as )?(?:my |the |a )?(?:possible |suggested |proposed )?(?:workaround|fix|solution)\b", re.I
)


def _rank(proposal, control, suffix, following):
    """Keep example order except for explicitly contrasted controls."""
    if control or _CONTROL.search(suffix):
        return 2
    spec = proposal["spec"]
    if spec["function"] == "is_match_with" and {"$fn": "raise"} in [
        *spec["args"],
        *spec["kwargs"].values(),
    ]:
        first = spec["args"][0] if spec["args"] else spec["kwargs"]["obj"]
        if not isinstance(first, (dict, list)):
            return 1
    if re.match(r"[ \t]*(?:Traceback \(most recent call last\):|\w*(?:Error|Exception):)", following[:200]):
        return -1
    return 0


def _record(results, proposal, rank):
    """Keep the strongest evidence for each distinct operation and inputs."""
    key = json.dumps(proposal["spec"], ensure_ascii=False, separators=(",", ":"))
    prior = results.get(key)
    if (
        not prior
        or prior[0] > rank
        or (prior[0] == rank and "expected" not in prior[1] and "expected" in proposal)
    ):
        results[key] = (rank, proposal)


def _reference(node):
    """Recognize only name['field'] and name['field'][literal] in evidence."""
    if not isinstance(node, ast.Subscript):
        return None
    if isinstance(node.value, ast.Name):
        return node.value.id, literal(node.slice)
    parent = node.value
    if isinstance(parent, ast.Subscript) and isinstance(parent.value, ast.Name):
        return parent.value.id, literal(parent.slice), literal(node.slice)
    return None


def _ownership(proposal, assignment, source, prefix, following, validate):
    """Choose an identity observation when the report demonstrates aliasing.

    Treat assignments as evidence only. The wire format names one existing
    top-level key in a plain source dictionary, never an expression or path.
    """
    target = re.fullmatch(rf"({_IDENTIFIER})\s*=", prefix)
    if not target:
        return
    out = target.group(1)
    lines = []
    for line in following[:_MAX].splitlines()[:6]:
        line = _PROMPT.sub("", line.strip())
        if line and not line.startswith("#"):
            lines.append(line)
        if len(lines) == 2:
            break
    if not lines:
        return
    call = _parse(source)
    spec = proposal["spec"]
    asserted = lines[0].startswith("assert ")
    direct = asserted or bool(re.match(rf"(?:print\s*\(\s*)?{_IDENTIFIER}\s*\[.+?\]\s+is\s+", lines[0]))
    changed = re.fullmatch(r"(.+?)\s*=(?!=)\s*(.+)", lines[0]) if not direct else None
    if not direct and (not changed or not re.match(rf"{_IDENTIFIER}\s*\[", lines[0])):
        if re.match(rf"{out}\s*\[", lines[0]) and re.search(r"\]\s*\.\w+\s*\(", lines[0]):
            raise ValueError("Method calls cannot be used to test ownership.")
        return
    if len(call.args) != 2 or not isinstance(call.args[1], ast.Name):
        if not direct:
            raise ValueError("This ownership check requires one named source.")
        return
    origin = call.args[1].id
    if out == origin or (isinstance(call.args[0], ast.Name) and call.args[0].id == origin):
        raise ValueError("Use distinct names for the source and merge result.")
    if direct:
        comparison = _parse(lines[0][7:].strip() if asserted else lines[0])
        if isinstance(comparison, ast.Call):
            if not (
                isinstance(comparison.func, ast.Name)
                and comparison.func.id == "print"
                and len(comparison.args) == 1
                and not comparison.keywords
            ):
                raise ValueError("Use a direct identity comparison.")
            comparison = comparison.args[0]
        if not (
            isinstance(comparison, ast.Compare)
            and len(comparison.ops) == 1
            and isinstance(comparison.ops[0], (ast.Is, ast.IsNot))
        ):
            return
        left, right = _reference(comparison.left), _reference(comparison.comparators[0])
        if not left or not right or {left[0], right[0]} != {out, origin}:
            if any(isinstance(node, ast.Constant) for node in (comparison.left, comparison.comparators[0])):
                return
            raise ValueError("Check the result against its source directly.")
        if len(left) != 2 or left[1:] != right[1:]:
            raise ValueError("Compare the same public field on both dictionaries.")
        key = left[1]
        evidence = [lines[0]]
    else:
        if len(lines) < 2 or not lines[1].startswith("assert "):
            raise ValueError("Include the check on the other dictionary.")
        write = _reference(_parse(changed.group(1)))
        if not write or len(write) != 3 or write[0] not in (out, origin):
            raise ValueError("Only existing entries inside one container are supported.")
        _, key, item = write
        if type(key) is not str:
            raise ValueError("Use an existing public key.")
        container = spec["args"][1].get(key)
        if not (
            (type(container) is dict and type(item) is str and item in container)
            or (type(container) is list and type(item) is int and 0 <= item < len(container))
        ):
            raise ValueError("Use an existing entry in the supplied source.")
        replacement = literal(_parse(changed.group(2)))
        if type(replacement) not in (str, int, bool, float, type(None)) or replacement == container[item]:
            raise ValueError("The example must show a distinct literal change.")
        comparison = _parse(lines[1][7:].strip())
        if not (
            isinstance(comparison, ast.Compare)
            and len(comparison.ops) == 1
            and isinstance(comparison.ops[0], (ast.Eq, ast.NotEq, ast.Is, ast.IsNot))
        ):
            raise ValueError("Use a direct comparison with the same entry.")
        left, right = comparison.left, comparison.comparators[0]
        opposite = (origin if write[0] == out else out, key, item)
        if _reference(left) != opposite:
            left, right = right, left
        if _reference(left) != opposite or (
            _reference(right) != write
            and not (
                isinstance(right, ast.Constant)
                and any(
                    type(right.value) is type(value) and right.value == value
                    for value in (container[item], replacement)
                )
            )
        ):
            raise ValueError("Compare the same entry on the source and result.")
        evidence = lines
    spec["observe"] = {"shared_key": key}
    validate(spec)
    proposal["evidence"] = [e for e in proposal["evidence"] if e != source] + [assignment, *evidence]
    if sum(map(len, proposal["evidence"])) > _MAX:
        raise ValueError("The ownership example needs too much context.")
    proposal["summary"] = (
        f"Check whether the {spec['function']} result shares the container at '{key}' with its source."
    )
    proposal["limit"] = (
        "True means both dictionaries reference the same container. The check compares identity without performing any assignment."
    )
    if asserted and sum(map(len, proposal["evidence"])) + len(lines[0]) <= _MAX:
        proposal["expected"] = {"value": isinstance(comparison.ops[0], ast.Is), "evidence": lines[0]}
    # An assignment to one container may also change the other. Reusing the
    # source literal after that point would assume the answer to this test.
    return None if direct else origin


def proposals(text: str, signatures: dict, validate) -> list[dict]:
    if not isinstance(text, str) or not 1 <= len(text) <= 32_000 or "\0" in text:
        return []
    if _BAD_TOPIC.search(text) or _NON_RUNTIME.search(text.strip()[:350]):
        return []
    if _OPTIONAL_REQUEST.search(text) and not _FAILURE.search(text):
        return []
    reader = _Reader(signatures, text)
    results = {}
    cursor = 0
    attempts = 0
    fixtures = 0
    skip_block = False
    in_block = False
    control = False
    workaround = False
    shell = False
    python = False
    for physical in text.splitlines(keepends=True):
        start = cursor
        cursor += len(physical)
        line = physical.strip()
        if len(line) > 6 and line.startswith("```") and line.endswith("```"):
            line = line[3:-3].strip()
        if line.startswith(("```", "~~~")):
            in_block = not in_block
            language = line[3:].strip().lower()
            shell = in_block and language in ("sh", "bash", "shell", "console")
            python = in_block and language in ("py", "python", "python3", "pycon", "ipython")
            skip_block = (
                in_block
                and not shell
                and language
                not in {
                    "",
                    "py",
                    "python",
                    "python3",
                    "pycon",
                    "ipython",
                }
            )
            if not in_block:
                control = workaround = False
            continue
        if not in_block and line:
            context = line.lstrip("#* ").strip()
            if _CONTROL.search(context):
                control = True
            if _WORKAROUND.match(context):
                workaround = True
            if re.match(
                r"^(?:however|failing|failure|reproduction|broken|actual|instead|bug)\b", context, re.I
            ):
                control = workaround = False
        if (
            attempts >= 48
            or skip_block
            or workaround
            or not line
            or line.startswith("#")
            or (shell and not line.startswith((">>>", "In [")))
        ):
            continue
        reader.python_syntax = python or line.startswith((">>>", "In ["))
        line = _PROMPT.sub("", line)
        if not line:
            continue
        pos = start + physical.index(line)
        if line.startswith(("from ", "import ")):
            declaration, delim, remaining = line.partition(";")
            if declaration.endswith("(") and not delim:
                try:
                    stop = _end(text, pos + len(declaration) - 1)
                    declaration = text[pos:stop]
                except _CATCH:
                    continue
            reader.imported(declaration.split("#", 1)[0].strip())
            if not delim or not remaining.strip():
                continue
            line = remaining.strip()
            pos += len(declaration) + 1 + len(remaining) - len(remaining.lstrip())
        reader.invalidate(line)
        if fixtures < 48 and line.startswith(("class ", "for ")):
            fixtures += 1
            try:
                rows = (
                    _series(reader, line, text[cursor : cursor + _MAX + 1], validate)
                    if line.startswith("for ")
                    else _retry(
                        reader, text[max(0, pos - _MAX) : pos], text[pos : pos + _MAX + 1], validate
                    )
                )
                for row in rows:
                    _record(results, row, _rank(row, control, "", ""))
            except _CATCH:
                pass
        if line.startswith(("def ", "class ")):
            reader.definition(text, pos)
            continue
        if line.startswith("assert "):
            try:
                reader.control(line)
            except _CATCH:
                pass
        if assigned := _ASSIGN.match(line):
            try:
                reader.assign(text, pos, assigned)
            except _CATCH:
                pass
        for match in _CALL.finditer(line):
            resolved = reader.resolve(match.group("owner"), match.group("name"))
            # Bare random() is ambiguous. A quoted one-bound example
            # describing delegation to a sampler is specific to this API.
            inline_bounds = (
                not resolved
                and not match["owner"]
                and match["name"] == "random"
                and "random" not in reader.shadowed
                and not reader.lodash
                and len(line) <= _MAX
                and re.fullmatch(r"[-*]?\s*`", line[: match.start()])
                and re.match(
                    r"[+-]?[0-9]{1,8}(?:\.[0-9]{1,8})?\)`\s+(?:delegates to|calls|uses)\s+`?(?:randint|uniform)\(",
                    line[match.end() :],
                )
            )
            if inline_bounds:
                resolved = ("random", "")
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
                break
            attempts += 1
            begin = pos + match.start()
            try:
                stop = _end(text, pos + match.end() - 1)
                if resolved[0] == "conforms" and text[stop : stop + 1] == "(":
                    stop = _end(text, stop)
                suffix, _, after = text[stop:].partition("\n")
                if suffix.lstrip().startswith((".", "(", "[", "+", "-", "*", "/", "%")):
                    continue
                source = text[begin:stop]
                proposal = reader.candidate(source, resolved, validate, not prefix)
                if inline_bounds:
                    proposal["evidence"] = [line]
                if resolved[0] in ("merge", "defaults", "defaults_deep") and (
                    not suffix.strip() or suffix.lstrip().startswith("#")
                ):
                    if changed_source := _ownership(
                        proposal, text[pos:stop], source, prefix, after, validate
                    ):
                        reader.modified(changed_source)
                expected = _expected(suffix, prefix == "assert", after, line)
                mode = proposal["spec"].get("observe")
                if (
                    expected
                    and mode in (None, "array")
                    and sum(map(len, proposal["evidence"])) + len(expected["evidence"]) <= _MAX
                ):
                    proposal["expected"] = expected
                _record(results, proposal, _rank(proposal, control, suffix, after))
                if resolved[0] in (
                    "pull_all_by",
                    "pull_all_with",
                    "sort",
                    "merge",
                    "merge_with",
                    "defaults",
                    "defaults_deep",
                ):
                    call = _parse(source)
                    if call.args and isinstance(call.args[0], ast.Name):
                        reader.modified(call.args[0].id)
            except _CATCH:
                continue
    if not any(rank < 2 for rank, _ in results.values()):
        return []
    return [p for _, p in sorted(results.values(), key=lambda entry: entry[0])[:4]]
