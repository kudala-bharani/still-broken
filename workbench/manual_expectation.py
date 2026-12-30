"""Read a manual return value using the probe's result types and limits."""

from __future__ import annotations

import ast
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    # -I excludes the current directory. Only add the trusted application.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import expressions, probe_worker

_EDITOR_LIMIT = 32_000
_SOURCE_BYTES = 4 * _EDITOR_LIMIT
_INVALID = (
    "Use one Python literal such as 3, True or 'text'. "
    "Use unique, hashable dictionary keys and keep the encoded result within 32 KiB."
)
_TOO_LONG = "Keep edits within 32,000 characters or check a smaller part of the result."


def parse(source: str) -> dict:
    """Only the disposable worker parses Python. The host checks its result as usual."""
    from . import isolate

    if type(source) is not str or not source:
        raise ValueError(_INVALID)
    if len(source) > _SOURCE_BYTES:
        raise ValueError(_TOO_LONG)
    try:
        raw = source.encode()
        if len(raw) > _SOURCE_BYTES:
            raise ValueError
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(Path(__file__).resolve())],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
            timeout=3,
            check=True,
        )
        result = isolate._response(proc.stdout)
        if result["status"] == "ok":
            return result
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    raise ValueError(_TOO_LONG if len(source) > _EDITOR_LIMIT else _INVALID)


def _literal(node, depth=0):
    """Build only plain Python data. The probe will encode all type tags itself."""
    if depth > probe_worker.MAX_DEPTH:
        raise ValueError
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp):
        # Use the existing signed-number grammar without counting a sign as nesting.
        return expressions._literal(node, {})

    def child(part):
        return _literal(part, depth + 1)

    if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) <= probe_worker.MAX_ITEMS:
        items = [child(part) for part in node.elts]
        return tuple(items) if isinstance(node, ast.Tuple) else items
    if isinstance(node, ast.Dict) and len(node.keys) <= probe_worker.MAX_ITEMS:
        result = {}
        for key, part in zip(node.keys, node.values, strict=True):
            name = child(key)
            # Reject collisions such as True and 1 before Python drops a key.
            if name in result:
                raise ValueError
            result[name] = child(part)
        return result
    raise ValueError


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    raw = sys.stdin.buffer.read(_SOURCE_BYTES + 1)
    if len(raw) > _SOURCE_BYTES:
        raise SystemExit(1)
    source = raw.decode()
    value = _literal(ast.parse(source.strip(), mode="eval").body)
    message = probe_worker.encode({"status": "ok", "value": probe_worker._output(value)})
    # The UI copies repr() verbatim. Escaped bytes can exceed the editing limit
    # while both the original parser transport and the result stay in budget.
    if len(source) > _EDITOR_LIMIT and source != repr(value):
        raise SystemExit(1)
    sys.stdout.buffer.write(message)
