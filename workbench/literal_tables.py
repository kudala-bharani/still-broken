"""Freeze explicitly selected oversized dictionary modules outside the source index."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import hashlib
from itertools import islice
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
from types import MappingProxyType
import unicodedata

from . import index, isolate, probe_worker

MAX_TABLES = 3
MAX_TABLE_BYTES = 3 << 20
MAX_TOTAL_BYTES = 5 << 20
_MODE = "literal_tables"
_WORKER = Path(__file__).with_name("literal_table_worker.py").resolve()
_RESERVED = {name.casefold() for name in sys.stdlib_module_names} | {
    "workbench",
    "stillbroken",
    "probe_worker",
    "sitecustomize",
    "usercustomize",
}
_INVALID = "Choose one to three distinct oversized .py tables inside indexed Python packages."
_UNREADABLE = "Choose readable local table files without symbolic or hard links."
_SIZE = "Literal tables must fit the table, checkout and isolated worker limits."
_SYNTAX = "Each table must contain one UTF-8 literal dictionary and pass the bounded syntax check."
_UNPREPARED = "Reopen the checkout with the same explicit literal tables."


@contextmanager
def _directory(anchor, parts, parent=None):
    """Keep each lookup relative to a pinned directory without following links."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(anchor, flags, dir_fd=parent)
    try:
        for part in parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read(root, path, remaining):
    *folders, leaf = path.split("/")
    with _directory(".", folders, root) as parent:
        # Require the exact filename even on a case-insensitive filesystem.
        with os.scandir(parent) as entries:
            if not any(entry.name == leaf for entry in islice(entries, index.MAX_ENTRIES)):
                raise ValueError(_UNREADABLE)
        first = os.stat(leaf, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(first.st_mode) or first.st_nlink != 1:
            raise ValueError(_UNREADABLE)
        if not index.MAX_FILE_BYTES < first.st_size <= min(remaining, MAX_TABLE_BYTES):
            raise ValueError(_SIZE)
        handle = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(handle, "rb") as stream:
            if not os.path.samestat(first, os.fstat(handle)):
                raise ValueError(_UNREADABLE)
            raw = stream.read(first.st_size + 1)
            last = os.fstat(handle)
            if (
                first.st_size != len(raw)
                or len(raw) != last.st_size
                or last.st_nlink != 1
                or first.st_mtime_ns != last.st_mtime_ns
                or first.st_ctime_ns != last.st_ctime_ns
            ):
                raise ValueError(_UNREADABLE)
            return raw


def _eligible(raw):
    # Use the probe's memory limit and Darwin resident-memory monitor. Feed a
    # nonblocking pipe so the wall deadline also covers a stalled reader.
    try:
        monitor = isolate._mac_monitor() if sys.platform == "darwin" else None
        limits = (MAX_TABLE_BYTES, probe_worker.CPU_SECONDS, probe_worker.MEMORY_BYTES)
        deadline = time.monotonic() + 6
        with subprocess.Popen(
            [sys.executable, "-IBS", "-X", "utf8", str(_WORKER), *map(str, limits)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd="/",
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
        ) as child:
            try:
                fd = child.stdin.fileno()
                os.set_blocking(fd, False)
                pending = memoryview(raw)
                while time.monotonic() < deadline:
                    if child.poll() is not None:
                        return child.returncode == 0 and child.stdout.read(4) == b"yes"
                    if monitor:
                        within = monitor(child.pid)
                        if within is False:
                            return False
                        if within is None:
                            child.wait(timeout=0.03)
                            continue
                    if pending:
                        try:
                            pending = pending[os.write(fd, pending) :]
                            if not pending:
                                child.stdin.close()
                            continue
                        except BlockingIOError:
                            pass
                    time.sleep(0.005)
            finally:
                if child.poll() is None:
                    child.kill()
    except (AttributeError, OSError, subprocess.SubprocessError):
        pass
    return False


def _targets(snapshot, paths):
    if (
        type(paths) is not tuple
        or not 1 <= len(paths) <= MAX_TABLES
        or snapshot._stats["skipped"].get("file_bytes", 0) < len(paths)
    ):
        raise ValueError(_INVALID)
    targets = {}
    occupied = [unicodedata.normalize("NFKC", path).casefold() for path in snapshot.files]
    for path in paths:
        if type(path) is not str or len(path) > 512 or not path.endswith(".py"):
            raise ValueError(_INVALID)
        *dirs, leaf = path.split("/")
        if (
            len(dirs) > index.MAX_DEPTH
            or index._exclusion(leaf, top=not dirs)
            or index._TEST_FILE.fullmatch(leaf.lower())
            or any(index._exclusion(d, directory=True) or d.lower() in index._TEST_DIR for d in dirs)
            or not all(probe_worker._public(p, nested=True) for p in path[:-3].split("/"))
        ):
            raise ValueError(_INVALID)
        target = index._import_path(path, snapshot.name, snapshot._texts)
        parts = target.split("/")
        root = parts[0]
        if (
            len(parts) < 2
            or not probe_worker._public(root)
            or root.casefold() in _RESERVED
            or root.casefold().startswith("test_regression_")
            or any(
                key == target.casefold() or key.startswith(target[:-3].casefold() + "/") for key in occupied
            )
        ):
            raise ValueError(_INVALID)
        # Require the entire package chain in the same checkout source root.
        for level in range(1, len(parts)):
            original = "/".join([*path.split("/")[:-level], "__init__.py"])
            initializer = "/".join([*parts[:-level], "__init__.py"])
            if original not in snapshot._texts or initializer not in snapshot.files:
                raise ValueError(_INVALID)
        targets[target] = path
        occupied.append(target.casefold())
    return dict(sorted(targets.items()))


def _budgets(snapshot, tables):
    stats = snapshot._stats
    sources = snapshot.files
    count = len(sources) + len(tables)
    extra = sum(map(len, tables.values()))
    size = sum(map(len, sources.values())) + extra
    if (
        extra > MAX_TOTAL_BYTES
        or any(
            type(raw) is not bytes or not index.MAX_FILE_BYTES < len(raw) <= MAX_TABLE_BYTES
            for raw in tables.values()
        )
        or count + stats["test_files"] > index.MAX_FILES
        or size + stats["test_bytes"] > index.MAX_BYTES
        or count + 1 > isolate.MAX_FILES
        or size + (256 << 10) > isolate.MAX_BYTES
    ):
        raise ValueError(_SIZE)
    isolate._source_files(sources, next(iter(tables)).partition("/")[0])


def _identity(original, files, targets, tables):
    digest = hashlib.sha256(b"still-broken/literal-tables/v1\0")

    def add(*parts):
        for part in parts:
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)

    add(original.encode(), str(len(files)).encode())
    for path, raw in sorted(files.items()):
        add(path.encode(), raw)
    for target, path in targets.items():
        add(path.encode(), target.encode(), tables[target])
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class Support:
    snapshot: index.Snapshot
    tables: Mapping[str, bytes] = field(repr=False)

    def info(self) -> dict:
        return {
            "mode": _MODE,
            "original_digest": self.snapshot._stats["original_digest"],
            "digest": self.snapshot.digest,
            "caveated": True,
            "added": list(self.tables),
            "tables": [
                {"path": path, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                for path, data in zip(self.snapshot._stats[_MODE], self.tables.values(), strict=True)
            ],
            "diagnostics": [
                "Exploratory only. The isolated worker receives the selected literal tables unchanged. "
                "Their contents stay outside the source index."
            ],
        }


def prepare(snapshot: index.Snapshot, checkout_path: Path, paths: tuple[str, ...]) -> Support:
    """Freeze exact checkout bytes. Keep the ordinary source snapshot and retrieval data separate."""
    if "original_digest" in snapshot._stats or _MODE in snapshot._stats:
        raise ValueError("Start with an ordinary checkout before adding literal tables.")
    targets = _targets(snapshot, paths)
    tables = {}
    try:
        root = Path(checkout_path).expanduser().absolute()
        if sys.platform == "darwin" and root.parts[:2] in (("/", "var"), ("/", "tmp")):
            root = Path("/private", *root.parts[1:])
        if root.anchor != "/" or ".." in root.parts or root == root.parent or root == Path.home():
            raise ValueError(_UNREADABLE)
        with _directory(root.anchor, root.parts[1:]) as fd:
            remaining = MAX_TOTAL_BYTES
            for target, path in targets.items():
                raw = _read(fd, path, remaining)
                if b"\0" in raw or index._SECRET.search(raw):
                    raise ValueError(_INVALID)
                tables[target] = raw
                remaining -= len(raw)
    except (OSError, TypeError, RuntimeError, AttributeError):
        raise ValueError(_UNREADABLE) from None
    _budgets(snapshot, tables)
    if not all(map(_eligible, tables.values())):
        raise ValueError(_SYNTAX)
    stats = MappingProxyType(
        {
            **snapshot._stats,
            _MODE: tuple(targets.values()),
            "original_digest": snapshot.digest,
        }
    )
    digest = _identity(snapshot.digest, snapshot.files, targets, tables)
    return Support(replace(snapshot, digest=digest, _stats=stats), MappingProxyType(tables))


def verify(snapshot: index.Snapshot, tables: Mapping[str, bytes]) -> None:
    """Recheck a frozen measurement without reopening or parsing any checkout files."""
    try:
        targets = _targets(snapshot, snapshot._stats[_MODE])
        if not isinstance(tables, Mapping) or tables.keys() != targets.keys():
            raise ValueError
        _budgets(snapshot, tables)
        original = snapshot._stats["original_digest"]
        if snapshot.digest != _identity(original, snapshot.files, targets, tables):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        raise ValueError(_UNPREPARED) from None
