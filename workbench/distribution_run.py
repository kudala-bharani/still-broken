"""Run approved observations with an explicitly reviewed setup.

The regular runner, generated programs, source-file validation, worker command,
OS boundaries and observations remain unchanged. Only this opt-in adapter
adds either METADATA or exact validated dictionary bytes to the private payload.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import time

from . import (
    checks,
    compose,
    contract,
    distribution as metadata,
    experiment,
    isolate,
    observations,
    predicates,
    probe_worker,
    projections,
    regression,
)
from .model import Cancelled


def _write_metadata(root, name, container):
    # Private payload, before any project import. Its .py files cannot supply
    # the metadata directory or any link. Neither creation may replace a file.
    path, data = metadata._material(name)
    directory, leaf = path.split("/")
    folder = root / directory
    folder.mkdir(mode=0o700)
    file = folder / leaf
    with file.open("xb") as stream:
        stream.write(data)
    file.chmod(0o444)
    if container:
        folder.chmod(0o755)


def _table_payload(tables, sources):
    """Check the final runtime paths and totals, including a generated test file."""
    if not 1 <= len(tables) <= 3 or len(sources) + len(tables) > isolate.MAX_FILES:
        raise ValueError
    total = 0
    occupied = {name[:-3].removesuffix("/__init__").casefold() for name in sources}
    for path, data in tables.items():
        if type(path) is not str or not path.endswith(".py") or len(path) > 768:
            raise ValueError
        parts = path[:-3].split("/")
        if not 2 <= len(parts) <= 28 or any(
            not part.isascii() or not part.isidentifier() or part.startswith("__") or len(part) > 128
            for part in parts
        ):
            raise ValueError
        module = path[:-3].casefold()
        if module in occupied or path.rpartition("/")[0] + "/__init__.py" not in sources:
            raise ValueError
        occupied.add(module)
        if type(data) is not bytes or b"\x00" in data or not 512 * 1024 < len(data) <= 3 * 1024 * 1024:
            raise ValueError
        total += len(data)
    if total > 5 * 1024 * 1024 or sum(map(len, sources.values())) + total > isolate.MAX_BYTES:
        raise ValueError


def _probe(files, spec, *, distribution, backend, cancel, timeout, tables=None):
    """One fresh worker with the ordinary deadlines, resource caps and reply validation."""
    start = time.monotonic()
    chosen = "none"

    def finish(row):
        return dict(row, backend=chosen, duration_ms=round((time.monotonic() - start) * 1000))

    def stop():
        if cancel is not None:
            try:
                if cancel():
                    return isolate._CANCELLED
            except Exception:
                return isolate._CANCELLED
        if time.monotonic() >= deadline:
            return isolate._TIMEOUT
        return None

    try:
        if type(backend) is not str or backend not in isolate._BACKENDS:
            raise ValueError
        if type(timeout) not in (int, float) or not 0 < timeout <= 60:
            raise ValueError
        deadline = start + timeout
        if reason := stop():
            return finish(reason)
        isolate.validate_spec(spec)
        request = probe_worker.encode(spec)
    except (ValueError, TypeError, RecursionError):
        return finish({"status": "error", "detail": "Invalid request."})
    try:
        sources = isolate._source_files(files, spec["module"])
        if tables is not None:
            if distribution is not None:
                raise ValueError
            _table_payload(tables, sources)
        else:
            _, data = metadata._material(distribution)
            if (
                distribution + "/__init__.py" not in sources
                or len(sources) + 1 > isolate.MAX_FILES
                or sum(map(len, sources.values())) + len(data) > isolate.MAX_BYTES
                or len(data) > isolate.MAX_FILE_BYTES
            ):
                raise ValueError
    except (ValueError, TypeError, RuntimeError):
        return finish({"status": "error", "detail": "Invalid snapshot."})
    try:
        chosen = isolate._backend(backend)
        with tempfile.TemporaryDirectory(prefix="stillbroken-box-") as temporary:
            payload = Path(temporary).resolve() / "payload"
            command = isolate._command(chosen, payload)
            if command is None:
                return finish(isolate._UNAVAILABLE)
            container = chosen != "macos"
            if not isolate._stage(payload, sources, request, container, stop):
                return finish(stop() or isolate._CANCELLED)
            if reason := stop():
                return finish(reason)
            root = payload / "source"
            if tables is not None:
                # Before the worker starts, no project has had access to this fresh tree.
                for name, data in tables.items():
                    path = root / name
                    with path.open("xb") as stream:
                        stream.write(data)
                    path.chmod(0o444)
            else:
                _write_metadata(root, distribution, container)
            result = stop() or isolate._execute(command, root, stop)
        return finish(result)
    except (AttributeError, OSError, RuntimeError, subprocess.SubprocessError, ValueError):
        return finish(isolate._UNAVAILABLE)


def _program(spec, snapshot, expected=None):
    """Dispatch to the same compiler for the exact saved grammar."""
    catalog = contract.Catalog(snapshot)
    if observations._ours(spec):
        return observations._program(spec, catalog, expected)
    if projections._ours(spec):
        return projections._program(spec, catalog)
    if "grammar" in spec:
        return predicates._program(spec, catalog)
    if "expression" in spec:
        return compose.validate(spec, catalog)
    catalog.validate(spec)
    return None


def _stage(program, spec, snapshot):
    return program.stage(snapshot.files) if program else (snapshot.files, spec)


def _comparison(program, spec, after):
    if observations._ours(spec):
        return observations._target(program, spec, after)
    try:
        other = _program(spec, after)
        if program is None or (program.imports, program.steps, program.result) == (
            other.imports,
            other.steps,
            other.result,
        ):
            return _stage(program, spec, after)
    except ValueError:
        pass
    return None


def _artifact(program, spec, expected):
    if program is None:
        return regression.artifact(spec, expected)
    if observations._ours(spec) or projections._ours(spec):
        return projections._artifact(program, expected)
    return program.artifact(expected)


def run(
    before,
    after,
    spec,
    expected=None,
    *,
    distribution=None,
    table_data=None,
    backend="auto",
    cancel=None,
    progress=None,
    timeout=6.0,
):
    """Interleave both prepared snapshots, then replay the unchanged unittest."""
    started = time.monotonic()
    if cancel and cancel():
        raise Cancelled
    if table_data is None:
        metadata.verify(before, distribution)
        if after:
            metadata.verify(after, distribution)
    else:
        from . import literal_tables

        if distribution is not None or set(table_data) != ({"base", "target"} if after else {"base"}):
            raise ValueError("Use the same reviewed dictionary paths on both sides.")
        table_data = {k: dict(v) for k, v in table_data.items()}
        literal_tables.verify(before, table_data["base"])
        if after:
            if table_data["base"].keys() != table_data["target"].keys():
                raise ValueError("Dictionary paths differ between revisions.")
            literal_tables.verify(after, table_data["target"])
    contract.validate_expected(expected)
    if type(spec) is not dict:
        raise ValueError("Choose a validated operation.")
    program = _program(spec, before, expected)
    entries = [("base", before, _stage(program, spec, before))]
    if after:
        entries.append(("target", after, _comparison(program, spec, after)))
    total = len(entries) * (experiment.REPEATS + int(expected is not None))
    probes = 0

    def measure(key, stage, label):
        nonlocal probes
        if cancel and cancel():
            raise Cancelled
        if progress:
            progress(label, probes, total)
        result = _probe(
            *stage,
            distribution=distribution,
            backend=backend,
            cancel=cancel,
            timeout=timeout,
            **({"tables": table_data[key]} if table_data else {}),
        )
        if result["status"] == "cancelled" or cancel and cancel():
            raise Cancelled
        probes += 1
        return result

    readings = {key: [] for key, _, _ in entries}
    for attempt in range(1, experiment.REPEATS + 1):
        for key, _, stage in entries:
            if stage:
                row = measure(key, stage, f"Running {key} · {attempt}/{experiment.REPEATS}")
                if observations._ours(spec):
                    try:
                        observations._validate(program, experiment._outcome(row), observed=True)
                    except ValueError:
                        row = {
                            "status": "error",
                            "detail": probe_worker.UNSUPPORTED,
                            "backend": row.get("backend", "none"),
                            "duration_ms": row.get("duration_ms", 0),
                        }
            else:
                row = {
                    "status": "error",
                    "detail": "The indexed call is unavailable on the comparison.",
                    "backend": "none",
                    "duration_ms": 0,
                }
            readings[key].append(row)
    sides = [(key, snap, experiment.summarize(readings[key], expected)) for key, snap, _ in entries]
    base = sides[0][2]
    target = sides[1][2] if after else None
    verdict = experiment.classify(base, target)
    test = None
    if expected is not None and verdict != "inconclusive":
        test = _artifact(program, spec, expected)
        test["replays"] = {}
        for key, snap, side in sides:
            check = measure(key, regression.trial(snap.files, test), f"Verifying unittest · {key}")
            status = experiment._test_status(check, side, expected)
            test["replays"][key] = {"result": status, "attempt": check}
            if status == "inconclusive":
                verdict = status
        test["verified"] = verdict != "inconclusive"
    if progress:
        progress("Evidence collected", probes, total)
    receipt = checks._receipt if program else experiment._receipt
    return {
        "base": base,
        "target": target,
        "verdict": verdict,
        "probes": probes,
        "test": test,
        "receipt": receipt(spec, expected, sides, test, verdict),
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }
