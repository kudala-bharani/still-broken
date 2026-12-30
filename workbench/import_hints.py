"""Suggest source locations to inspect after an isolated package import failed.

Only the bounded child parses Python. Neither side imports the project, consults
the host's installed packages or processes an exception from the worker.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import subprocess
import sys

_MAX_BYTES = 1536 * 1024
_MAX_INPUT = 3 * 1024 * 1024
_MAX_FILES = 64
_MAX_VISITS = 16
_MAX_EDGES = 256
_MAX_HINTS = 6
_MAX_CANDIDATES = 4 * _MAX_HINTS  # Allow room for the host’s sensitive-name filter.
_PUBLIC = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,63}")


def _imports(source, package):
    """Read only unconditional statements in the module body, in source order."""
    for node in ast.parse(source).body:
        if getattr(node, "is_lazy", False):
            continue
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, alias.lineno, False
        elif isinstance(node, ast.ImportFrom) and not any(a.name == "*" for a in node.names):
            if node.level > len(package):
                continue
            base = package[: len(package) + 1 - node.level] if node.level else []
            if node.module:
                base.append(node.module)
            name = ".".join(base)
            yield name, node.lineno, bool(node.level)
            # 'from . import child' may itself load another indexed file.
            for alias in node.names:
                yield name + "." + alias.name, node.lineno, True


def _trace(module, sources, roots):
    available = set(roots)
    seen, missing = set(), {}
    edges = 0

    def visit(name, depth):
        nonlocal edges
        if depth > 4:
            return
        parts = name.split(".")
        for i in range(1, len(parts) + 1):
            current = ".".join(parts[:i])
            if current in seen or current not in sources:
                continue
            if len(seen) >= _MAX_VISITS:
                return
            seen.add(current)
            package, text = sources[current]
            for target, line, local in _imports(text, parts[:i] if package else parts[: i - 1]):
                edges += 1
                if edges > _MAX_EDGES or len(missing) >= _MAX_CANDIDATES:
                    return
                root = target.partition(".")[0]
                if root in sys.stdlib_module_names:
                    continue
                if root in available:
                    if target in sources:
                        visit(target, depth + 1)
                elif not local and _PUBLIC.fullmatch(root):
                    missing.setdefault(root, (current, line))

    visit(module, 0)
    return missing


def _sources(snapshot, module):
    """Match checkout display paths to runtime bytes. Never parse wheel-only files."""
    from . import index

    found = {}
    for path, text in snapshot._texts.items():
        runtime = index._import_path(path, snapshot.name, snapshot._texts)
        if runtime in snapshot.files:
            found[index._module(runtime)] = (runtime, path, text)

    def order(name):
        # Reserve space for the requested module and its parents, then neighbors.
        return (
            name != module and not module.startswith(name + "."),
            name.rpartition(".")[0] != module.rpartition(".")[0],
            name.partition(".")[0] != module.partition(".")[0],
            name,
        )

    remaining = _MAX_BYTES
    paths, sources = {}, {}
    for name in sorted(found, key=order)[:_MAX_FILES]:
        runtime, path, text = found[name]
        data = snapshot.files[runtime]
        if len(data) > remaining or len(data) > index.MAX_FILE_BYTES:
            continue
        *dirs, filename = path.split("/")
        if index._exclusion(filename, top=not dirs) or any(
            index._exclusion(d, directory=True) for d in dirs
        ):
            continue
        if index._SECRET.search(data) or index._decode(data) != text:
            continue
        remaining -= len(data)
        paths[name] = path
        sources[name] = (runtime.endswith("/__init__.py"), text)
    return sources, paths


def inspect(snapshot, module: str) -> list[dict]:
    """Return source coordinates for up to six unresolved public import roots."""
    from . import index

    if type(module) is not str or not 0 < len(module) <= 512:
        return []
    try:
        sources, paths = _sources(snapshot, module)
        if module not in sources:
            return []
        roots = {index._module(path).partition(".")[0] for path in snapshot.files}
        data = json.dumps([module, sources, sorted(roots)], ensure_ascii=False).encode()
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
        if len(result.stdout) > 64 * 1024:
            return []
        hints = []
        for name, (origin, line) in json.loads(result.stdout).items():
            if (
                _PUBLIC.fullmatch(name)
                and not index._exclusion(name)
                and name not in roots
                and name not in sys.stdlib_module_names
                and origin in paths
                and type(line) is int
                and 0 < line <= sources[origin][1].count("\n") + 1
            ):
                hints.append({"module": name, "path": paths[origin], "line": line})
                if len(hints) == _MAX_HINTS:
                    break
        return hints
    except (
        OSError,
        subprocess.SubprocessError,
        AttributeError,
        TypeError,
        ValueError,
        KeyError,
        RecursionError,
        OverflowError,
    ):
        return []


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    raw = sys.stdin.buffer.read(_MAX_INPUT + 1)
    if len(raw) > _MAX_INPUT:
        raise SystemExit(1)
    print(json.dumps(_trace(*json.loads(raw))))
