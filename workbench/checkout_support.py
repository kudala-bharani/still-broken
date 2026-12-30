"""Opt-in, separately identified runtime metadata for a frozen Python checkout."""

from __future__ import annotations

import ast
from dataclasses import dataclass, replace
import hashlib
from pathlib import Path
import re
import subprocess
import sys
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .index import Snapshot


_VERSION_FILE = b'__version__ = "0+unknown"\n'
_PACKAGE = re.compile(r"([a-zA-Z][a-zA-Z0-9_]{0,127})/__init__\.py")
_NORMAL_EXCLUSIONS = {"hidden", "excluded_directory", "excluded_script"}
_IMPORT_STATE = {"__name__", "__package__", "__path__", "__spec__", "__loader__", "__builtins__"}


@dataclass(frozen=True, slots=True)
class Support:
    """Keep provenance alongside the execution snapshot, including when nothing changed."""

    snapshot: Snapshot
    original_digest: str
    mode: str
    added: tuple[str, ...]
    diagnostics: tuple[str, ...]

    @property
    def caveated(self) -> bool:
        return bool(self.added)

    def info(self) -> dict:
        return {
            "mode": self.mode,
            "original_digest": self.original_digest,
            "digest": self.snapshot.digest,
            "added": list(self.added),
            "diagnostics": list(self.diagnostics),
            "caveated": self.caveated,
        }


def _inspect(package, source):
    # Only the bounded parser subprocess calls this. A comment, string or
    # import under a try/if must never trigger a change to import resolution.
    body = ast.parse(source.decode("utf-8-sig")).body
    imports = [
        node
        for node in body
        if isinstance(node, ast.ImportFrom)
        and (node.level, node.module) in ((1, "_version"), (0, package + "._version"))
    ]
    if not imports:
        return "absent"
    if len(imports) != 1 or len(imports[0].names) != 1:
        return "unsupported"
    name = imports[0].names[0]
    if name.name != "__version__" or name.asname is not None:
        return "unsupported"

    exports = 0
    for node in body:
        if node is imports[0]:
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            if isinstance(node, ast.ImportFrom) and "_version" in (node.module or ""):
                return "unsupported"
            if any(
                alias.name == "*"
                or "_version" in alias.name
                or "_version" in (alias.asname or "")
                or (alias.asname or alias.name.split(".", 1)[0]) in _IMPORT_STATE | {"__all__"}
                for alias in node.names
            ):
                return "unsupported"
            continue
        # Accept simple export lists and other literal string collections.
        # No expressions, branches, wildcard imports, calls or executable definitions.
        if not (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id not in _IMPORT_STATE
            and "_version" not in node.targets[0].id
            and isinstance(node.value, (ast.Tuple, ast.List, ast.Set))
            and all(isinstance(n, ast.Constant) and type(n.value) is str for n in node.value.elts)
        ):
            return "unsupported"
        if node.targets[0].id == "__all__":
            if (
                isinstance(node.value, ast.Set)
                or [n.value for n in node.value.elts].count("__version__") != 1
            ):
                return "unsupported"
            exports += 1
    return "export" if exports == 1 else "unsupported"


def _check(package, data):
    # Match the indexer's separation between the application and the Python parser.
    try:
        result = subprocess.run(
            [sys.executable, "-IBS", str(Path(__file__).resolve()), package],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=True,
        )
        return {b"absent": None, b"export": "export", b"unsupported": "unsupported"}[result.stdout]
    except (OSError, subprocess.SubprocessError, KeyError):
        return "error"


def _with_version(snapshot, path):
    # Domain-separate this identity from both ordinary indexes and future
    # support policies. Keep the original ranking, display text and symbols.
    digest = hashlib.sha256(b"still-broken/version-files/v1\0")
    for part in (snapshot.digest.encode(), path.encode(), _VERSION_FILE):
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    files = MappingProxyType({**snapshot.files, path: _VERSION_FILE})
    stats = MappingProxyType(
        {
            **snapshot._stats,
            "files": len(files),
            "bytes": snapshot._stats["bytes"] + len(_VERSION_FILE),
            "compatibility_version_file": path,
            "original_digest": snapshot.digest,
        }
    )
    return replace(snapshot, digest=digest.hexdigest(), files=files, _stats=stats)


def prepare(snapshot: Snapshot, *, version_files: bool = False) -> Support:
    """Diagnose an import gap. Only explicit opt-in can change the execution snapshot."""
    from . import index

    if type(version_files) is not bool:
        raise ValueError("Choose version file support explicitly with True or False.")
    stats = snapshot.info()
    if "compatibility_version_file" in stats:
        raise ValueError("Start with the original indexed snapshot.")
    mode = "version_files" if version_files else "strict"

    def unchanged(*messages):
        return Support(snapshot, snapshot.digest, mode, (), messages)

    candidates = [
        match[1]
        for path, data in snapshot.files.items()
        if (match := _PACKAGE.fullmatch(path)) and re.search(rb"\b_version\b", data)
    ]
    if not candidates:
        return unchanged()
    if len(candidates) > 1:
        return unchanged("Multiple package initializers mention _version. Check one package at a time.")
    package = candidates[0]
    init = package + "/__init__.py"
    stem = package + "/_version"
    path = stem + ".py"
    if any(
        key.casefold() == path.casefold() or key.casefold().startswith(stem.casefold() + "/")
        for key in snapshot.files
    ):
        return unchanged()
    status = _check(package, snapshot.files[init])
    if status is None:
        return unchanged()
    if status == "error":
        return unchanged("Could not inspect the package initializer. Check the generated version file.")
    missing = f"{init} imports a module missing from this snapshot. Include the project's own {path}."
    if (
        stats["truncated"]
        or set(stats["skipped"]) - _NORMAL_EXCLUSIONS
        or stats["files"] + stats["test_files"] >= index.MAX_FILES
        or stats["bytes"] + stats["test_bytes"] + len(_VERSION_FILE) > index.MAX_BYTES
    ):
        return unchanged(
            missing, "Resolve skipped or oversized source files before using compatibility mode."
        )
    if (
        status != "export"
        or package in sys.stdlib_module_names
        or any(b"_version" in content for key, content in snapshot.files.items() if key != init)
    ):
        return unchanged(missing, "Version use may affect behavior. Use the project's real metadata.")
    if not version_files:
        return unchanged(missing, "For exploratory calls only, version file support can supply 0+unknown.")
    return Support(
        _with_version(snapshot, path),
        snapshot.digest,
        mode,
        (path,),
        (f"Compatibility only. Added {path} with synthetic __version__ = 0+unknown for this run.",),
    )


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    if sys.platform.startswith("linux"):
        limit = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    sys.stdout.write(_inspect(sys.argv[1], sys.stdin.buffer.read()))
