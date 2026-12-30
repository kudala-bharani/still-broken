"""Propose an indexed instance method for an explicitly referenced bound export.

Only the disposable worker parses source and reports. Every candidate still
needs the ordinary catalog's approval and a review of the state assumption.
"""

from __future__ import annotations

import ast
import json
import keyword
from pathlib import Path
import re
import subprocess
import sys
import textwrap

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import expressions as syntax
else:
    from . import contract, intent

_MAX_INPUT = 3 << 20
_MAX_OUTPUT = 160000
_MAX_ROWS = 10
_ERRORS = (SyntaxError, TypeError, ValueError, IndexError, KeyError, OverflowError, RecursionError)
_DYNAMIC = {"globals", "locals", "vars", "setattr", "delattr", "__import__", "exec", "eval"}
_HOOKS = {"__dict__", "__setattr__", "__delattr__", "__getattribute__"}


def _sources(text, catalog):
    """Select only plausible two-component modules, using frozen bytes exclusively."""
    if "(" not in text or ("import" not in text and "." not in text):
        return {}
    words = set(re.findall(r"[A-Za-z_]\w*", text, flags=re.ASCII))
    files = catalog.snapshot.files
    selected = {}
    remaining = 2 << 20
    for module, _, method in catalog.methods:
        package, _, leaf = module.partition(".")
        if package not in words or method not in words or not leaf or "." in leaf or module in selected:
            continue
        path = module.replace(".", "/") + ".py"
        init = package + "/__init__.py"
        if path not in files or init not in files:
            continue
        for name, key in ((package, init), (module, path)):
            if name in selected:
                continue
            remaining -= len(files[key])
            if remaining < 0 or len(selected) >= 24:
                return {}
            selected[name] = files[key].decode("utf-8-sig")
    return selected


def _parse(text, catalog):
    sources = _sources(text, catalog)
    if not sources or catalog.snapshot.info()["skipped"].get("duplicate_module"):
        return []
    payload = json.dumps([text, sources], ensure_ascii=False).encode()
    if len(payload) > _MAX_INPUT:
        return []
    proc = subprocess.run(
        [sys.executable, "-IBS", "-X", "utf8", str(Path(__file__).resolve())],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        check=True,
        timeout=3,
    )
    if len(proc.stdout) > _MAX_OUTPUT:
        return []
    rows = json.loads(proc.stdout)
    return rows if type(rows) is list and len(rows) <= _MAX_ROWS else []


def examples(text, catalog):
    """Return reviewable substitutions. Never register a new public callable."""
    if type(text) is not str or not 1 <= len(text) <= 32000 or re.search(r"\r(?!\n)", text):
        return []
    try:
        rows = _parse(text, catalog)
    except (OSError, subprocess.SubprocessError, *_ERRORS):
        return []
    lines = text.split("\n")
    result = []
    for row in rows:
        try:
            start, end, target, module, owner, method, args, kwargs, expected = row
            if not (type(start) is type(end) is int and 1 <= start <= end <= len(lines)):
                continue
            if not all(type(name) is str for name in (target, module, owner, method)):
                continue
            if target not in (module + "." + method, module.partition(".")[0] + "." + method):
                continue
            if target in catalog.roots:
                continue
            spec = {
                "module": module,
                "function": owner,
                "args": [],
                "kwargs": {},
                "method": method,
                "method_args": args,
                "method_kwargs": kwargs,
            }
            bound = catalog.validate(spec)
            # A bare class C(object) has an unknown constructor signature in the
            # index. The worker independently checks its one unshadowed base.
            if (
                not bound["signature_known"]
                or bound["binding"] != "instance"
                or contract.qualified(bound) != module + "." + owner + "." + method
            ):
                continue
            evidence = "\n".join(lines[start - 1 : end]).removesuffix("\r")
            if not 1 <= len(evidence.strip()) <= len(evidence) <= 1200:
                continue
            contract.validate_expected(expected)
            assertion = expected is not None
            if assertion:
                basis = evidence
            else:
                # Resolve the report's imported function, before replacing its receiver.
                call = contract.call_text(
                    {
                        "module": target.rpartition(".")[0],
                        "function": method,
                        "args": args,
                        "kwargs": kwargs,
                    }
                )
                expected, basis = intent.resolve(text, call, start)
            result.append(
                {
                    "spec": spec,
                    "line": start,
                    "expected": expected,
                    "basis": basis,
                    "evidence": evidence,
                    "assertion": assertion,
                    "origin": "default_instance",
                    "mapping": (
                        f"Reconstructs the default instance for {target} with a fresh {module}.{owner}(). "
                        "Its state may differ."
                    ),
                }
            )
        except _ERRORS:
            continue
    return result


# Worker only. No source or report name is ever imported.
def _imports(stmt):
    for alias in stmt.names:
        if alias.name == "*":
            raise ValueError
        local = alias.asname or alias.name.partition(".")[0]
        yield local, alias


def _scope(body):
    """Only straight-line declarations. A duplicate can never prove a binding."""
    names = {}

    def add(name, stmt):
        if name == "__getattr__":
            raise ValueError
        names[name] = None if name in names else stmt

    for stmt in body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for local, _ in _imports(stmt):
                add(local, stmt)
        elif isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            add(stmt.name, stmt)
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            add(stmt.targets[0].id, stmt)
        elif (
            isinstance(stmt, ast.Pass)
            or isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
        ):
            continue
        else:
            raise ValueError
    return names


def _check_loads(tree, protected, allowed=()):
    """Reject access to the observed state during other module initialization."""
    forbidden = protected | _DYNAMIC
    attributes = forbidden | _HOOKS
    for stmt in tree.body:
        if stmt in allowed:
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Defaults, decorators and annotations can run when a module loads.
            eager = [stmt.args, *stmt.decorator_list, *([stmt.returns] if stmt.returns else [])]
        elif isinstance(stmt, ast.ClassDef):
            eager = [*stmt.bases, *stmt.keywords, *stmt.decorator_list]
            _check_loads(stmt, protected)
        else:
            eager = [stmt]
        for expr in eager:
            for node in ast.walk(expr):
                if isinstance(node, ast.Name) and node.id in forbidden:
                    raise ValueError
                if isinstance(node, ast.Attribute) and node.attr in attributes:
                    raise ValueError
                if isinstance(node, (ast.NamedExpr, ast.Global, ast.Nonlocal)):
                    raise ValueError


def _public(names, method):
    if "__all__" in names:
        stmt = names["__all__"]
        if not isinstance(stmt, ast.Assign) or not isinstance(stmt.value, (ast.List, ast.Tuple)):
            raise ValueError
        members = [syntax._literal(item, {}) for item in stmt.value.elts]
        if not all(type(item) is str for item in members) or method not in members:
            raise ValueError


def _definition(source, method):
    tree = ast.parse(source)
    names = _scope(tree.body)
    _public(names, method)
    export = names[method]
    if not isinstance(export, ast.Assign) or not isinstance(export.value, ast.Attribute):
        raise ValueError
    if export.value.attr != method:
        raise ValueError
    receiver = export.value.value
    default = None
    allowed = {export}
    if isinstance(receiver, ast.Name):
        default = receiver.id
        binding = names[default]
        if not isinstance(binding, ast.Assign) or list(names).index(default) >= list(names).index(method):
            raise ValueError
        allowed.add(binding)
        receiver = binding.value
    if not (
        isinstance(receiver, ast.Call)
        and isinstance(receiver.func, ast.Name)
        and not receiver.args
        and not receiver.keywords
    ):
        raise ValueError
    owner = receiver.func.id
    cls = names[owner]
    if (
        not isinstance(cls, ast.ClassDef)
        or cls.decorator_list
        or cls.keywords
        or getattr(cls, "type_params", ())
        or cls.lineno >= receiver.lineno
    ):
        raise ValueError
    if cls.bases and not (
        len(cls.bases) == 1
        and isinstance(cls.bases[0], ast.Name)
        and cls.bases[0].id == "object"
        and "object" not in names
    ):
        raise ValueError
    members = _scope(cls.body)
    if members.keys() & (_HOOKS | {"__new__"}):
        raise ValueError
    for name in (method, "__init__"):
        if name == "__init__" and name not in members:
            continue
        fn = members[name]
        if (
            not isinstance(fn, ast.FunctionDef)
            or fn.decorator_list
            or not (fn.args.posonlyargs or fn.args.args)
        ):
            raise ValueError

    # Exporting a second plain method does not itself call the singleton.
    # Keep rejecting any alias for the singleton or its non-method attributes.
    shared = {export.value.value}
    protected = {owner, method, default}
    if default:
        for name, stmt in names.items():
            fn = members.get(name)
            if (
                isinstance(stmt, ast.Assign)
                and isinstance(stmt.value, ast.Attribute)
                and stmt.value.attr == name
                and isinstance(stmt.value.value, ast.Name)
                and stmt.value.value.id == default
                and isinstance(fn, ast.FunctionDef)
                and not fn.decorator_list
                and stmt.lineno >= binding.lineno
            ):
                shared.add(stmt.value.value)
                protected.add(name)
                allowed.add(stmt)
    _check_loads(tree, protected, allowed)

    # Other references can leak or mutate a singleton. A constructor can
    # also install a callable on the instance that hides the indexed method.
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id == default and node not in shared and isinstance(node.ctx, ast.Load):
                raise ValueError
            if node.id in _DYNAMIC:
                raise ValueError
        if isinstance(node, ast.Attribute) and (
            node.attr in _HOOKS or node.attr in {method, "__class__"} and not isinstance(node.ctx, ast.Load)
        ):
            raise ValueError
        if isinstance(node, (ast.Global, ast.Nonlocal, ast.NamedExpr)):
            raise ValueError
    return owner, protected


def _lookup(sources, target):
    parts = target.split(".")
    if len(parts) not in (2, 3):
        raise ValueError
    package, method = parts[0], parts[-1]
    tree = ast.parse(sources[package])
    init = _scope(tree.body)
    if len(parts) == 2:
        _public(init, method)
        stmt = init[method]
        if not (
            isinstance(stmt, ast.ImportFrom)
            and stmt.level == 1
            and stmt.module
            and "." not in stmt.module
            and any(a.name == method and (a.asname or a.name) == method for a in stmt.names)
        ):
            raise ValueError
        leaf = stmt.module
    else:
        leaf = parts[1]
    if leaf in init and not (len(parts) == 2 and leaf == method):
        # "from . import reader" can expose the submodule itself.
        stmt = init[leaf]
        if not (
            isinstance(stmt, ast.ImportFrom)
            and stmt.level == 1
            and stmt.module is None
            and any(a.name == leaf and (a.asname or a.name) == leaf for a in stmt.names)
        ):
            raise ValueError
    module = package + "." + leaf
    owner, protected = _definition(sources[module], method)
    protected.add(leaf)
    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for local, alias in _imports(stmt):
                if alias.name in protected or alias.name == module:
                    protected.add(local)
    _check_loads(tree, protected)
    return module, owner, method


def _example(body):
    """One operation per example. Never omit an earlier call on a shared receiver."""
    imports = {}
    modules = set()
    for stmt in body[:-1]:
        if not isinstance(stmt, (ast.Import, ast.ImportFrom)):
            raise ValueError
        for local, alias in _imports(stmt):
            if local in imports:
                raise ValueError
            if isinstance(stmt, ast.ImportFrom):
                if stmt.level or not stmt.module:
                    raise ValueError
                imports[local] = stmt.module + "." + alias.name
            else:
                imports[local] = alias.name if alias.asname else local
                modules.add(alias.name)

    stmt = body[-1]
    expected = None
    if isinstance(stmt, ast.Assert) and isinstance(stmt.test, ast.Compare) and stmt.msg is None:
        call, expected = syntax._unpack(stmt.test, {})
        if expected is None:
            raise ValueError
    elif isinstance(stmt, ast.Expr):
        call = stmt.value
        if (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "print"
            and "print" not in imports
            and len(call.args) == 1
            and not call.keywords
        ):
            call = call.args[0]
    else:
        raise ValueError
    if not isinstance(call, ast.Call):
        raise ValueError
    target = syntax._name(call.func, imports)
    if target in modules:
        raise ValueError
    args, kwargs = syntax._arguments(call, {})
    if not syntax._size_ok([args, kwargs, expected]):
        raise ValueError
    return stmt, target, args, kwargs, expected


def _body(code, fenced):
    """Keep code contiguous. Never retry an invalid program one line at a time."""
    if not fenced:
        for i, line in enumerate(code):
            words = line.strip().split()
            if not words:
                continue
            if keyword.iskeyword(words[0]) or not re.fullmatch(r"[a-zA-Z][\w .,!?'-]{0,511}", line.strip()):
                break
            code[i] = ""
        for i in reversed(range(len(code))):
            line = code[i].strip()
            if not line:
                continue
            if not re.fullmatch(r"(?i)(?:I )?(?:expected|got|actual|observed|desired)\b[^();=\\]*", line):
                break
            code[i] = ""
    return ast.parse(textwrap.dedent("\n".join(code))).body


def _reports(text, sources):
    # Dedenting and removing console prompts could change the data in a
    # multiline string. A fence inside such a string is not a separate example.
    if '"""' in text or "'''" in text or re.search(r"\\\r?\n", text):
        return
    raw = text.split("\n")
    for block in syntax._parts(text):
        if not block:
            continue
        offset = block[0][0] - 1
        if offset and not re.fullmatch(
            r"(?:`{3,}|~{3,})\s*(?:py|python|pycon)?", raw[offset - 1].strip(), re.I
        ):
            continue
        if any(raw[i - 1].lstrip().startswith("> ") for i, _ in block):
            continue
        code = [re.sub(r"^\s*(?:>>>|In \[\d+\]:|\.\.\.) ", "", line) for _, line in block]
        try:
            body = _body(code, fenced=bool(offset))
            stmt, target, args, kwargs, expected = _example(body)
            module, owner, method = _lookup(sources, target)
            yield [
                stmt.lineno + offset,
                stmt.end_lineno + offset,
                target,
                module,
                owner,
                method,
                args,
                kwargs,
                expected,
            ]
        except _ERRORS:
            continue


if __name__ == "__main__":
    import itertools
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    request = json.loads(sys.stdin.buffer.read(_MAX_INPUT + 1))
    response = json.dumps(list(itertools.islice(_reports(*request), _MAX_ROWS)), allow_nan=False)
    if len(response) <= _MAX_OUTPUT:
        print(response)
