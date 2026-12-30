"""Read one checked instruction. Run only the corresponding reviewed operation."""

from __future__ import annotations

import contextlib
import importlib.metadata
import io
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from stillbroken.json_input import read_object  # noqa: E402
from stillbroken.runner._worker import _restrict  # noqa: E402
from stillbroken.runner._pins import REPEATS, verified  # noqa: E402
from stillbroken.lab.pins import PINS, dependencies  # noqa: E402
from stillbroken.lab.contract import encode, validate  # noqa: E402
from stillbroken.lab.calendar_zones import artifacts  # noqa: E402
from stillbroken.lab.unavailable import CalendarOverflow, Unavailable  # noqa: E402


def _measure(adapter, spec) -> dict:
    # Recreate every input from its serialized form. Mutating package functions
    # must not affect the following repeat or change what we export.
    try:
        result = {"value": adapter.measure(read_object(spec.decode("utf-8")))}
    except CalendarOverflow:
        result = {"exception": "OverflowError"}
    except (MemoryError, RecursionError, OSError, OverflowError, ImportError):
        raise
    except Exception as exc:
        if not isinstance(
            exc, (ValueError, TypeError, LookupError, AttributeError, ArithmeticError, RuntimeError)
        ) and not type(exc).__module__.startswith(("click.", "pydash.")):
            raise
        # Never relay arbitrary exception messages or tracebacks.
        result = {"exception": type(exc).__name__}
    if len(encode(result)) > 8192:
        raise OverflowError("Result too large.")
    return result


def execute() -> dict:
    request = read_object(sys.stdin.buffer.read(8192).decode("utf-8"))
    package, version = request["package"], request["version"]
    repeats = request.get("repeats")
    if type(repeats) is not int or repeats not in (1, REPEATS - 1):
        raise ValueError("Unknown repetition schedule.")
    adapter = validate(package, request["spec"])
    spec = encode(request["spec"])
    for name, tag in dict.fromkeys(
        ((package, version), *dependencies(package, version), *artifacts(package, request["spec"]))
    ):
        pin = PINS[name][tag]
        wheel = Path.cwd() / pin["filename"]
        verified(wheel, pin)
        sys.path.append(str(wheel))
        if importlib.metadata.version(name) != tag:
            raise ValueError("Unexpected distribution version.")

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        if adapter.control() is not True:
            return {"error": "control"}
        first, *rest = [_measure(adapter, spec) for _ in range(repeats)]
        if any(encode(other) != encode(first) for other in rest):
            return {"error": "unstable"}
        if adapter.control() is not True:
            return {"error": "control"}
    return {"result": first}


if __name__ == "__main__":
    _restrict()
    try:
        message = execute()
    except (OverflowError, RecursionError, MemoryError):
        message = {"error": "bounds"}
    except Unavailable:
        message = {"error": "unavailable"}
    except Exception:
        message = {"error": "worker"}
    sys.stdout.buffer.write(encode(message))
