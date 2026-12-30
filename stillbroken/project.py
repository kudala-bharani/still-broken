"""Local test search. A checkout can be selected only by the person starting the CLI."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import warnings

from scripts.index_tests import definitions
from .retrieval import Index, _center, _describe

ROOT = Path(__file__).resolve().parents[1]
IGNORE = {"__pycache__", "node_modules", "site-packages", "build", "dist", "venv", "env", "vendor"}
COMPONENT = re.compile(r"[\w][\w .-]{0,127}")
FILENAME = re.compile(r"(?:test_[\w.-]+|[\w.-]+_test|tests?)\.py")
MAX_FILES = 2_000
MAX_FILE_BYTES = 512 * 1024
MAX_TOTAL = 12 * 1024 * 1024
MAX_DEFINITIONS = 8_000
MAX_NODES = 100_000


@dataclass(frozen=True)
class Project:
    index: Index
    skipped: int

    def info(self) -> dict:
        return {
            "tests": len(self.index.docs),
            "files": len(self.index.sizes),
            "skipped": self.skipped,
        }


def _sources(folder: Path):
    """Read only regular files, relative to open directories. No Git or repo configuration."""
    if not folder.is_dir() or not hasattr(os, "fwalk"):
        raise ValueError("Choose a Python project directory on macOS or Linux.")
    root = folder.resolve(strict=True)
    if root == root.parent or root == Path.home().resolve():
        raise ValueError("Select a project or test directory, not a system or home directory.")
    count = total = entries = 0

    def inaccessible(_error):
        raise ValueError("Could not read a project directory. Choose the test folder instead.")

    for base, dirs, files, fd in os.fwalk(root, onerror=inaccessible, follow_symlinks=False):
        current = Path(base).relative_to(root)
        entries += len(dirs) + len(files)
        if entries > MAX_NODES or len(current.parts) > 32:
            raise ValueError("Project tree too large. Choose a smaller test directory.")
        dirs[:] = sorted(d for d in dirs if d not in IGNORE and COMPONENT.fullmatch(d))
        for name in sorted(files):
            if not COMPONENT.fullmatch(name) or not FILENAME.fullmatch(name):
                continue
            meta = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISREG(meta.st_mode):
                continue
            count += 1
            if count > MAX_FILES:
                raise ValueError("Over 2,000 test files. Choose a smaller test directory.")
            if meta.st_size > MAX_FILE_BYTES:
                yield None
                continue
            f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(f, "rb") as stream:
                opened = os.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(opened, meta):
                    raise ValueError("A test file changed while indexing. Try again.")
                data = stream.read(MAX_FILE_BYTES + 1)
            total += len(data)
            if total > MAX_TOTAL:
                raise ValueError("Over 12 MiB of test source. Choose a smaller test directory.")
            if len(data) > MAX_FILE_BYTES:
                yield None
            else:
                yield (current / name).as_posix(), data


def extract(folder: Path) -> dict:
    """Static metadata only. Exclude ambiguous names and files we cannot read as syntax."""
    rows = []
    skipped = 0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        for item in _sources(folder):
            if item is None:
                skipped += 1
                continue
            path, data = item
            try:
                group = definitions(data, path, "")
            except (SyntaxError, UnicodeError, RecursionError, ValueError):
                skipped += 1
                continue
            if len({r["name"] for r in group}) < len(group) or any(
                len(r["name"]) > 300
                or len(r["terms"]) + len(r["calls"]) > 300
                or any(len(x) > 128 for x in r["terms"] + r["calls"])
                for r in group
            ):
                skipped += 1
                continue
            rows.extend(group)
            if len(rows) > MAX_DEFINITIONS:
                raise ValueError("Over 8,000 test definitions. Choose a smaller test directory.")
    if not rows:
        raise ValueError("No supported tests found. Choose a folder with UTF-8 test_*.py files.")
    return {"tests": sorted(rows, key=lambda r: (r["path"], r["line"])), "skipped": skipped}


def build(metadata: dict) -> Project:
    # Same document encoder, repository centering and ranking as the frozen
    # Click evaluation. The local data never enters the public index cache.
    rows = metadata["tests"]
    if not rows or len(rows) > MAX_DEFINITIONS:
        raise ValueError("Unexpected local index size.")
    label = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    docs = tuple(_describe(r) for r in rows)
    mean = tuple(sum(column) / len(docs) for column in zip(*(d.vector for d in docs), strict=True))
    docs = tuple(replace(d, vector=_center(d.vector, mean)) for d in docs)
    snapshot = Index(
        docs,
        "",
        label,
        "",
        Counter(k for d in docs for k in d.terms),
        sum(d.size for d in docs) / len(docs),
        Counter(r["path"] for r in rows),
        mean,
    )
    return Project(snapshot, metadata["skipped"])


def load_project(folder: Path) -> Project:
    """Parse at startup in a bounded helper. Do not retain source or a checkout path."""
    try:
        proc = subprocess.run(
            (sys.executable, "-EsBS", "-m", "stillbroken.project", str(folder.resolve(strict=True))),
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=35,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("Indexing timed out. Choose a smaller test directory.") from None
    if proc.returncode or not proc.stdout:
        raise ValueError("Unable to index these tests. Choose a smaller test directory.")
    data = json.loads(proc.stdout)
    if "error" in data:
        raise ValueError(data["error"])
    return build(data)


def _worker() -> None:
    import resource

    def limit(kind: int, value: int):
        current, hard = resource.getrlimit(kind)
        resource.setrlimit(kind, (value if current < 0 else min(current, value), hard))

    limit(resource.RLIMIT_CORE, 0)
    limit(resource.RLIMIT_CPU, 25)
    if sys.platform == "linux":
        limit(resource.RLIMIT_AS, 512 * 1024 * 1024)
    try:
        data = extract(Path(sys.argv[1]))
    except ValueError as exc:
        data = {"error": str(exc)}
    except (OSError, MemoryError):
        data = {"error": "Could not read the test directory. Check permissions and size."}
    print(json.dumps(data, separators=(",", ":")))


if __name__ == "__main__":
    _worker()
