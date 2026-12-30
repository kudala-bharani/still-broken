"""Explicitly render oversized tables as small Python modules for ordinary isolated checks."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time
from types import MappingProxyType
import unicodedata

from . import index, isolate, literal_tables, probe_worker

MAX_MODULE_BYTES = 192 << 10
_MAX_PARTS = 64
_WORKER = Path(__file__).with_name("table_render_worker.py").resolve()
_INVALID = "Could not render this literal dictionary within the isolated reader limits."
_SIZE = "Rendered tables must fit the ordinary checkout and worker limits."
_COLLISION = "A generated table module conflicts with another checkout module."


def _exchange(child, raw, ceiling, monitor):
    """Bound both sides of the pipe, including a stalled reader or an oversized reply."""
    deadline = time.monotonic() + 6
    pending = memoryview(raw)
    output = bytearray()
    try:
        writer, reader = child.stdin.fileno(), child.stdout.fileno()
        os.set_blocking(writer, False)
        os.set_blocking(reader, False)
        while time.monotonic() < deadline and len(output) <= ceiling:
            if monitor and child.poll() is None:
                within = monitor(child.pid)
                if within is False:
                    break
                if within is None:
                    child.wait(timeout=0.03)
                    continue
            try:
                if pending:
                    pending = pending[os.write(writer, pending) :]
                    if not pending:
                        child.stdin.close()
                    continue
                block = os.read(reader, min(65536, ceiling + 1 - len(output)))
                if not block:
                    if child.wait(timeout=0.1) == 0:
                        return bytes(output)
                    break
                output.extend(block)
            except BlockingIOError:
                time.sleep(0.003)
    finally:
        if child.poll() is None:
            child.kill()
    raise ValueError(_INVALID)


def _render(target, raw, maximum):
    prefix = "_sb_table_" + hashlib.sha256(target.encode()).hexdigest()[:16] + "_"
    cap = min(MAX_MODULE_BYTES, index.MAX_FILE_BYTES, isolate.MAX_FILE_BYTES)
    limits = (
        literal_tables.MAX_TABLE_BYTES,
        cap,
        maximum,
        probe_worker.CPU_SECONDS,
        probe_worker.MEMORY_BYTES,
    )
    try:
        monitor = isolate._mac_monitor() if sys.platform == "darwin" else None
        with subprocess.Popen(
            [sys.executable, "-IBS", "-X", "utf8", str(_WORKER), prefix, *map(str, limits)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd="/",
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
        ) as child:
            data = _exchange(child, raw, maximum + _MAX_PARTS + 1, monitor)
    except (AttributeError, OSError, subprocess.SubprocessError):
        raise ValueError(_INVALID) from None
    if not data.endswith(b"\0"):
        raise ValueError(_INVALID)
    parts = data[:-1].split(b"\0", _MAX_PARTS + 1)
    if (
        not 2 <= len(parts) <= _MAX_PARTS + 1
        or any(not 0 < len(part) <= cap for part in parts)
        or sum(map(len, parts)) > maximum
    ):
        raise ValueError(_INVALID)
    folder = target.rpartition("/")[0]
    result = {target: parts[0]}
    for i, part in enumerate(parts[1:]):
        result[f"{folder}/{prefix}{i}.py"] = part
    return result


def _identity(literal_digest, files):
    digest = hashlib.sha256(b"still-broken/rendered-tables/v1\0")
    digest.update(bytes.fromhex(literal_digest))
    for path, data in sorted(files.items()):
        for part in (path.encode(), data):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest()


def _record(path, raw):
    return {"path": path, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


@dataclass(frozen=True, slots=True)
class Support:
    snapshot: index.Snapshot
    _originals: tuple[tuple[str, int, str], ...]
    _added: tuple[str, ...]

    def info(self) -> dict:
        return {
            "mode": "rendered_tables",
            "original_digest": self.snapshot._stats["original_digest"],
            "literal_digest": self.snapshot._stats["literal_digest"],
            "digest": self.snapshot.digest,
            "caveated": True,
            "tables": [{"path": path, "bytes": size, "sha256": sha} for path, size, sha in self._originals],
            "added": list(self._added),
            "derived": [_record(path, self.snapshot.files[path]) for path in self._added],
            "diagnostics": [
                "Exploratory only. The worker builds each dictionary from generated private modules. "
                "Source text, module inspection, memory use and import behavior may differ from the checkout."
            ],
        }


def prepare(layer: literal_tables.Support) -> Support:
    """Derive one immutable worker snapshot without reopening the checkout or extending retrieval."""
    if not isinstance(layer, literal_tables.Support):
        raise ValueError("Choose explicit literal tables before rendering them.")
    source = layer.snapshot
    literal_tables.verify(source, layer.tables)
    stats = source._stats
    files = dict(source.files)
    occupied = {unicodedata.normalize("NFKC", path).casefold() for path in files}
    size = sum(map(len, files.values()))
    remaining = min(
        literal_tables.MAX_TOTAL_BYTES,
        index.MAX_BYTES - size - stats["test_bytes"],
        isolate.MAX_BYTES - size - (256 << 10),
    )
    added = []
    originals = []
    for target, path in literal_tables._targets(source, stats["literal_tables"]).items():
        raw = layer.tables[target]
        originals.append((path, len(raw), hashlib.sha256(raw).hexdigest()))
        modules = _render(target, raw, min(remaining, literal_tables.MAX_TABLE_BYTES))
        for key, data in modules.items():
            folded = key.casefold()
            if folded in occupied or any(other.startswith(folded[:-3] + "/") for other in occupied):
                raise ValueError(_COLLISION)
            occupied.add(folded)
            files[key] = data
            added.append(key)
            remaining -= len(data)
            if (
                remaining < 0
                or len(files) + stats["test_files"] > index.MAX_FILES
                or len(files) + 1 > isolate.MAX_FILES
            ):
                raise ValueError(_SIZE)
    isolate._source_files(files, index._module(added[0]))
    updated = MappingProxyType(
        {
            **stats,
            "files": len(files),
            "bytes": sum(map(len, files.values())),
            "rendered_tables": len(originals),
            "literal_digest": source.digest,
        }
    )
    snapshot = replace(
        source,
        digest=_identity(source.digest, files),
        files=MappingProxyType(files),
        _stats=updated,
    )
    return Support(snapshot, tuple(originals), tuple(added))
