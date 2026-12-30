"""Extend the preview with setup clues from direct local imports."""

from __future__ import annotations

import ast
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys

if __name__ != "__main__":
    from . import import_hints, index, readiness

    _OMITTED = {n for n in index._IGNORED | index._TEST_DIR if n.isidentifier() and not n.startswith("__")}
    _OMITTED.update(("version", "_version"))
    _PART = re.compile(r"\.(" + "|".join(sorted(_OMITTED)) + r")\b")
    _IMPORT_LINE = re.compile(r"^(?:from|import)[ \t]+[^\n#;]+", re.M)

_MAX_INPUT = 3 * 1024 * 1024
_MAX_VISITS = 16
_MAX_IMPORTS = 256
_LOADERS = {
    "ctypes.CDLL",
    "ctypes.PyDLL",
    "ctypes.WinDLL",
    "ctypes.OleDLL",
    "ctypes.cdll.LoadLibrary",
    "ctypes.pydll.LoadLibrary",
    "ctypes.windll.LoadLibrary",
    "ctypes.oledll.LoadLibrary",
}
_LOAD_NAMES = {name.rpartition(".")[2] for name in _LOADERS}


def _qualified(expr, bindings):
    parts = []
    while isinstance(expr, ast.Attribute):
        parts.append(expr.attr)
        expr = expr.value
    if isinstance(expr, ast.Name) and expr.id in bindings:
        return ".".join([bindings[expr.id], *reversed(parts)])
    return ""


def _load(call, bindings):
    if not isinstance(call, ast.Call) or _qualified(call.func, bindings) not in _LOADERS:
        return False
    if not call.args or len(call.args) > 2 or any(k.arg in (None, "handle") for k in call.keywords):
        return False
    arg = call.args[0]
    # CDLL(None) exposes the current process. Merely probing with find_library
    # or importing ctypes is also insufficient evidence of a required load.
    return isinstance(arg, (ast.Name, ast.Call, ast.Attribute, ast.BinOp, ast.JoinedStr)) or (
        isinstance(arg, ast.Constant) and isinstance(arg.value, (str, bytes)) and bool(arg.value)
    )


def _checked_handle(function, bindings, returns):
    """The sole success path returns a handle. Failed attempts end in a raise."""
    guard = function.body[-1]
    if not (
        isinstance(guard, ast.If)
        and isinstance(guard.test, ast.Name)
        and isinstance(guard.body[-1], ast.Return)
        and len(guard.orelse) == 1
        and isinstance(guard.orelse[0], ast.Raise)
        and len(returns) == 1
        and isinstance(returns[0], ast.Name)
        and returns[0].id == guard.test.id
    ):
        return False
    name = guard.test.id
    assignments = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == name
    ]
    return (
        len(assignments) >= 2
        and assignments[0] in function.body
        and sum(n == name for n in _writes(function)) == len(assignments)
        and isinstance(assignments[0].value, ast.Constant)
        and assignments[0].value.value is None
        and all(_load(node.value, bindings) for node in assignments[1:])
    )


def _loader(function, bindings, writes):
    """Recognize simple loaders called with no arguments or a library name."""
    args = function.args
    positional = args.posonlyargs + args.args
    required = len(positional) - len(args.defaults)
    if (
        function.decorator_list
        or writes[function.name] != 1
        or writes["*"]
        or (positional and required != 1)
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
    ):
        return None
    # The function resolves its global names when called. Ignore aliases
    # that can be changed after the definition, even conditionally.
    aliases = {
        name: target
        for name, target in bindings.items()
        if target.partition(".")[0] == "ctypes" and writes[name] == 1
    }
    for arg in positional:
        aliases.pop(arg.arg, None)
    if not aliases:
        return None
    returns = []
    for node in ast.walk(function):
        if isinstance(node, (ast.Break, ast.Yield, ast.YieldFrom, ast.With, ast.ClassDef)):
            return None
        if node is not function and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return None
        if isinstance(node, ast.Return):
            returns.append(node.value)
    if _checked_handle(function, aliases, returns):
        return required
    # A loop may try several library names, catching a failed attempt. A
    # fallback return or an exit without a load makes the library optional.
    last = function.body[-1]
    if isinstance(last, ast.For) and last.orelse:
        last = last.orelse[-1]
    if isinstance(last, (ast.Return, ast.Raise)) and returns and all(_load(v, aliases) for v in returns):
        return required
    return None


def _invocation(value, bindings):
    if not isinstance(value, ast.Call) or value.keywords:
        return None
    if value.args and not (
        len(value.args) == 1
        and isinstance(value.args[0], ast.Constant)
        and type(value.args[0].value) is str
        and value.args[0].value
    ):
        return None
    return _qualified(value.func, bindings), len(value.args)


def _platform_body(node, platform, bindings):
    """Resolve only literal sys.platform guards for the two worker platforms."""
    while True:
        test = node.test
        if (
            isinstance(test, ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Eq)
            and _qualified(test.left, bindings) == "sys.platform"
            and isinstance(test.comparators[0], ast.Constant)
            and type(test.comparators[0].value) is str
        ):
            matches = platform == test.comparators[0].value
        elif (
            isinstance(test, ast.Call)
            and _qualified(test.func, bindings) == "sys.platform.startswith"
            and len(test.args) == 1
            and not test.keywords
            and isinstance(test.args[0], ast.Constant)
            and type(test.args[0].value) is str
        ):
            matches = platform.startswith(test.args[0].value)
        else:
            return ()
        if matches:
            return node.body
        if len(node.orelse) != 1 or not isinstance(node.orelse[0], ast.If):
            return node.orelse
        node = node.orelse[0]


def _requires_load(body, bindings, loaders):
    local = bindings.copy()
    for node in body:
        if isinstance(node, ast.Raise):
            break
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.Expr)):
            value = node.value
            while isinstance(value, ast.Attribute):
                value = value.value
            if _load(value, local) or _invocation(value, local) in loaders:
                return True
        for name in _writes(node):
            if name == "*":
                local.clear()
            local.pop(name, None)
    return False


def _version(call, root, bindings):
    while isinstance(call, (ast.Attribute, ast.Subscript)):
        call = call.value
    if not isinstance(call, ast.Call) or len(call.args) != 1 or call.keywords:
        return False
    if _qualified(call.func, bindings) not in (
        "importlib.metadata.version",
        "importlib.metadata.distribution",
        "importlib.metadata.metadata",
    ):
        return False
    arg = call.args[0]
    if isinstance(arg, ast.Name):
        return arg.id in ("__name__", "__package__") and bindings.get(arg.id) == root
    return (
        isinstance(arg, ast.Constant)
        and type(arg.value) is str
        and re.sub("[-_.]+", "-", arg.value.lower()) == re.sub("_+", "-", root.lower())
    )


def _writes(node):
    """Reject even conditional changes to a binding used for a lookup."""
    for part in ast.walk(node):
        if isinstance(part, ast.Name) and not isinstance(part.ctx, ast.Load):
            yield part.id
        elif isinstance(part, ast.alias):
            yield part.asname or part.name.partition(".")[0]
        elif isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)):
            yield part.name
        elif isinstance(part, (ast.MatchAs, ast.MatchStar)):
            yield part.name
        elif isinstance(part, ast.MatchMapping):
            yield part.rest
        elif isinstance(part, ast.Attribute) and not isinstance(part.ctx, ast.Load):
            while isinstance(part, ast.Attribute):
                part = part.value
            if isinstance(part, ast.Name):
                yield part.id


def _imports(node, package):
    if isinstance(node, ast.Import):
        for alias in node.names:
            first = alias.name.partition(".")[0]
            yield alias.name, alias.asname or first, alias.name if alias.asname else first
    elif not node.level or node.level <= len(package):
        parts = package[: len(package) + 1 - node.level] if node.level else []
        parent = ".".join([*parts, node.module] if node.module else parts)
        for alias in node.names:
            yield parent, alias.asname or alias.name, parent + "." + alias.name


def _omitted(target, bound, local, missing):
    while "." in target:
        parent, _, part = target.rpartition(".")
        if target in missing and (
            part not in ("version", "_version")
            or bound == target + ".__version__"
            or (bound == target + ".version" and local == "__version__")
        ):
            return missing[target]
        target = parent
    return None


def _scan(module, sources, candidates):
    """In the disposable child, follow one hop from the module and its initializers."""
    names = list(sources)
    pending = {name: True for name in names if sources[name][0] and module.startswith(name + ".")}
    pending[module] = True
    results = {}
    exports, loaders, calls = {}, {}, set()
    remaining = _MAX_IMPORTS
    # The host supplies every reportable module name. Only integer indices
    # cross back from the child, including for the two special lookup kinds.
    missing = {name: i + 2 for i, name in enumerate(candidates)}
    for _ in range(_MAX_VISITS):
        if not pending:
            break
        origin = next(iter(pending))
        follow = pending.pop(origin)
        exports[origin] = set()
        initializer, text = sources[origin]
        native = "ctypes" in text
        package = origin.split(".")
        if not initializer:
            package.pop()
        root = origin.partition(".")[0]
        bindings = {"__name__": origin, "__package__": ".".join(package)}
        tree = ast.parse(text)
        writes = Counter(_writes(tree)) if native else None
        for node in tree.body:
            if isinstance(node, ast.Raise):
                break
            if isinstance(node, (ast.Import, ast.ImportFrom)) and not getattr(node, "is_lazy", False):
                for target, local, bound in _imports(node, package):
                    if not remaining:
                        return list(results.values())
                    remaining -= 1
                    if len(target) > 512:
                        bindings.pop(local, None)
                        continue
                    if local == "*":
                        bindings.clear()
                        exports[origin].add("*")
                        continue
                    bindings[local] = bound
                    if code := _omitted(target, bound, local, missing):
                        results.setdefault("module", [names.index(origin), code])
                    if (
                        follow
                        and target in sources
                        and target.partition(".")[0] not in sys.stdlib_module_names
                    ):
                        if target not in exports:
                            pending.setdefault(target, False)
                        # A from-import can resolve to a package attribute. Only
                        # follow the implicit child when its parent is known.
                        if (
                            isinstance(node, ast.ImportFrom)
                            and target in exports
                            and sources[target][0]
                            and bound in sources
                            and bound not in exports
                            and not exports[target].intersection(
                                {"*", "__getattr__", bound.rpartition(".")[2]}
                            )
                        ):
                            pending.setdefault(bound, False)
                    exports[origin].add(local)
                continue
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.Expr)):
                value = node.value
                if _load(value, bindings):
                    results.setdefault("native", [names.index(origin), 0])
                if call := _invocation(value, bindings):
                    calls.add(call)
                if _version(value, root, bindings):
                    results.setdefault("metadata", [names.index(origin), 1])
            if (
                native
                and isinstance(node, ast.If)
                and all(
                    _requires_load(_platform_body(node, platform, bindings), bindings, loaders)
                    for platform in ("linux", "darwin")
                )
            ):
                results.setdefault("native", [names.index(origin), 0])
            for name in _writes(node):
                if name == "*":
                    bindings.clear()
                bindings.pop(name, None)
                exports[origin].add(name)
                if name:
                    for arity in (0, 1):
                        loaders.pop((origin + "." + name, arity), None)
            if native and isinstance(node, ast.FunctionDef):
                arity = _loader(node, bindings, writes)
                if arity is not None:
                    key = origin + "." + node.name
                    loaders[key, arity] = names.index(origin)
                    bindings[node.name] = key
    for loader in loaders:
        if loader in calls:
            results.setdefault("native", [loaders[loader], 0])
            break
    return list(results.values())


def _signals(text, modules, metadata):
    # Cheap negative filter over frozen text. Only verified runtime bytes
    # enter the child, and only the child decides whether a clue exists.
    return "import" in text and (
        ("ctypes" in text and any(name in text for name in _LOAD_NAMES))
        or (metadata and "importlib" in text and "metadata" in text)
        or (
            modules
            and _PART.search(text)
            and any(_PART.search(line[0]) for line in _IMPORT_LINE.finditer(text))
        )
    )


def _candidates(snapshot, sources):
    # Count every staged path, including wheel overlays and namespace packages.
    parts = {part for _, text in sources.values() for part in _PART.findall(text)}
    if not parts:
        return []
    present = set()
    for path in snapshot.files:
        name = index._module(path).casefold()
        while name and name not in present:
            present.add(name)
            name = name.rpartition(".")[0]
    return [
        name + "." + part
        for name, (package, _) in sources.items()
        if package and name.partition(".")[0] not in sys.stdlib_module_names
        for part in sorted(parts)
        if (name + "." + part).casefold() not in present
    ]


def _extra(snapshot, module, support, kinds):
    if "root" in kinds or module.partition(".")[0] in sys.stdlib_module_names:
        return []
    try:
        metadata = "metadata" not in kinds and not support.get("distribution")
        modules = "module" not in kinds
        if not any(_signals(text, modules, metadata) for text in snapshot._texts.values()):
            return []
        package = module.replace(".", "/") + "/__init__.py" in snapshot.files
        sources, paths = import_hints._sources(snapshot, module + ".__init__" if package else module)
        if module not in sources:
            return []
        candidates = _candidates(snapshot, sources) if modules else []
        if not any(_signals(text, bool(candidates), metadata) for _, text in sources.values()):
            return []
        data = json.dumps([module, sources, candidates], ensure_ascii=False).encode()
        if len(data) > _MAX_INPUT:
            return []
        result = subprocess.run(
            [sys.executable, "-IBS", str(Path(__file__).resolve())],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
            timeout=2,
            check=True,
        )
        if len(result.stdout) > 128:
            return []
        rows = json.loads(result.stdout)
        if type(rows) is not list or len(rows) > 3:
            return []
        names = list(sources)
        clues = {}
        for row in rows:
            if type(row) is not list or len(row) != 2 or any(type(n) is not int for n in row):
                return []
            i, code = row
            if not (0 <= i < len(names) and 0 <= code < len(candidates) + 2):
                return []
            path, text = paths[names[i]], sources[names[i]][1]
            if code == 0 and "ctypes" in text:
                clues["dependency"] = (
                    f"{path} requests a native library through ctypes. The index includes only Python files. "
                    "Check whether the isolated runner provides the library."
                )
            elif code == 1 and metadata and "importlib" in text:
                clues["metadata"] = (
                    f"{path} reads installed distribution metadata. The default worker omits it. "
                    "Check the package’s version files and setup instructions."
                )
            elif code >= 2:
                name = candidates[code - 2]
                part = name.rpartition(".")[2]
                if part in ("version", "_version"):
                    action = f"Check whether setup generates {part}.py."
                else:
                    action = f"Check whether it lives in a directory named {part}, which the index skips for execution."
                if "." + part in text:
                    clues["module"] = f"{path} imports {name}, which is missing from the index. {action}"
        return list(clues.items())
    except (
        OSError,
        subprocess.SubprocessError,
        AttributeError,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
    ):
        return []


def _clues(snapshot, module, support):
    prior = list(readiness._clues(snapshot, module, support))
    yield from prior
    yield from _extra(snapshot, module, support, {kind for kind, _ in prior})


def inspect(project, module):
    """Preserve the existing clues and merge matching additions across revisions."""
    prior = readiness.inspect(project, module)
    extras = {}
    for side, snapshot in (("base", project.base), ("target", project.target)):
        if snapshot is None:
            continue
        kinds = {kind for scope, kind, _ in prior if scope in (side, "both")}
        support = (project.support or {}).get(side) or {}
        for clue in _extra(snapshot, module, support, kinds):
            extras[clue] = "both" if clue in extras else side
    return prior + tuple((side, kind, text) for (kind, text), side in extras.items())


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    data = sys.stdin.buffer.read(_MAX_INPUT + 1)
    if len(data) > _MAX_INPUT:
        raise SystemExit(1)
    print(json.dumps(_scan(*json.loads(data))))
