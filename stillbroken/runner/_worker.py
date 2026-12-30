"""One isolated interpreter per release. This file is a private worker entry point."""

from __future__ import annotations

import importlib.metadata
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _catalog import find_probe, validate_params  # noqa: E402
from _pins import PINS, REPEATS, dependencies, verified  # noqa: E402
from _recipes import Check, checks  # noqa: E402


def _restrict() -> None:
    if os.name == "posix":
        import resource

        limits = [(resource.RLIMIT_CPU, 5), (resource.RLIMIT_NOFILE, 64), (resource.RLIMIT_FSIZE, 0)]
        if sys.platform.startswith("linux"):
            limits.append((resource.RLIMIT_AS, 384 * 1024 * 1024))
        for limit, ceiling in limits:
            _, hard = resource.getrlimit(limit)
            value = ceiling if hard == resource.RLIM_INFINITY else min(ceiling, hard)
            resource.setrlimit(limit, (value, value))

    # Defense in depth for the reviewed pure-Python wheels. CPython audit hooks
    # cannot contain arbitrary native code and are not a security sandbox.
    def audit(event, args):
        if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn")):
            raise PermissionError("External communication is disabled.")
        if event in {
            "os.system",
            "os.remove",
            "os.rename",
            "os.rmdir",
            "os.mkdir",
            "os.symlink",
            "os.link",
            "os.truncate",
            "os.chmod",
            "os.fork",
            "os.forkpty",
        }:
            raise PermissionError("This operation is disabled in a release check.")
        if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_CREAT):
            raise PermissionError("Release checks are read-only.")

    sys.addaudithook(audit)


def _measure(check: Check) -> dict:
    try:
        text = check.function(*check.args)
    except Exception as exc:
        known = check.exception
        if not known or not isinstance(exc, known[0]) or known[1] not in str(exc):
            # Do not relay tracebacks or arbitrary exception content to the browser.
            return {"status": "error", "observed": f"Unexpected {type(exc).__name__}"}
        text = f"{type(exc).__name__}: {exc}"
    return {"status": "pass" if text == check.expected else "fail", "observed": text[:500]}


def main() -> None:
    _restrict()
    request = json.loads(sys.stdin.buffer.read(4096))
    key, version = request["probe_id"], request["version"]
    params = validate_params(key, request["params"])
    package = find_probe(key)["package"]
    for name, tag in ((package, version), *dependencies(package, version)):
        pin = PINS[name][tag]
        wheel = Path.cwd() / pin["filename"]
        verified(wheel, pin)
        sys.path.append(str(wheel))
        if importlib.metadata.version(name) != tag:
            raise ValueError("Unexpected distribution version.")

    results = []
    for check in checks(key, params):
        first, *rest = [_measure(check) for _ in range(REPEATS)]
        if any(other != first for other in rest):
            first = {"status": "error", "observed": "Inconsistent observations across repeats"}
        results.append({"id": check.id, **first})
    print(json.dumps(results))


if __name__ == "__main__":
    main()
