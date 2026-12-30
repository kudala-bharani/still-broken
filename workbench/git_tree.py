"""Read an explicitly selected local Git commit as a bounded Python source snapshot.

Git runs inside a fresh bare metadata directory. Only its object store points to
the selected project. The actual index, working tree, config and hooks stay out.
"""

from __future__ import annotations

from collections import Counter
import hashlib
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import tempfile
import time

from . import index
from .index import Snapshot

_GIT = Path("/usr/bin/git")
_MAX_SECONDS = 25.0
_MAX_TREE_BYTES = 16 * 1024 * 1024
_MAX_REFS_BYTES = 8 * 1024 * 1024
_MAX_OBJECT_ENTRIES = 100_000
_OID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_LABEL = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}")
_REF_ERROR = "Choose an existing local branch, tag, commit SHA, HEAD or HEAD~N (up to 1,000)."
_ROOT_ERROR = "Choose the root of a standard local Git checkout with a real .git directory."
_MISSING = "This commit or its objects are unavailable locally. No remote was contacted."


def _remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise ValueError("Reading the local commit exceeded the time limit.")
    return seconds


def _validate(revision: str):
    if not isinstance(revision, str) or not 1 <= len(revision) <= 180:
        raise ValueError(_REF_ERROR)
    if re.fullmatch(r"HEAD~[0-9]{1,4}", revision) and int(revision[5:]) <= 1000:
        return
    if revision.startswith("refs/") and not revision.startswith(("refs/heads/", "refs/tags/")):
        raise ValueError(_REF_ERROR)
    if ".." in revision or any(
        not _LABEL.fullmatch(part) or part.endswith((".", ".lock")) for part in revision.split("/")
    ):
        raise ValueError(_REF_ERROR)


def _meta(directory: Path, rel: str, limit=512) -> bytes | None:
    """Open one known metadata file without following even an intermediate symlink."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        *prefix, name = rel.split("/")
        for part in prefix:
            child = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        handle = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
        with os.fdopen(handle, "rb") as stream:
            meta = os.fstat(handle)
            if not stat.S_ISREG(meta.st_mode) or meta.st_size > limit:
                raise ValueError("Unsupported or oversized Git metadata.")
            data = stream.read(limit + 1)
            if len(data) != meta.st_size:
                raise ValueError("Git metadata changed during the read.")
            return data
    except FileNotFoundError:
        return None
    finally:
        os.close(fd)


def _resolve(directory: Path, revision: str) -> tuple[str, int]:
    """Resolve loose and packed names locally before giving Git a hex ID and optional ancestry."""
    head = (_meta(directory, "HEAD") or b"").rstrip(b"\r\n")
    packed = _meta(directory, "packed-refs", _MAX_REFS_BYTES) or b""

    def lookup(name):
        raw = _meta(directory, name)
        if raw is None:
            suffix = b" " + name.encode()
            raw = next(
                (line.split(b" ", 1)[0] for line in packed.splitlines() if line.endswith(suffix)), None
            )
        if raw is None:
            return None
        sha = raw.rstrip(b"\r\n")
        if not _OID.fullmatch(sha):
            raise ValueError("Unsupported symbolic or invalid local Git ref.")
        return sha.decode()

    if _OID.fullmatch(head):
        current = head.decode()
    elif head.startswith(b"ref: refs/heads/"):
        branch = head[5:].decode("ascii")
        _validate(branch)
        current = lookup(branch)
    else:
        raise ValueError(_ROOT_ERROR)
    if revision == "HEAD" or revision.startswith("HEAD~"):
        if not current:
            raise ValueError(_MISSING)
        return current + revision[4:], len(current)
    if revision.startswith("refs/"):
        selected = lookup(revision)
    else:
        branch, tag = lookup("refs/heads/" + revision), lookup("refs/tags/" + revision)
        if branch and tag:
            raise ValueError("This name is both a branch and a tag. Use refs/heads/name or refs/tags/name.")
        selected = branch or tag
    if selected:
        return selected, len(selected)
    if re.fullmatch(r"[0-9a-fA-F]{7,64}", revision):
        length = len(current) if current else 64 if len(revision) == 64 else 40
        if len(revision) <= length:
            return revision.lower(), length
    raise ValueError(_REF_ERROR)


def _check_objects(objects: Path, deadline: float):
    """Reject indirection and special filesystem entries in the external object store."""
    remaining = _MAX_OBJECT_ENTRIES
    pending = [(objects, 0)]
    while pending:
        _remaining(deadline)
        path, depth = pending.pop()
        if depth > 4 or not stat.S_ISDIR(path.lstat().st_mode):
            raise ValueError("Unsupported Git object directory.")
        with os.scandir(path) as entries:
            for entry in entries:
                remaining -= 1
                if remaining < 0:
                    raise ValueError("Too many loose Git object entries to inspect safely.")
                if entry.name.casefold() in ("alternates", "http-alternates"):
                    raise ValueError("Shared or alternate Git object databases are unsupported.")
                if entry.is_dir(follow_symlinks=False):
                    pending.append((path / entry.name, depth + 1))
                elif not entry.is_file(follow_symlinks=False):
                    raise ValueError(
                        "Git object storage must contain only local directories and regular files."
                    )


def _environment(scratch: Path, objects: Path, oid_length: int) -> dict[str, str]:
    # Only temporary, locally generated metadata is written. No project config
    # parsing, includes, hook discovery, ref rewriting, replace refs or remotes.
    (scratch / "refs").mkdir()
    (scratch / "objects").mkdir()
    (scratch / "HEAD").write_bytes(b"ref: refs/heads/unused\n")
    config = (
        "[core]\n\tbare = true\n\thooksPath = /dev/null\n\tcommitGraph = false\n"
        "\tmultiPackIndex = false\n\tpackedGitWindowSize = 1m\n\tpackedGitLimit = 16m\n"
        "\tdeltaBaseCacheLimit = 8m\n[protocol]\n\tallow = never\n[gc]\n\tauto = 0\n"
    )
    if oid_length == 64:
        config += "[core]\n\trepositoryFormatVersion = 1\n[extensions]\n\tobjectFormat = sha256\n"
    (scratch / "config").write_text(config, encoding="ascii")
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": str(scratch),
        "XDG_CONFIG_HOME": str(scratch),
        "LC_ALL": "C",
        "GIT_DIR": str(scratch),
        "GIT_OBJECT_DIRECTORY": str(objects),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_PROTOCOL_FROM_USER": "0",
        "GIT_ALLOC_LIMIT": str(64 * 1024 * 1024),
    }


def _git(env: dict, args: list[str], limit: int, deadline: float, payload: bytes = b"") -> bytes:
    """Bound stdout as it arrives. A regular input file avoids batch pipe deadlocks."""
    _remaining(deadline)
    cwd = env["GIT_DIR"]
    with tempfile.TemporaryFile(dir=cwd) as input_file:
        input_file.write(payload)
        input_file.seek(0)
        with subprocess.Popen(
            [str(_GIT), "--no-pager", "--no-replace-objects", *args],
            cwd=cwd,
            env=env,
            stdin=input_file,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process:
            output = bytearray()
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while selector.select(timeout=_remaining(deadline)):
                        chunk = os.read(process.stdout.fileno(), min(65536, limit + 1 - len(output)))
                        if not chunk:
                            break
                        output.extend(chunk)
                        if len(output) > limit:
                            raise ValueError("This Git tree exceeds the local read budget.")
                    else:
                        raise ValueError("Reading the local commit exceeded the time limit.")
                if process.wait(timeout=_remaining(deadline)) != 0:
                    raise ValueError(_MISSING)
            finally:
                if process.poll() is None:
                    process.kill()
            return bytes(output)


def _tree(data: bytes, skipped: Counter) -> dict[str, tuple[bytes, int]]:
    if not data:
        return {}
    if not data.endswith(b"\0") or data.count(b"\0") > index.MAX_ENTRIES:
        raise ValueError("Git tree is incomplete or exceeds the entry limit.")
    candidates = {}
    for record in data[:-1].split(b"\0"):
        meta, _, raw_path = record.partition(b"\t")
        parts = meta.split()
        if len(parts) != 4 or not _OID.fullmatch(parts[2]):
            raise ValueError("Unexpected tree metadata in the selected commit.")
        mode, kind, oid, size = parts
        if mode == b"120000":
            skipped["symlink"] += 1
            continue
        if mode == b"160000" or kind == b"commit":
            skipped["submodule"] += 1
            continue
        if mode not in (b"100644", b"100755") or kind != b"blob" or not raw_path.endswith(b".py"):
            continue
        try:
            path = raw_path.decode("utf-8")
        except UnicodeError:
            skipped["unsafe_name"] += 1
            continue
        *prefix, name = path.split("/")
        if len(prefix) > index.MAX_DEPTH:
            skipped["depth"] += 1
            continue
        reason = index._exclusion(name, top=not prefix)
        for part in prefix:
            reason = reason or index._exclusion(part, directory=True)
        if reason:
            skipped[reason] += 1
            continue
        if not size.isdigit() or len(size) > 20:
            raise ValueError(_MISSING)
        if path in candidates:
            raise ValueError("The selected commit contains duplicate paths.")
        candidates[path] = (oid, int(size))
    return candidates


def _blobs(env, candidates, plan, deadline):
    if not plan:
        return {}
    request = b"".join(candidates[path][0] + b"\n" for path in plan)
    limit = sum(candidates[p][1] + 96 for p in plan)
    response = _git(env, ["cat-file", "--batch"], limit, deadline, request)
    raw = {}
    position = 0
    for path in plan:
        oid, size = candidates[path]
        header = oid + b" blob " + str(size).encode() + b"\n"
        start = position + len(header)
        end = start + size
        if response[position:start] != header or response[end : end + 1] != b"\n":
            raise ValueError(_MISSING)
        data = response[start:end]
        algorithm = "sha1" if len(oid) == 40 else "sha256"
        actual = hashlib.new(algorithm, b"blob " + str(size).encode() + b"\0" + data).hexdigest()
        if actual.encode() != oid:
            raise ValueError("The Git object store failed a blob integrity check.")
        raw[path] = data
        position = end + 1
    if position != len(response):
        raise ValueError("Unexpected data after Git blob contents.")
    return raw


def scan_ref(project: Path, revision: str) -> tuple[Snapshot, str]:
    """Read a local revision from a normal checkout. Never follows a .git pointer file."""
    _validate(revision)
    deadline = time.monotonic() + _MAX_SECONDS
    skipped = Counter()
    try:
        executable = _GIT.lstat()
        if not stat.S_ISREG(executable.st_mode) or executable.st_uid != 0 or executable.st_mode & 0o022:
            raise ValueError("A trusted system Git executable is required.")
        selected = Path(project).expanduser()
        root = selected.resolve(strict=True)
        directory = root / ".git"
        objects = directory / "objects"
        if (
            selected.is_symlink()
            or root == root.parent
            or root == Path.home().resolve()
            or not stat.S_ISDIR(directory.lstat().st_mode)
            or not stat.S_ISDIR((directory / "refs").lstat().st_mode)
            or os.path.lexists(directory / "commondir")
        ):
            raise ValueError(_ROOT_ERROR)
        target, length = _resolve(directory, revision)
        _check_objects(objects, deadline)
        with tempfile.TemporaryDirectory(prefix="stillbroken-git-") as folder:
            env = _environment(Path(folder), objects, length)
            result = _git(
                env, ["rev-parse", "--verify", "--end-of-options", target + "^{commit}"], 66, deadline
            )
            oid = result.rstrip(b"\n")
            if not _OID.fullmatch(oid) or len(oid) != length:
                raise ValueError(_MISSING)
            commit = oid.decode()
            tree = _git(
                env, ["ls-tree", "-r", "-l", "-z", "--full-tree", commit], _MAX_TREE_BYTES, deadline
            )
            candidates = _tree(tree, skipped)
            plan = index._plan(root.name, {p: item[1] for p, item in candidates.items()}, skipped)
            raw = _blobs(env, candidates, plan, deadline)
        snapshot = index._snapshot(root.name, plan, raw, skipped, timeout=min(18, _remaining(deadline)))
        _remaining(deadline)
        return snapshot, commit
    except (OSError, UnicodeError, RuntimeError, subprocess.SubprocessError):
        raise ValueError(_ROOT_ERROR) from None
