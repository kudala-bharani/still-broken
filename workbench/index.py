"""Bounded, read-only Python checkout indexing. Never imports the selected project."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
import hashlib
from itertools import islice
import json
import keyword
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from types import MappingProxyType

from .rank import Ranking

MAX_FILES = 1_500
MAX_FILE_BYTES = 512 * 1024
MAX_BYTES = 12 * 1024 * 1024
MAX_ENTRIES = 100_000
MAX_DEPTH = 24
MAX_LINES = 80
MAX_SNIPPET_BYTES = 12 * 1024

# Compare whole path components. In particular, fixtures may themselves contain
# nested repositories with importable modules and identical package names.
_IGNORED = frozenset(
    """
    __pycache__ __pypackages__ venv env virtualenv node_modules bower_components site-packages
    dist-packages vendor vendors vendored _vendor _vendors _vendored third_party third-party thirdparty
    3rdparty external extern deps dependencies build dist out target wheel wheels htmlcov coverage
    fixtures fixture _fixtures testdata test_data snapshots __snapshots__ golden samples sample
    examples example demo demos docs doc documentation benchmark benchmarks scripts tools
    migrations
""".split()
)
_SENSITIVE = frozenset(
    """
    secret secrets _secrets credentials _credentials credential passwords password private_key private_keys
    api_keys apikeys api_key access_token access_tokens auth_token auth_tokens local_settings settings_local
    credentials_local secrets_local aws_credentials service_account
""".split()
)
_SECRET_NAME = re.compile(r"(?:^|_)(?:secrets?|credentials?|passwords?|private_keys?|api_keys?)(?:_|$)")
_EXCLUDED_FILES = {"conftest.py", "sitecustomize.py", "usercustomize.py", "__main__.py"}
_ROOT_SCRIPTS = {"setup.py", "noxfile.py", "manage.py", "fabfile.py"}
_TEST_DIR = {"test", "tests", "testing", "unittests", "integration_tests"}
_TEST_FILE = re.compile(r"(?:test_.+|.+_test|tests?)\.py$")
_SAFE_NAME = re.compile(r"[\w][\w .-]{0,127}")
_ENCODING = re.compile(rb"^[ \t\f]*\#.*?coding[:=][ \t]*([-\w.]+)")
_SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
    rb"|\b(?:AKIA[A-Z0-9]{16}|gh[pousr]_\w{30,}|github_pat_\w{35,}|sk-[\w-]{27,})\b"
    rb"""|(?i:\b(?:password|api_key|secret_key|access_token|private_key|client_secret)["']?\s*[:=]\s*["'][^'"\r\n]{8,}["'])"""
)
_LIMITS = {"file_bytes", "total_bytes", "files", "entries", "depth", "metadata", "complexity"}


def _module(path: str) -> str:
    return path[:-3].removesuffix("/__init__").replace("/", ".")


def _import_path(path, package, candidates):
    if "__init__.py" in candidates and package.isidentifier() and not keyword.iskeyword(package):
        return f"{package}/{path}"
    # Source roots can also live inside a monorepo, e.g. packages/foo/src/foo.
    # Never strip an actual package or the directories nested inside it.
    parts = path.split("/")
    start = 0
    for n, part in enumerate(parts[:-1]):
        if "/".join([*parts[: n + 1], "__init__.py"]) in candidates:
            break
        if (n == 0 and part in {"src", "lib", "python"}) or part == "src":
            start = n + 1
        elif parts[: n + 1] in (["src", "python"], ["src", "main", "python"]):
            start = n + 1
    return "/".join(parts[start:])


def _read(fd: int, path: str, previous: os.stat_result) -> bytes:
    """Reopen each component under the pinned checkout directory without following links."""
    current = os.dup(fd)
    try:
        *parts, name = path.split("/")
        for part in parts:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = child
        handle = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=current)
        with os.fdopen(handle, "rb") as stream:
            opened = os.fstat(handle)
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(previous, opened):
                raise ValueError
            data = stream.read(MAX_FILE_BYTES + 1)
            after = os.fstat(handle)
            if (
                previous.st_size != len(data)
                or previous.st_mtime_ns != after.st_mtime_ns
                or after.st_nlink > 1
            ):
                raise ValueError
            return data
    finally:
        os.close(current)


def _exclusion(name: str, *, directory=False, top=False) -> str:
    key = name.lower()
    if key.startswith("."):
        return "hidden"
    stem = key.removesuffix(".py").replace("-", "_").replace(".", "_")
    if stem in _SENSITIVE or _SECRET_NAME.search(stem):
        return "sensitive_path"
    if not _SAFE_NAME.fullmatch(name):
        return "unsafe_name"
    if directory and (key in _IGNORED or key.endswith((".egg-info", ".dist-info"))):
        return "excluded_directory"
    if not directory and (key in _EXCLUDED_FILES or (top and key in _ROOT_SCRIPTS)):
        return "excluded_script"
    return ""


def _candidates(fd: int, skipped: Counter) -> dict[str, os.stat_result]:
    found = {}
    remaining = MAX_ENTRIES

    def visit(current, prefix):
        nonlocal remaining
        with os.scandir(current) as entries:
            names = sorted(entry.name for entry in islice(entries, remaining + 1))
        if len(names) > remaining:
            skipped["entries"] += 1
            remaining = 0
            return
        remaining -= len(names)
        for name in names:
            try:
                meta = os.stat(name, dir_fd=current, follow_symlinks=False)
                reason = _exclusion(name, directory=stat.S_ISDIR(meta.st_mode), top=not prefix)
                if reason:
                    skipped[reason] += 1
                elif stat.S_ISLNK(meta.st_mode):
                    skipped["symlink"] += 1
                elif stat.S_ISDIR(meta.st_mode):
                    if len(prefix) >= MAX_DEPTH:
                        skipped["depth"] += 1
                    elif remaining:
                        child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=current)
                        try:
                            if os.path.samestat(meta, os.fstat(child)):
                                visit(child, (*prefix, name))
                            else:
                                skipped["changed"] += 1
                        finally:
                            os.close(child)
                    else:
                        skipped["entries"] += 1
                elif name.endswith(".py"):
                    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink > 1:
                        skipped["non_regular"] += 1
                    else:
                        found["/".join((*prefix, name))] = meta
            except OSError:
                skipped["io"] += 1

    visit(fd, ())
    return found


def _decode(data: bytes) -> str:
    # Respect a UTF-8 BOM while leaving the executable bytes exactly as read.
    text = data.decode("utf-8-sig")
    for line in data.split(b"\n", 2)[:2]:
        cookie = _ENCODING.match(line.removeprefix(b"\xef\xbb\xbf"))
        if cookie:
            encoding = cookie[1].lower().replace(b"_", b"-")
            if encoding not in (b"utf-8", b"utf8", b"utf-8-sig", b"ascii", b"us-ascii"):
                raise UnicodeError
            if b"ascii" in encoding and not data.isascii():
                raise UnicodeError
            break
        if line.strip() and not line.lstrip().startswith(b"#"):
            break
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _plan(name: str, candidates: Mapping[str, int], skipped: Counter) -> dict[str, dict]:
    """Select the same import-root files and enforce byte budgets before either reader opens blobs."""
    records, seen = {}, set()
    total = 0

    def priority(path):
        *prefix, filename = path.lower().split("/")
        test = bool(_TEST_FILE.fullmatch(filename)) or any(p in _TEST_DIR for p in prefix)
        return test, not path.startswith(("src/", "lib/")), not path.endswith("/__init__.py"), path

    for path in sorted(candidates, key=priority):
        size = candidates[path]
        if size > MAX_FILE_BYTES:
            skipped["file_bytes"] += 1
            continue
        test = priority(path)[0]
        normalized = _import_path(path, name, candidates)
        module = _module(normalized)
        if not test:
            parts = normalized[:-3].split("/")
            if (
                normalized == "__init__.py"
                or len(module) > 512
                or any(
                    not p.isidentifier() or keyword.iskeyword(p) or len(p) > 128 or len(p.encode()) > 252
                    for p in parts
                )
            ):
                skipped["invalid_module"] += 1
                continue
            if module.casefold() in seen:
                skipped["duplicate_module"] += 1
                continue
        if len(records) >= MAX_FILES:
            skipped["files"] += 1
            continue
        if total + size > MAX_BYTES:
            skipped["total_bytes"] += 1
            continue
        total += size
        if not test:
            seen.add(module.casefold())
        records[path] = {
            "path": path,
            "import_path": normalized,
            "module": module,
            "test": test,
            "package": path.split("/")[-1] == "__init__.py",
        }
    return records


def _collect(fd: int, name: str, skipped: Counter):
    candidates = _candidates(fd, skipped)
    records = _plan(name, {path: meta.st_size for path, meta in candidates.items()}, skipped)
    raw = {}
    for path in records:
        try:
            raw[path] = _read(fd, path, candidates[path])
        except ValueError:
            skipped["changed"] += 1
        except OSError:
            skipped["io"] += 1
    return records, raw


def _extract(records, timeout):
    # Keep the parser's stack, heap, interpreter path and warnings out of the UI.
    if not records:
        return {"accepted": [], "symbols": [], "tests": [], "skipped": {}}
    worker = Path(__file__).with_name("rank_ast.py").resolve()
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(worker)],
            input=json.dumps(records, ensure_ascii=False).encode(),
            timeout=timeout,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise ValueError(
            "Source parsing failed or exceeded its limits. Select a smaller Python folder."
        ) from error


@dataclass(frozen=True, slots=True)
class Snapshot:
    """All content and retrieval results come from one offline snapshot."""

    name: str
    digest: str
    files: Mapping[str, bytes] = field(repr=False)
    _texts: Mapping[str, str] = field(repr=False)
    _stats: Mapping = field(repr=False)
    _ranking: Ranking = field(repr=False)

    @property
    def symbols(self) -> tuple[dict, ...]:
        return self._ranking.symbols()

    def info(self) -> dict:
        return {
            "name": self.name,
            "digest": self.digest,
            **self._stats,
            "skipped": dict(self._stats["skipped"]),
        }

    def source(self, path: str, start: int, end: int) -> str:
        """Read 1-based inclusive lines by an exact display path. Never reopen the checkout."""
        if not isinstance(path, str) or type(start) is not int or type(end) is not int:
            return ""
        start = max(start, 1)
        if end < start:
            return ""
        lines = self._texts.get(path, "").split("\n")
        text = "\n".join(lines[start - 1 : min(end, start + MAX_LINES - 1)])
        return text.encode()[:MAX_SNIPPET_BYTES].decode("utf-8", errors="ignore")

    def search(self, text: str, limit=8) -> dict:
        return self._ranking.search(text, limit)


def scan(root: Path) -> Snapshot:
    """Freeze source modules and tests from one user-selected local package or project."""
    root = Path(root).expanduser()
    skipped = Counter()
    if not hasattr(os, "O_NOFOLLOW") or os.scandir not in os.supports_fd:
        raise ValueError("Local source indexing requires macOS or Linux.")
    try:
        resolved = root.resolve(strict=True)
        if resolved == resolved.parent or resolved == Path.home().resolve() or root.is_symlink():
            raise ValueError("Choose a project directory or package directly.")
        if any(0xD800 <= ord(c) <= 0xDFFF for c in resolved.name):
            raise ValueError("Select a project with a UTF-8 directory name.")
        fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            if not os.path.samestat(os.fstat(fd), resolved.stat()):
                raise ValueError("The selected directory changed while indexing.")
            records, raw = _collect(fd, resolved.name, skipped)
        finally:
            os.close(fd)
    except (RuntimeError, OSError) as error:
        raise ValueError("Choose a readable local Python project directory.") from error

    return _snapshot(resolved.name, records, raw, skipped)


def _snapshot(name, plan, raw, skipped, timeout=18) -> Snapshot:
    records = []
    for path, data in raw.items():
        if _SECRET.search(data):
            skipped["sensitive_content"] += 1
            continue
        try:
            records.append({**plan[path], "text": _decode(data)})
        except UnicodeError:
            skipped["encoding"] += 1
    result = _extract(records, timeout)
    accepted = set(result["accepted"])
    skipped.update(result["skipped"])
    files, texts = {}, {}
    digest = hashlib.sha256(b"still-broken/python-index/v1\0")
    test_bytes = 0
    for record in records:
        path = record["path"]
        if path not in accepted:
            continue
        data = raw[path]
        texts[path] = record["text"]
        target = "" if record["test"] else record["import_path"]
        if target:
            files[target] = data
        else:
            test_bytes += len(data)
        for part in (path.encode(), target.encode(), data):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)

    stats = MappingProxyType(
        {
            "files": len(files),
            "bytes": sum(map(len, files.values())),
            "test_files": len(texts) - len(files),
            "test_bytes": test_bytes,
            "symbols": len(result["symbols"]),
            "tests": len(result["tests"]),
            "skipped": MappingProxyType(dict(sorted(skipped.items()))),
            "truncated": bool(_LIMITS.intersection(skipped)),
        }
    )
    name = name if _SAFE_NAME.fullmatch(name) else "Local project"
    ranking = Ranking(result["symbols"], result["tests"], texts)
    return Snapshot(
        name, digest.hexdigest(), MappingProxyType(files), MappingProxyType(texts), stats, ranking
    )
