"""Static source metadata worker. Run with an isolated interpreter and JSON over pipes."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from itertools import islice
import json
import resource
import sys
import warnings

MAX_SYMBOLS = 6_000
MAX_TESTS = 6_000
MAX_BINDINGS = 32_000
MAX_NODES = 80_000
MAX_PARAMS = 48
MAX_CALLS = 64
MAX_NAME = 128
MAX_ALIASES = 16
MAX_EXAMPLES = 4
MAX_METADATA_BYTES = 18 * 1024 * 1024
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _short(text: str, size: int) -> str:
    result = text if len(text) <= size else text[: size - 1] + "…"
    return result.encode("utf-8", errors="replace").decode()


def _display(node) -> str:
    if node is None:
        return ""
    if sum(1 for _ in islice(ast.walk(node), 65)) > 64:
        return "…"
    return _short(ast.unparse(node), 144)


def _chain(node) -> str:
    """Recognize ordinary references and immediate constructor calls, without evaluation."""
    parts = []
    for _ in range(12):
        if isinstance(node, ast.Name):
            parts.append(node.id)
            return ".".join(reversed(parts)) if sum(map(len, parts)) <= 384 else ""
        if isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        else:
            break
    return ""


def _literal_call(node):
    if (
        not isinstance(node, ast.Call)
        or not isinstance(node.func, (ast.Name, ast.Attribute))
        or not _chain(node.func)
    ):
        return ""
    if len(node.args) + len(node.keywords) > 12 or any(k.arg is None for k in node.keywords):
        return ""
    # Never suggest dynamically computed expressions as example inputs.
    count = 0
    for value in (*node.args, *(k.value for k in node.keywords)):
        for item in ast.walk(value):
            count += 1
            if count > 48 or not isinstance(
                item,
                (
                    ast.Constant,
                    ast.Tuple,
                    ast.List,
                    ast.Dict,
                    ast.UnaryOp,
                    ast.USub,
                    ast.UAdd,
                    ast.Load,
                ),
            ):
                return ""
            if isinstance(item, ast.Dict) and None in item.keys:
                return ""
    # Normalize the callee to an identifier. Never include constructor bodies or
    # other expressions from the call chain in a display example.
    name = _chain(node.func).split(".")[-1]
    rendered = ast.unparse(
        ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=node.args, keywords=node.keywords)
    )
    return rendered if len(rendered) <= 240 else ""


def _doctests(node):
    doc = (ast.get_docstring(node, clean=False) or "")[:2500]
    examples = []
    for line in doc.splitlines():
        if not line.strip().startswith(">>> ") or len(line) > 250:
            continue
        try:
            invocation = ast.parse(line.strip()[4:], mode="eval").body
        except (SyntaxError, ValueError, RecursionError):
            continue
        example = _literal_call(invocation)
        if example.startswith(node.name + "(") and example not in examples:
            examples.append(example)
        if len(examples) >= MAX_EXAMPLES:
            break
    return _short(" ".join(doc.split(">>>", 1)[0].split()), 480), examples


def _param(arg, kind, default=None):
    if len(arg.arg) > MAX_NAME:
        raise OverflowError
    item = {"name": arg.arg, "kind": kind, "required": default is None and not kind.startswith("var_")}
    if arg.annotation:
        item["annotation"] = _display(arg.annotation)
    if default is not None:
        item["default"] = _display(default)
    return item


def _parameters(node, bound):
    if node is None:
        return []
    args = node.args
    positional = args.posonlyargs + args.args
    if len(positional) + len(args.kwonlyargs) > MAX_PARAMS:
        raise OverflowError
    defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
    params = []
    for pos, (arg, default) in enumerate(zip(positional, defaults)):
        if bound and pos == 0:
            continue
        kind = "positional_only" if pos < len(args.posonlyargs) else "positional_or_keyword"
        params.append(_param(arg, kind, default))
    if args.vararg:
        params.append(_param(args.vararg, "var_positional"))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        params.append(_param(arg, "keyword_only", default))
    if args.kwarg:
        params.append(_param(args.kwarg, "var_keyword"))
    return params


def _signature(name, params, returns):
    pieces = []
    previous = None
    for param in params:
        kind = param["kind"]
        if previous == "positional_only" and kind != "positional_only":
            pieces.append("/")
        if kind == "keyword_only" and previous not in ("keyword_only", "var_positional"):
            pieces.append("*")
        piece = {"var_positional": "*", "var_keyword": "**"}.get(kind, "") + param["name"]
        if "annotation" in param:
            piece += ": " + param["annotation"]
        if "default" in param:
            piece += (" = " if "annotation" in param else "=") + param["default"]
        pieces.append(piece)
        previous = kind
    if previous == "positional_only":
        pieces.append("/")
    suffix = " -> " + _display(returns) if returns else ""
    return name + "(" + ", ".join(pieces) + ")" + suffix


def _decorators(node):
    return {_chain(dec).split(".")[-1] for dec in node.decorator_list}


def _flag(node, key, default):
    if isinstance(node, ast.Call):
        for arg in node.keywords:
            if arg.arg == key:
                if isinstance(arg.value, ast.Constant) and isinstance(arg.value.value, bool):
                    return arg.value.value
                return None
    return default


def _dataclass(node):
    """Infer only straightforward, non-inherited dataclass constructors."""
    decorator = next(d for d in node.decorator_list if _chain(d).split(".")[-1] == "dataclass")
    kw_only = _flag(decorator, "kw_only", False)
    if node.bases or not _flag(decorator, "init", True) or kw_only is None:
        return [], False
    positional, keywords = [], []
    for field in node.body:
        if not isinstance(field, ast.AnnAssign) or not isinstance(field.target, ast.Name):
            continue
        annotation = field.annotation
        type_name = _chain(annotation.value if isinstance(annotation, ast.Subscript) else annotation)
        if type_name.split(".")[-1] == "ClassVar":
            continue
        if type_name.split(".")[-1] == "KW_ONLY":
            kw_only = True
            continue
        default = field.value
        keyword, factory = kw_only, None
        if isinstance(default, ast.Call) and _chain(default.func).split(".")[-1] == "field":
            init = _flag(default, "init", True)
            keyword = _flag(default, "kw_only", kw_only)
            if keyword is None or init is None or any(k.arg is None for k in default.keywords):
                return [], False
            if not init:
                continue
            values = {k.arg: k.value for k in default.keywords}
            default, factory = values.get("default"), values.get("default_factory")
        arg = ast.arg(arg=field.target.id, annotation=annotation)
        item = _param(arg, "keyword_only" if keyword else "positional_or_keyword", default)
        if factory is not None:
            item.update(required=False, default="<factory>", factory=_display(factory))
        (keywords if keyword else positional).append(item)
        if len(positional) + len(keywords) > MAX_PARAMS:
            raise OverflowError
    return positional + keywords, True


def _loc(record, node):
    return {"path": record["path"], "line": node.lineno, "end": node.end_lineno, "name": node.name}


def _symbol(record, node, owner=""):
    if node.name.startswith("_") or len(node.name) > MAX_NAME:
        return None
    decorators = _decorators(node)
    if decorators & {"overload", "property", "cached_property", "setter", "getter", "deleter"}:
        return None
    known = True
    binding = ""
    if isinstance(node, ast.ClassDef):
        kind = "class"
        functions = {child.name: child for child in node.body if isinstance(child, _FUNCTIONS)}
        constructor = functions.get("__init__", functions.get("__new__"))
        known = constructor is not None or (not node.bases and not decorators and not node.keywords)
        params = _parameters(constructor, True)
        if constructor is None and decorators == {"dataclass"}:
            params, known = _dataclass(node)
        returns = None
    elif owner:
        kind = "method"
        binding = (
            "static"
            if "staticmethod" in decorators
            else "class"
            if "classmethod" in decorators
            else "instance"
        )
        params = _parameters(node, binding != "static")
        returns = node.returns
    else:
        kind = "function"
        params = _parameters(node, False)
        returns = node.returns
    doc, examples = _doctests(node)
    return {
        **_loc(record, node),
        "module": record["module"],
        "kind": kind,
        "owner": owner,
        "binding": binding,
        "async": isinstance(node, ast.AsyncFunctionDef),
        "params": params,
        "signature": _signature(node.name, params, returns) if known else f"{node.name}(…)",
        "signature_known": known,
        "aliases": [],
        "doc": doc,
        "examples": examples,
    }


def _bindings(record, body):
    imported, stars, exported = {}, [], None
    package = record["module"].split(".")
    if not record["package"]:
        package = package[:-1]
    for node in body:
        if isinstance(node, ast.Import):
            for item in node.names:
                root = item.name.split(".", 1)[0]
                imported[item.asname or root] = item.name if item.asname else root
        elif isinstance(node, ast.ImportFrom):
            if node.level > len(package):
                continue
            base = package[: len(package) + 1 - node.level] if node.level else []
            if node.module:
                base = [*base, node.module]
            for item in node.names:
                if item.name == "*":
                    stars.append(".".join(base))
                else:
                    imported[item.asname or item.name] = ".".join([*base, item.name])
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                if target.id == "__all__" and isinstance(node.value, (ast.Tuple, ast.List)):
                    names = {
                        child.value
                        for child in node.value.elts
                        if isinstance(child, ast.Constant) and isinstance(child.value, str)
                    }
                    exported = names | (exported or set()) if isinstance(node, ast.AugAssign) else names
                elif isinstance(node.value, (ast.Name, ast.Attribute)) and not any(
                    isinstance(child, ast.Call) for child in ast.walk(node.value)
                ):
                    value = _chain(node.value)
                    if value:
                        resolved = _substitute(value, imported)
                        if len(resolved) <= 384:
                            imported[target.id] = resolved
                else:
                    imported.pop(target.id, None)
    return imported, stars, exported


def _substitute(name, bindings):
    head, _, tail = name.partition(".")
    found = bindings.get(head, head)
    return found + "." + tail if tail else found


def _calls(record, node, module_bindings):
    imports, stars, _ = module_bindings
    bindings = dict(imports)
    shadowed = set()
    args = node.args
    for param in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
        if param:
            bindings.pop(param.arg, None)
            shadowed.add(param.arg)

    def resolve(raw):
        if not raw:
            return ""
        head, _, tail = raw.partition(".")
        if head == "self" and tail:
            field, _, member = tail.partition(".")
            receiver = bindings.get("self." + field)
            if receiver:
                return receiver + "." + member if member else receiver
        if head in bindings:
            return _substitute(raw, bindings)
        if len(stars) == 1 and head not in shadowed:
            return stars[0] + "." + raw
        return ""

    # Walk statements in order. A later reassignment must not change the
    # receiver of an earlier call in a test that uses two different clients.
    calls = {}
    for statement in node.body:
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            bindings.update(_bindings(record, [statement])[0])
            continue
        if isinstance(statement, (*_FUNCTIONS, ast.ClassDef)):
            bindings.pop(statement.name, None)
            shadowed.add(statement.name)
            continue
        for expression in ast.walk(statement):
            if not isinstance(expression, ast.Call) or not isinstance(
                expression.func, (ast.Name, ast.Attribute)
            ):
                continue
            name = resolve(_chain(expression.func))
            if name and len(name) <= 384:
                examples = calls.setdefault(name, [])
                if len(examples) < MAX_EXAMPLES:
                    example = _literal_call(expression)
                    if example and example not in examples:
                        examples.append(example)
            if len(calls) >= MAX_CALLS:
                return calls
        if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            value = resolve(_chain(statement.value))
            for target in targets:
                key = _chain(target)
                if key and ("." not in key or key.startswith("self.")):
                    if value and len(value) <= 384:
                        bindings[key] = value
                    else:
                        bindings.pop(key, None)
                        shadowed.add(key)
    return calls


def _test_rows(record, tree, bindings):
    for parent in tree.body:
        owner = isinstance(parent, ast.ClassDef)
        for node in parent.body if owner else [parent]:
            if isinstance(node, _FUNCTIONS) and node.name.startswith("test") and len(node.name) <= MAX_NAME:
                name = parent.name + "." + node.name if owner else node.name
                yield {**_loc(record, node), "name": name, "calls": _calls(record, node, bindings)}


def _symbol_rows(record, tree):
    for node in tree.body:
        if not isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            continue
        try:
            row = _symbol(record, node)
            if row:
                yield row
            if row and isinstance(node, ast.ClassDef):
                for method in node.body:
                    if isinstance(method, _FUNCTIONS):
                        method_row = _symbol(record, method, node.name)
                        if method_row:
                            yield method_row
        except OverflowError:
            yield None


def _qualified(row):
    return ".".join(filter(None, (row["module"], row["owner"], row["name"])))


def _resolve(name, links, symbols):
    """Follow imports and class aliases with bounded hops, tolerating cycles."""
    for _ in range(10):
        if name in symbols:
            return name
        parts = name.split(".")
        for n in range(len(parts), 0, -1):
            key = ".".join(parts[:n])
            if key in links:
                value = ".".join([links[key], *parts[n:]])
                if len(value) > 512 or value == name:
                    return ""
                name = value
                break
        else:
            break
    return ""


def _link(modules, symbols, tests, skipped):
    names = defaultdict(set)
    for row in symbols.values():
        if not row["owner"]:
            names[row["module"]].add(row["name"])
    for module, (imports, _, exported) in modules.items():
        names[module].update(imports)
        if exported is not None:
            names[module].intersection_update(exported)
    # A package can re-export a star-importing facade. Bound the expansion so
    # cycles and a graph of high-fanout imports cannot grow without limit.
    expanded = 0
    for _ in range(5):
        previous = expanded
        for module, (imports, stars, exported) in modules.items():
            if expanded >= MAX_BINDINGS:
                skipped["metadata"] += 1
                break
            for star in stars[:16]:
                for member in sorted(names[star]):
                    if member.startswith("_") or (exported is not None and member not in exported):
                        continue
                    if member not in names[module]:
                        names[module].add(member)
                        imports[member] = star + "." + member
                        expanded += 1
                        if expanded >= MAX_BINDINGS:
                            break
        if expanded == previous or expanded >= MAX_BINDINGS:
            break
    links = {}
    for module, (imports, _, exported) in modules.items():
        for alias, value in imports.items():
            if alias.startswith("_") or (exported is not None and alias not in exported):
                continue
            if len(links) >= MAX_BINDINGS:
                skipped["metadata"] += 1
                break
            if "." not in value and module + "." + value in symbols:
                value = module + "." + value
            links[module + "." + alias] = value
    for alias in links:
        canonical = _resolve(alias, links, symbols)
        if canonical and canonical != alias:
            aliases = symbols[canonical]["aliases"]
            if len(aliases) < MAX_ALIASES:
                aliases.append(alias)
            else:
                skipped["metadata"] += 1
    for row in symbols.values():
        if row["owner"]:
            owner = symbols.get(row["module"] + "." + row["owner"])
            if owner:
                inherited = [alias + "." + row["name"] for alias in owner["aliases"]]
                row["aliases"] = list(dict.fromkeys([*inherited, *row["aliases"]]))[:MAX_ALIASES]
    for test in tests:
        resolved = set()
        for name, samples in test["calls"].items():
            canonical = _resolve(name, links, symbols)
            if canonical:
                resolved.add(canonical)
                row = symbols[canonical]
                examples = row["examples"]
                for example in samples:
                    if len(examples) >= MAX_EXAMPLES:
                        break
                    example = row["name"] + example[example.index("(") :]
                    if example not in examples:
                        examples.append(example)
        test["calls"] = sorted(resolved)


def extract(records):
    accepted, modules, symbols, tests = [], {}, {}, []
    skipped = Counter()
    remaining = MAX_METADATA_BYTES
    for record in records:
        try:
            tree = ast.parse(record["text"], filename="<local source>")
            if sum(1 for _ in islice(ast.walk(tree), MAX_NODES + 1)) > MAX_NODES:
                skipped["complexity"] += 1
                continue
            bindings = _bindings(record, tree.body)
            is_test = record["test"]
            rows = _test_rows(record, tree, bindings) if is_test else _symbol_rows(record, tree)
            accepted_rows = []
            for row in rows:
                if row is None:
                    skipped["metadata"] += 1
                    continue
                capacity = MAX_TESTS - len(tests) if is_test else MAX_SYMBOLS - len(symbols)
                if remaining < 0 or len(accepted_rows) >= capacity:
                    skipped["metadata"] += 1
                    break
                remaining -= len(json.dumps(row))
                accepted_rows.append(row)
            for row in accepted_rows:
                if is_test:
                    tests.append(row)
                else:
                    symbols[_qualified(row)] = row
            if not is_test:
                modules[record["module"]] = bindings
            accepted.append(record["path"])
        except (SyntaxError, ValueError, OverflowError, TypeError):
            skipped["syntax"] += 1
        except RecursionError:
            skipped["complexity"] += 1
    _link(modules, symbols, tests, skipped)
    return {
        "accepted": accepted,
        "symbols": list(symbols.values()),
        "tests": tests,
        "skipped": dict(skipped),
    }


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    _, hard = resource.getrlimit(resource.RLIMIT_CPU)
    resource.setrlimit(resource.RLIMIT_CPU, (12 if hard == resource.RLIM_INFINITY else min(12, hard), hard))
    if sys.platform.startswith("linux"):
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = 640 * 1024 * 1024
        resource.setrlimit(
            resource.RLIMIT_AS, (limit if hard == resource.RLIM_INFINITY else min(limit, hard), hard)
        )
    payload = json.loads(sys.stdin.buffer.read())
    sys.stdout.buffer.write(json.dumps(extract(payload)).encode())
