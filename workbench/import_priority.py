"""Prioritize reachable dependency clues in large packages after an import failure."""

from __future__ import annotations

from itertools import islice
import json
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import import_hints as hints

_ROOT = re.compile(r"^(?:from|import)[ \t]+([A-Za-z][A-Za-z0-9_]{0,63})\b", re.M)


def _trace(module, sources, roots):
    """Only the disposable parser calls this. Stay within the existing graph limits."""
    if len(sources) <= hints._MAX_VISITS:
        return hints._trace(module, sources, roots)
    available = set(roots)
    # Text matches can only change traversal order. A hint still requires a
    # reachable, unconditional import from the bounded AST reader.
    promising = {
        name
        for name, (_, text) in sources.items()
        if any(m[1] not in available and m[1] not in sys.stdlib_module_names for m in _ROOT.finditer(text))
    }
    seen, missing = set(), {}
    remaining = hints._MAX_EDGES

    def visit(name, depth):
        nonlocal remaining
        if depth > 4:
            return
        parts = name.split(".")
        # Start at the requested module. A busy initializer can otherwise use
        # up the entire visit budget before we inspect the selected operation.
        for i in range(len(parts), 0, -1):
            current = ".".join(parts[:i])
            if current in seen or current not in sources:
                continue
            if not remaining or len(seen) >= hints._MAX_VISITS:
                return
            seen.add(current)
            package, text = sources[current]
            edges = list(islice(hints._imports(text, parts[:i] if package else parts[: i - 1]), remaining))
            remaining -= len(edges)
            # Keep direct external imports and promising children in source
            # order, ahead of other local branches.
            edges.sort(key=lambda e: e[0].partition(".")[0] in available and e[0] not in promising)
            for target, line, local in edges:
                if len(missing) >= hints._MAX_CANDIDATES:
                    return
                root = target.partition(".")[0]
                if root in sys.stdlib_module_names:
                    continue
                if root in available:
                    if target in sources:
                        visit(target, depth + 1)
                elif not local and hints._PUBLIC.fullmatch(root):
                    missing.setdefault(root, (current, line))

    visit(module, 0)
    return missing


def inspect(snapshot, module: str) -> list[dict]:
    """Keep source paths and validation on the host. Never import the checkout."""
    from . import index

    if type(module) is not str or not 0 < len(module) <= 512:
        return []
    if len(snapshot.files) <= hints._MAX_VISITS:
        return hints.inspect(snapshot, module)
    try:
        # The existing selector prefers siblings. For a package, its
        # initializer's siblings are the immediate children of that package.
        package = module.replace(".", "/") + "/__init__.py" in snapshot.files
        sources, paths = hints._sources(snapshot, module + ".__init__" if package else module)
        if module not in sources:
            return []
        roots = {index._module(path).partition(".")[0] for path in snapshot.files}
        data = json.dumps([module, sources, sorted(roots)], ensure_ascii=False).encode()
        if len(data) > hints._MAX_INPUT:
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
        rows = json.loads(result.stdout)
        if type(rows) is not dict or len(rows) > hints._MAX_CANDIDATES:
            return []
        found = []
        for name, (origin, line) in rows.items():
            if (
                hints._PUBLIC.fullmatch(name)
                and not index._exclusion(name)
                and name not in roots
                and name not in sys.stdlib_module_names
                and origin in paths
                and type(line) is int
                and 0 < line <= sources[origin][1].count("\n") + 1
                and name in sources[origin][1]
            ):
                found.append({"module": name, "path": paths[origin], "line": line})
                if len(found) == hints._MAX_HINTS:
                    break
        return found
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
    raw = sys.stdin.buffer.read(hints._MAX_INPUT + 1)
    if len(raw) > hints._MAX_INPUT:
        raise SystemExit(1)
    print(json.dumps(_trace(*json.loads(raw))))
