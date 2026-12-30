"""Opt-in synthetic self-version metadata for an indexed package.

The checkout's Python modules stay unchanged. Each worker receives a fixed,
inert METADATA file for the explicitly chosen package, never an installation.
"""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, replace
import hashlib
import json
import keyword
from pathlib import Path
import re
import subprocess
import sys
from types import MappingProxyType
import unicodedata

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import contract, import_hints, index, isolate, setup_guidance

VERSION = "0+unknown"
_MODE = "distribution_metadata"
_DOMAIN = "still-broken/distribution-metadata/v1"
_INVALID = "Choose one public top-level package from the checkout for version metadata."
_UNSAFE = (
    "This package needs its own metadata. Only an unambiguous installed-version lookup "
    "in the package initializer or its passive _version.py can use synthetic metadata."
)
_PACKAGE_BYTES = 3 * 1024 * 1024
_TOO_LARGE = "The metadata and source must fit the existing snapshot and worker limits."
_UNPREPARED = "Reopen both checkouts with the same explicit distribution metadata setting."
_IMPORT_STATE = {"__name__", "__package__", "__path__", "__spec__", "__loader__", "__builtins__"}
_RESERVED = {name.casefold() for name in sys.stdlib_module_names} | {
    "sitecustomize",
    "usercustomize",
    "importlib_metadata",
    "workbench",
    "probe_worker",
    "stillbroken",
}


def _material(name):
    if (
        type(name) is not str
        or not import_hints._PUBLIC.fullmatch(name)
        or name.endswith("_")
        or "__" in name
        or keyword.iskeyword(name)
        or name.casefold() in _RESERVED
        or name.casefold().startswith("test_regression_")
        or index._exclusion(name, directory=True)
    ):
        raise ValueError(_INVALID)
    path = f"{name}-{VERSION}.dist-info/METADATA"
    data = f"Metadata-Version: 2.1\nName: {name}\nVersion: {VERSION}\n\n".encode("ascii")
    return path, data


def _fallback(node):
    """The stdlib import with its one historical ImportError backport fallback."""
    if (
        not isinstance(node, ast.Try)
        or len(node.body) != 1
        or len(node.handlers) != 1
        or node.orelse
        or node.finalbody
    ):
        return False
    branch = node.handlers[0]
    return (
        isinstance(branch.type, ast.Name)
        and branch.type.id == "ImportError"
        and not branch.name
        and len(branch.body) == 1
        and ast.unparse(node.body[0]) == "import importlib.metadata as importlib_metadata"
        and ast.unparse(branch.body[0]) == "import importlib_metadata"
    )


def _evidence(name, source):
    """Called only by the bounded syntax reader. Never execute project code."""
    tree = ast.parse(source)
    body = tree.body
    allowed_literals = set()
    assignment = None
    for i, node in enumerate(body):
        if i == 0 and ast.get_docstring(tree, clean=False) is not None:
            continue
        if _fallback(node):
            node = body[i] = node.body[0]
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            if getattr(node, "is_lazy", False) or any(
                (a.asname or a.name.partition(".")[0])
                in _IMPORT_STATE | {"*", "__version__", "ImportError"}
                for a in node.names
            ):
                return False
            continue
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            if node.targets[0].id == "__version__":
                if (
                    assignment is not None
                    or not i
                    or not isinstance(body[i - 1], (ast.Import, ast.ImportFrom))
                ):
                    return False
                assignment = node
                continue
            if node.targets[0].id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
                allowed_literals.update(v for v in node.value.elts if isinstance(v, ast.Constant))
        if assignment is None:
            return False
    if not assignment or not setup_guidance._metadata(name, ast.unparse(tree)):
        return False
    function = assignment.value.func
    while isinstance(function, ast.Attribute):
        function = function.value
    if not isinstance(function, ast.Name):
        return False
    # Reject reads or rewrites that could change what a check observes. The
    # export name may appear as a literal in __all__, or only as the binding.
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Name)
            and node.id == function.id
            and node is not function
            and not isinstance(node.ctx, ast.Del)
        ):
            return False
        if isinstance(node, ast.Name) and node.id == "__version__" and node is not assignment.targets[0]:
            return False
        if isinstance(node, ast.Attribute) and node.attr == "__version__":
            return False
        if isinstance(node, ast.Constant) and node.value == "__version__" and node not in allowed_literals:
            return False
    return True


def _body(tree):
    return tree.body[1:] if ast.get_docstring(tree, clean=False) is not None else tree.body


def _target(stmt):
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
        return stmt.targets[0].id
    return ""


def _direct_import(node, name, member, source="_version"):
    return (
        isinstance(node, ast.ImportFrom)
        and (node.level, node.module) in ((1, source), (0, name + "." + source))
        and len(node.names) == 1
        and node.names[0].name == member
        and not node.names[0].asname
        and not getattr(node, "is_lazy", False)
    )


def _exports(name, tree, sources):
    """One version export alongside direct imports of indexed local modules."""
    bound = set()
    exports = None
    for stmt in _body(tree):
        if _target(stmt) == "__all__" and isinstance(stmt.value, (ast.Tuple, ast.List)):
            if exports is not None or not all(
                isinstance(item, ast.Constant) and type(item.value) is str for item in stmt.value.elts
            ):
                return False
            exports = [item.value for item in stmt.value.elts]
            continue
        if _direct_import(stmt, name, "__version__"):
            if "__version__" in bound:
                return False
            bound.add("__version__")
            continue
        if not isinstance(stmt, ast.ImportFrom) or getattr(stmt, "is_lazy", False):
            return False
        for alias in stmt.names:
            module = stmt.module or alias.name
            if stmt.level == 1:
                module = name + "." + module
            local = alias.asname or alias.name
            if (
                stmt.level > 1
                or module not in sources
                or "_version" in module.split(".")
                or alias.name.startswith(("_", "*"))
                or local.startswith("_")
                or local in bound
            ):
                return False
            bound.add(local)
    return "__version__" in bound and (
        exports is None or len(exports) == len(set(exports)) and set(exports) <= bound
    )


def _formatted(value, symbol, flag=None):
    """Only insert a string unchanged and optionally describe a binary suffix."""
    if not isinstance(value, ast.JoinedStr):
        return False
    seen = []
    for part in value.values:
        if isinstance(part, ast.Constant):
            continue
        if not isinstance(part, ast.FormattedValue) or part.conversion != -1 or part.format_spec:
            return False
        expr = part.value
        if isinstance(expr, ast.Name) and expr.id == symbol:
            seen.append(symbol)
        elif (
            flag
            and isinstance(expr, ast.IfExp)
            and isinstance(expr.test, ast.Name)
            and expr.test.id == flag
            and all(isinstance(s, ast.Constant) and type(s.value) is str for s in (expr.body, expr.orelse))
        ):
            seen.append(flag)
        else:
            return False
    return seen == ([symbol, flag] if flag else [symbol])


def _version_display(body):
    """An optional private f-string. Reject branches on the version or arbitrary setup."""
    flag = None
    if len(body) == 2:
        test = body[0]
        flag = _target(test)
        if not re.fullmatch("_[A-Z][A-Z0-9_]*", flag) or not isinstance(test.value, ast.Call):
            return None
        call = test.value
        if ast.unparse(call.func) != "__file__.endswith" or call.keywords or len(call.args) != 1:
            return None
        suffix = call.args[0]
        items = suffix.elts if isinstance(suffix, ast.Tuple) else [suffix]
        if not items or not all(isinstance(v, ast.Constant) and v.value in (".so", ".pyd") for v in items):
            return None
    label = _target(body[-1])
    if (
        label != flag
        and re.fullmatch("_[A-Z][A-Z0-9_]*", label)
        and _formatted(body[-1].value, "__version__", flag)
    ):
        return label
    return None


def _bindings(tree):
    """Count even conditional and nested bindings. Ambiguous targets are ineligible."""
    result = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            result[node.id] += 1
        elif isinstance(node, ast.alias):
            result[node.asname or node.name.partition(".")[0]] += 1
        elif isinstance(node, ast.arg):
            result[node.arg] += 1
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            result.update(node.names)
        elif isinstance(node, ast.MatchMapping):
            result[node.rest] += 1
        elif isinstance(
            node,
            (
                ast.ClassDef,
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ExceptHandler,
                ast.MatchAs,
                ast.MatchStar,
            ),
        ):
            result[node.name] += 1
    return result


def _version_option(args):
    if not 1 <= len(args) <= 2 or not all(
        isinstance(arg, ast.Constant) and type(arg.value) is str for arg in args
    ):
        return False
    return args[-1].value in ("--version", "--version-number") and (
        len(args) == 1 or bool(re.fullmatch(r"--?[vV][nN]?", args[0].value))
    )


def _parser_labels(fn, label, banner):
    """Only direct argparse setup. Reject reads or escaping aliases of these local objects."""
    local = _bindings(fn)
    parsers, groups, uses, labels = set(), set(), set(), set()
    for stmt in fn.body:
        if isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Name) and stmt.value.id in parsers:
            uses.add(stmt.value)
            continue
        if not isinstance(stmt, (ast.Assign, ast.Expr)) or not isinstance(stmt.value, ast.Call):
            continue
        call = stmt.value
        target = _target(stmt)
        if target and local[target] != 1:
            continue
        if not isinstance(call.func, ast.Attribute) or not isinstance(call.func.value, ast.Name):
            continue
        owner, method = call.func.value, call.func.attr
        options = {kw.arg: kw.value for kw in call.keywords}
        if target and owner.id == "argparse" and method == "ArgumentParser":
            usage = options.pop("usage", None)
            if call.args or not options.keys() <= {"prog", "add_help", "description", "epilog"}:
                continue
            if not all(isinstance(value, ast.Constant) for value in options.values()):
                continue
            parsers.add(target)
            if isinstance(usage, ast.Name) and usage.id == banner:
                labels.add(usage)
        elif owner.id in parsers | groups:
            if target and method in ("add_argument_group", "add_mutually_exclusive_group"):
                groups.add(target)
                uses.add(owner)
            elif isinstance(stmt, ast.Expr) and method == "add_argument":
                uses.add(owner)
                version = options.get("version")
                action = options.get("action")
                if (
                    _version_option(call.args)
                    and options.keys() <= {"action", "version", "help"}
                    and ("help" not in options or isinstance(options["help"], ast.Constant))
                    and isinstance(action, ast.Constant)
                    and action.value == "version"
                    and isinstance(version, ast.Name)
                    and version.id == label
                ):
                    labels.add(version)
    if labels:
        names = parsers | groups
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Name)
                and isinstance(node.ctx, ast.Load)
                and node.id in names
                and node not in uses
            ):
                return set()
    return labels


def _banner_module(name, tree, label):
    """One local display constant and, optionally, the same text in its module help."""
    body = _body(tree)
    if len(body) not in (2, 3) or not _direct_import(body[0], name, label):
        return None
    banner = _target(body[1])
    if not re.fullmatch("[A-Z][A-Z0-9_]*", banner) or not _formatted(body[1].value, label):
        return None
    if len(body) == 3 and (_target(body[2]) != "__doc__" or not _formatted(body[2].value, banner)):
        return None
    return banner


def _terminal(tree, label, protected, allowed, display=None):
    """Recognize a version banner consumed only by print or argparse help."""
    banner = None
    for stmt in tree.body:
        if re.fullmatch("[A-Z][A-Z0-9_]*", _target(stmt)) and _formatted(stmt.value, display or label):
            if banner is not None or _target(stmt) in protected:
                return False
            banner = _target(stmt)
            protected.add(banner)
            allowed.update(ast.walk(stmt))

    bound = _bindings(tree)
    if bound["print"] or bound["argparse"] > 1:
        return False
    terminal = set()
    argparse = any(isinstance(n, ast.Import) and ast.unparse(n) == "import argparse" for n in tree.body)
    if argparse:
        for fn in tree.body:
            if isinstance(fn, ast.FunctionDef):
                terminal.update(_parser_labels(fn, label, banner or display))
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if (
                isinstance(call.func, ast.Name)
                and call.func.id == "print"
                and not call.keywords
                and len(call.args) == 1
                and isinstance(call.args[0], ast.Name)
                and call.args[0].id in (banner, label, display)
            ):
                terminal.add(call.args[0])
    allowed.update(terminal)
    return not display or any(node.id in (display, banner) for node in terminal)


def _passive(name, packet):
    """Only the bounded child parses the initializer, version and all package consumers."""
    packages = {module for module, (package, _) in packet.items() if package}
    sources = {module: text for module, (_, text) in packet.items()}
    key = name + "._version"
    init = sources.pop(name)
    version = sources.pop(key)
    initializer = ast.parse(init)
    if not setup_guidance._metadata(name, init, version):
        return False
    body = _body(ast.parse(version))
    if (
        len(body) not in (2, 3, 4)
        or ast.unparse(body[0])
        not in (
            "from importlib import metadata",
            "from importlib.metadata import version",
            "import importlib.metadata",
        )
        or _target(body[1]) != "__version__"
    ):
        return False
    label = _version_display(body[2:]) if len(body) > 2 else ""
    if label is None:
        return False
    protected = {"__version__", "_version", "metadata", "importlib_metadata"}
    allowed = set()
    trees = {module: ast.parse(source) for module, source in sources.items()}
    # A subpackage's own fixed release does not consult the synthetic metadata.
    # Exempt only its assignment target. Every read and rewrite is still checked.
    for module in packages & trees.keys():
        versions = [stmt for stmt in trees[module].body if _target(stmt) == "__version__"]
        if len(versions) == 1:
            fixed = versions[0].value
            if (
                isinstance(fixed, ast.Constant)
                and type(fixed.value) is str
                and re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", fixed.value)
            ):
                allowed.add(versions[0].targets[0])
    source = display = None
    consumer = None
    if label:
        protected.add(label)
        for module, tree in trees.items():
            banner = _banner_module(name, tree, label)
            if not banner:
                continue
            if source or module in packages or module.count(".") != 1:
                return False
            source, display = module.split(".")[1], banner
            protected.update((display, "__doc__"))
            allowed.update(ast.walk(tree))
        for module, tree in trees.items():
            if tree in allowed:
                continue
            imports = [node for node in tree.body if _direct_import(node, name, label)]
            delegated = [
                node for node in tree.body if source and _direct_import(node, name, display, source)
            ]
            if not (imports or delegated):
                continue
            if (
                len(imports) > 1
                or len(delegated) > 1
                or (consumer and delegated)
                or module.count(".") != 1
                or module in packages
                or not _terminal(
                    tree, label if imports else None, protected, allowed, display if delegated else None
                )
            ):
                return False
            for stmt in imports + delegated:
                allowed.update(ast.walk(stmt))
            if delegated:
                consumer = module
    if source and not consumer:
        return False
    exports = trees.keys() - ({name + "." + source, consumer} if source else set())
    if not _exports(name, initializer, exports):
        return False
    if any(
        isinstance(n, ast.alias) and n.name in protected - {"__version__"} for n in ast.walk(initializer)
    ):
        return False
    # Inspect identifier fields as well as literal references (e.g. getattr,
    # format templates). Never try to evaluate dynamic expressions.
    pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(protected))) + r")\b")
    for tree in trees.values():
        for node in ast.walk(tree):
            if node in allowed:
                continue
            if isinstance(node, ast.ImportFrom) and node.module == "importlib.metadata":
                if node.level or any(a.name not in ("EntryPoints", "entry_points") for a in node.names):
                    return False
                continue
            if isinstance(node, ast.alias) and node.name == "*":
                return False
            if isinstance(node, ast.Name) and node.id in (
                "eval",
                "exec",
                "__import__",
                "globals",
                "locals",
                "setattr",
                "delattr",
                "get_distribution",
            ):
                return False
            if isinstance(node, ast.Attribute) and node.attr in (
                "format_help",
                "format_usage",
                "usage",
                "_actions",
                "_group_actions",
                "register",
                "get_distribution",
            ):
                return False
            if (
                isinstance(node, ast.Attribute)
                and not isinstance(node.ctx, ast.Load)
                and node.attr in ("ArgumentParser", "add_argument_group", "add_argument", "print")
            ):
                return False
            for _, field in ast.iter_fields(node):
                if isinstance(field, str) and (
                    pattern.search(field) or source and source in field.split(".")
                ):
                    return False
    return True


def _eligible(name, source, *, passive=False):
    try:
        command = [sys.executable, "-IBS", "-X", "utf8", str(Path(__file__).resolve()), name]
        if passive:
            command.append("--passive")
        job = subprocess.run(
            command,
            input=source.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
            timeout=2,
            check=True,
        )
        return job.stdout == b"yes"
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return False


def _identity(original, path, data, files):
    digest = hashlib.sha256()
    for key, value in sorted(files.items()):
        for part in (key.encode(), value):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return contract.fingerprint([_DOMAIN, original, path, data.decode("ascii"), digest.hexdigest()])


@dataclass(frozen=True, slots=True)
class Support:
    snapshot: index.Snapshot
    distribution: str

    def info(self):
        path, data = _material(self.distribution)
        return {
            "mode": _MODE,
            "distribution": self.distribution,
            "version": VERSION,
            "metadata_sha256": hashlib.sha256(data).hexdigest(),
            "original_digest": self.snapshot._stats["original_digest"],
            "digest": self.snapshot.digest,
            "caveated": True,
            "added": [path],
            "diagnostics": [
                f"Exploratory only. Supplied {self.distribution} with synthetic installed version "
                f"{VERSION}. Version-dependent behavior may differ."
            ],
        }


def prepare(snapshot, name: str) -> Support:
    """Validate one local source package. Apply after other checkout support."""
    path, data = _material(name)
    stats = snapshot._stats
    if _MODE in stats:
        raise ValueError("Apply distribution metadata only once per snapshot.")
    if stats["truncated"] or set(stats["skipped"]) - {"hidden", "excluded_directory", "excluded_script"}:
        raise ValueError("Resolve skipped or oversized source files before adding version metadata.")
    init = name + "/__init__.py"
    files = snapshot.files
    if init not in files:
        raise ValueError(_INVALID)
    try:
        isolate._source_files(files, name)
    except (ValueError, TypeError, RuntimeError):
        raise ValueError(_INVALID) from None
    size = sum(map(len, files.values())) + len(data)
    if (
        len(files) + stats["test_files"] + 1 > index.MAX_FILES
        or size + stats["test_bytes"] > index.MAX_BYTES
        or len(files) + 2 > isolate.MAX_FILES
        or size + 256 * 1024 > isolate.MAX_BYTES
        or len(data) > min(index.MAX_FILE_BYTES, isolate.MAX_FILE_BYTES)
    ):
        raise ValueError(_TOO_LARGE)
    sensitive = False
    shadows_argparse = False
    for key, content in files.items():
        root = key.partition("/")[0].removesuffix(".py")
        normalized = re.sub("_+", "_", unicodedata.normalize("NFKC", root).casefold())
        if normalized == "argparse":
            shadows_argparse = True
        if (
            normalized in ("importlib", "importlib_metadata")
            or normalized == name.casefold()
            and root != name
        ):
            raise ValueError(_INVALID)
        if (
            key.startswith(name + "/")
            and key != init
            and any(
                word in content for word in (b"__version__", b"importlib.metadata", b"importlib_metadata")
            )
        ):
            sensitive = True
    # Match display text to runtime bytes, rejecting wheel-only modules.
    sources, _ = import_hints._sources(snapshot, name)
    if name not in sources or not sources[name][0]:
        raise ValueError(_UNSAFE)
    if sensitive:
        modules = {index._module(key) for key in files if key.startswith(name + "/")}
        if shadows_argparse or name + "/_version.py" not in files or not modules <= sources.keys():
            raise ValueError(_UNSAFE)
        packet = json.dumps({m: sources[m] for m in sorted(modules)}, ensure_ascii=False)
        if len(packet.encode()) > _PACKAGE_BYTES or not _eligible(name, packet, passive=True):
            raise ValueError(_UNSAFE)
    elif not _eligible(name, sources[name][1]):
        raise ValueError(_UNSAFE)
    updated = MappingProxyType(
        {
            **stats,
            _MODE: name,
            "distribution_input_digest": snapshot.digest,
            "original_digest": stats.get("original_digest", snapshot.digest),
        }
    )
    digest = _identity(snapshot.digest, path, data, files)
    return Support(replace(snapshot, digest=digest, _stats=updated), name)


def verify(snapshot, name: str):
    path, data = _material(name)
    stats = snapshot._stats
    if stats.get(_MODE) != name or snapshot.digest != _identity(
        stats.get("distribution_input_digest"), path, data, snapshot.files
    ):
        raise ValueError(_UNPREPARED)


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    passive = sys.argv[2:] == ["--passive"]
    limit = _PACKAGE_BYTES if passive else index.MAX_FILE_BYTES
    raw = sys.stdin.buffer.read(limit + 1)
    if len(raw) <= limit and (
        _passive(sys.argv[1], json.loads(raw)) if passive else _evidence(sys.argv[1], raw.decode("utf8"))
    ):
        sys.stdout.write("yes")
