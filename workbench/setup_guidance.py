"""Static setup clues for failed imports. No checkout reads, retries or changes to a receipt."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
import sys

_MAX_INPUT = 3 * 1024 * 1024
_MAX_IMPORTS = 256


def _nested(package, initializer, origin, line, modules):
    # A real outer package can have important setup. Only suggest opening a
    # nested package if the outer initializer is empty or just a docstring.
    tree = ast.parse(initializer)
    if tree.body and (len(tree.body) > 1 or ast.get_docstring(tree, clean=False) is None):
        return False
    for node in ast.parse(origin).body:
        if getattr(node, "is_lazy", False):
            continue
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names if a.lineno == line]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.lineno == line:
            names = [node.module]
        else:
            continue
        if any(name.partition(".")[0] == package and name in modules for name in names):
            return True
    return False


def _version_imports(body):
    """Allow a literal export list and a standard-library/backport import pair."""
    for node in body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "__all__"
            and isinstance(node.value, (ast.Tuple, ast.List))
            and all(isinstance(item, ast.Constant) and type(item.value) is str for item in node.value.elts)
        ):
            continue
        if (
            isinstance(node, ast.Try)
            and len(node.body) == len(node.handlers) == 1
            and not node.orelse
            and not node.finalbody
        ):
            primary, fallback = node.body[0], node.handlers[0]
            if (
                isinstance(primary, ast.Import)
                and len(primary.names) == 1
                and not getattr(primary, "is_lazy", False)
                and primary.names[0].name == "importlib.metadata"
                and isinstance(fallback.type, ast.Name)
                and fallback.type.id == "ImportError"
                and not fallback.name
                and len(fallback.body) == 1
                and isinstance(fallback.body[0], ast.Import)
                and len(fallback.body[0].names) == 1
                and not getattr(fallback.body[0], "is_lazy", False)
            ):
                other = fallback.body[0].names[0]
                if (
                    other.name == "importlib_metadata"
                    and primary.names[0].asname == (other.asname or other.name)
                    and primary.names[0].asname not in ("__name__", "__all__")
                ):
                    yield primary
                    continue
        yield node


def _metadata(package, initializer, version=None):
    # Only unconditional lookups in the initializer or its imported version file.
    body = ast.parse(initializer).body
    if version is not None:
        if not any(
            isinstance(n, ast.ImportFrom)
            and not getattr(n, "is_lazy", False)
            and (n.level, n.module) in ((1, "_version"), (0, package + "._version"))
            and any(a.name == "__version__" for a in n.names)
            for n in body
        ):
            return False
        body = ast.parse(version).body
    # In _version.py, __name__ denotes the submodule. In the initializer
    # trust it only through a docstring and imports that leave it intact.
    body = list(_version_imports(body))
    package_name = version is None
    for node, assignment in zip(body, body[1:]):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            package_name = False
            continue
        if any((a.asname or a.name.partition(".")[0]) in {"*", "__name__"} for a in node.names):
            package_name = False
        if (
            getattr(node, "is_lazy", False)
            or len(node.names) != 1
            or not isinstance(assignment, ast.Assign)
            or len(assignment.targets) != 1
            or not isinstance(assignment.targets[0], ast.Name)
            or assignment.targets[0].id != "__version__"
        ):
            continue
        alias = node.names[0]
        if alias.asname == "__all__":
            continue
        name = alias.asname or alias.name
        if isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            if (node.module, alias.name) == ("importlib", "metadata"):
                name += ".version"
            elif (node.module, alias.name) != ("importlib.metadata", "version"):
                continue
        elif alias.name == "importlib.metadata":
            name += ".version"
        else:
            continue
        call = assignment.value
        if not isinstance(call, ast.Call) or call.keywords or len(call.args) != 1:
            continue
        if ast.unparse(call.func) != name:
            continue
        arg = call.args[0]
        if isinstance(arg, ast.Constant) and arg.value == package:
            return True
        if package_name and isinstance(arg, ast.Name) and arg.id == "__name__":
            return True
    return False


def _missing(package, modules, candidates):
    """Return only an index into the host's list of known absent module names."""
    remaining = _MAX_IMPORTS
    for initializer, depth, text in modules:
        for node in ast.parse(text).body:
            if getattr(node, "is_lazy", False):
                continue
            if isinstance(node, ast.Import):
                names = (a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.level and node.level != depth:
                    continue
                names = [package + "." + node.module if node.level else node.module]
            else:
                # 'from . import name' may be a package attribute.
                continue
            for name in names:
                if remaining == 0:
                    return None
                remaining -= 1
                root, _, suffix = name.partition(".")
                part = suffix.partition(".")[0]
                if root != package or part not in candidates:
                    continue
                if part in ("version", "_version"):
                    if not (
                        initializer
                        and suffix == part
                        and isinstance(node, ast.ImportFrom)
                        and len(node.names) == 1
                        and node.names[0].name in ("version", "__version__")
                        and (node.names[0].asname or node.names[0].name) == "__version__"
                    ):
                        continue
                return candidates.index(part)
    return None


def _query(kind, *args):
    # Source parsing stays in a bounded interpreter. No text from its output
    # can enter a note, including source paths, exception messages or imports.
    raw = json.dumps([kind, args], ensure_ascii=False).encode()
    if len(raw) > _MAX_INPUT:
        return b""
    try:
        result = subprocess.run(
            [sys.executable, "-IBS", str(Path(__file__).resolve())],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
            timeout=2,
            check=True,
        )
        return result.stdout
    except (OSError, subprocess.SubprocessError):
        return b""


def _check(kind, *args):
    return _query(kind, *args) == b"yes"


def _absent_module(snapshot, module, sources):
    from . import index

    root = module.partition(".")[0]
    if root in sys.stdlib_module_names:
        return None
    # Only the selected module and its own package initializers must load.
    # Never guess from unrelated files, optional imports or a wheel overlay.
    modules = [
        (name == root, name.count(".") + int(package), text)
        for name, (package, text) in sources.items()
        if name == module or (package and module.startswith(name + "."))
    ]
    present = {
        path.casefold().partition("/")[2].partition("/")[0].removesuffix(".py")
        for path in snapshot.files
        if path.casefold().startswith(root.casefold() + "/")
    }
    # Use only fixed names from the index policy. The parser cannot supply
    # free-form labels, commands or filesystem paths to the UI.
    names = ["version", "_version"]
    names.extend(sorted(n for n in index._IGNORED if n.isidentifier() and not n.startswith("__")))
    candidates = [n for n in names if n not in present and any(n in text for _, _, text in modules)]
    if candidates:
        answer = _query("missing", root, modules, candidates)
        for i, name in enumerate(candidates):
            if answer == str(i).encode():
                return name
    return None


def _inspect(snapshot, module, hints):
    from . import import_hints, index

    root, _, rest = module.partition(".")
    might_be_nested = root in ("src", "lib", "python") and hints
    if (
        not import_hints._PUBLIC.fullmatch(root)
        or index._exclusion(root)
        or root + "/__init__.py" not in snapshot.files
    ):
        return {}
    sources, paths = import_hints._sources(snapshot, module)
    if module not in sources or root not in sources or not sources[root][0]:
        return {}
    initializer = sources[root][1]
    if "importlib" in initializer and _check("metadata", root, initializer):
        return {"metadata": paths[root]}
    version = root + "._version"
    if (
        version in sources
        and not sources[version][0]
        and _check("metadata", root, initializer, sources[version][1])
    ):
        return {"metadata": paths[version]}
    if missing := _absent_module(snapshot, module, sources):
        return {"missing": missing}

    package = rest.partition(".")[0]
    prefix = root + "." + package
    folder = root + "/" + package
    if (
        not might_be_nested
        or not import_hints._PUBLIC.fullmatch(package)
        or index._exclusion(package)
        or package in sys.stdlib_module_names
        or paths.get(prefix) != folder + "/__init__.py"
        or paths[root] != root + "/__init__.py"
        or sum(p.casefold().endswith(f"/{package.casefold()}/__init__.py") for p in snapshot.files) != 1
    ):
        return {}
    for hint in hints:
        if hint["module"] != package or not hint["path"].startswith(folder + "/"):
            continue
        origin = index._module(hint["path"])
        if paths.get(origin) == hint["path"] and _check(
            "nested",
            package,
            initializer,
            sources[origin][1],
            hint["line"],
            [m.removeprefix(root + ".") for m in sources if m.startswith(root + ".")],
        ):
            return {"folder": folder}
    return {}


def _metadata_action(project, module):
    """Only suggest the exact flag when both sealed inputs meet its rules."""
    from . import distribution

    root = module.partition(".")[0]
    if (project.support or {}).get("base", {}).get("distribution"):
        return "Temporary metadata is already active. Check for another missing dependency."
    try:
        for snapshot in (project.base, project.target):
            if snapshot is not None:
                distribution.prepare(snapshot, root)
    except (OSError, TypeError, AttributeError, ValueError, KeyError, RecursionError):
        return "Check the package’s own version files and setup instructions."
    return (
        f"If the tested behavior is independent of the version, reopen with --distribution-metadata {root} "
        "for an exploratory run using 0+unknown."
    )


def notes(project, module, issues):
    """Use only the approved snapshots and the existing static import hints."""
    from . import index

    failures = {row["side"]: row["imports"] for row in issues if row["kind"] == "import"}
    mode = ((project.support or {}).get("base") or {}).get("mode")
    raw_tables = mode == "literal_tables"
    table_advice = (
        "The worker received the selected dictionary files in their original form. If it ran out of memory, "
        "open Project setup and choose Rebuild the dictionaries in smaller modules. "
        "This changes the source used for execution and requires a separate review."
    )
    if not failures:
        if raw_tables and any(r["kind"] in ("runtime", "other") for r in issues):
            return [table_advice]
        return []
    facts = {}
    for side, hints in failures.items():
        snapshot = project.base if side == "base" else project.target
        try:
            facts[side] = _inspect(snapshot, module, hints)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
            facts[side] = {}
    result = []
    base, target = facts.get("base", {}), facts.get("target", {})
    folder = base.get("folder")
    if folder and (project.target is None or target.get("folder") == folder):
        package = folder.split("/")[-1]
        if project.target is None:
            action = f"Choose “One checkout only” and open {folder} as the project directory."
        else:
            action = (
                f"Choose “Two local checkouts”. Use the base checkout’s {folder} as the project directory "
                f"and the target checkout’s {folder} as the second checkout."
            )
        result.append(
            f"The source imports {package} directly. {action} "
            f"Review the new call using {package} in place of {folder.replace('/', '.')}."
        )
    elif any(failures.values()):
        result.append(
            "Check the imports against the project’s declared dependencies. "
            "For an exploratory run, use only trusted local pure Python wheels."
        )
    for side, row in (("base", base), ("target", target)):
        missing = row.get("missing")
        if not missing or (side == "target" and missing == base.get("missing")):
            continue
        scope = "this snapshot"
        if project.target is not None:
            scope = (
                "both snapshots" if target.get("missing") == base.get("missing") else f"the {side} snapshot"
            )
        name = module.partition(".")[0] + "." + missing
        if missing in ("version", "_version"):
            result.append(
                f"The package imports its version from {name}, which is missing from {scope}. "
                f"Check whether the project generates {missing}.py during setup."
            )
        else:
            result.append(
                f"An import refers to {name}, which is missing from {scope}. "
                f"Check whether it lives in a directory named {missing}, which the index skips."
            )
    if location := base.get("metadata") or target.get("metadata"):
        side = ""
        if project.target is not None and base.get("metadata") != target.get("metadata"):
            side = "On the base, " if base.get("metadata") else "On the target, "
        result.append(
            f"{side}{location} reads the installed distribution’s version. "
            "The default worker omits installed distribution metadata. " + _metadata_action(project, module)
        )
    limit = index.MAX_FILE_BYTES // 1024
    skipped = any(getattr(project, side).info()["skipped"].get("file_bytes") for side in failures)
    identical = len(failures) == 2 and project.base.files == project.target.files and not raw_tables
    if identical:
        reason = (
            f"The index skipped files larger than {limit} KiB."
            if skipped
            else f"The index excludes Python files larger than {limit} KiB."
        )
        result.append(
            "Both snapshots contain identical Python files for execution. "
            f"Check whether a changed or generated module is missing. {reason}"
        )
    if raw_tables:
        result.append(table_advice)
    elif skipped and mode != "rendered_tables":
        intro = "" if identical else f"The index skipped files larger than {limit} KiB. "
        result.append(
            intro + "Check whether the import needs an oversized Python dictionary. "
            "For a data-only dictionary module, choose local directories in Project setup "
            "and enter the file under Did the index skip a large dictionary?"
        )
    return result


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    raw = sys.stdin.buffer.read(_MAX_INPUT + 1)
    if len(raw) > _MAX_INPUT:
        raise SystemExit(1)
    mode, payload = json.loads(raw)
    if mode == "missing":
        choice = _missing(*payload)
        if choice is not None:
            sys.stdout.write(str(choice))
    elif {"nested": _nested, "metadata": _metadata}[mode](*payload):
        sys.stdout.write("yes")
