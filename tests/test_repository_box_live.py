"""Real OS boundary tests on a tiny, locally authored package."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from workbench import isolate, probe_worker as worker


PACKAGE = {
    "toy/__init__.py": b"from ._core import echo as alias, Box\n",
    "toy/_core.py": b"""
from pathlib import Path
from json import loads as foreign
from math import sqrt as builtin
import os, resource, socket, subprocess, sys, time

calls = 0
def echo(value):
    print("private stdout")
    os.write(2, b"private stderr")
    return value

def state(data):
    global calls
    calls += 1
    data.append(calls)
    return data

def nested():
    return {1: [("a", b"x"), None], "$kind": "text"}

def iterator(n):
    return iter(range(n))

def options():
    return {"three", "one", "two"}

def huge():
    return "x" * 32768

def nonfinite():
    return float("nan")

def fail():
    raise TypeError("private error")

def crash():
    raise SystemExit(12)

def info():
    keys = ("CPU", "CORE", "NPROC", "NOFILE", "FSIZE")
    return {
        "env": dict(os.environ),
        "limits": [resource.getrlimit(getattr(resource, "RLIMIT_" + k))[1] for k in keys],
        "isolated": bool(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode),
        "site": any("site-packages" in entry for entry in sys.path),
    }

def read_host(path):
    return Path(path).read_text()

def write_file(path):
    return Path(path).write_text("harmless")

def bind_local():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))

def interfaces():
    return sorted(os.listdir("/sys/class/net"))

def process():
    return subprocess.run([sys.executable, "-V"]).returncode

def delay():
    time.sleep(15)

class Box:
    def __init__(self, value):
        if value is None:
            raise ValueError("private constructor")
        self.value = value

    def multiply(self, factor, *, plus=0):
        return self.value * factor + plus

    def fail(self):
        raise ValueError("private method")

    @staticmethod
    def static():
        return False

    def __str__(self):
        return f"box({self.value})"
""",
    "brokenpkg.py": b'raise ValueError("private import detail")',
}
BASE = {"module": "toy._core", "function": "echo", "args": [1], "kwargs": {}}


class RealBoxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A named test backend is a requirement. In auto mode unsupported hosts
        # still run the protocol, command and fail-closed checks in the other file.
        cls.backend = os.environ.get("STILLBROKEN_TEST_BOX", "auto")
        check = isolate.run(PACKAGE, BASE, backend=cls.backend)
        if check["status"] == "unavailable" and cls.backend == "auto":
            raise unittest.SkipTest("No verified local isolation backend")
        if check["status"] != "ok" or check["value"] != 1:
            raise AssertionError(check)
        cls.backend = check["backend"]

    def measure(self, function, *args, **options):
        spec = dict(BASE, function=function, args=list(args))
        spec.update(options)
        result = isolate.run(PACKAGE, spec, backend=self.backend)
        self.assertEqual(result.pop("backend"), self.backend)
        self.assertGreaterEqual(result.pop("duration_ms"), 0)
        self.assertNotIn("private", str(result))
        return result

    def test_repeatability_aliases_state_and_typed_observations(self):
        item = {"$kind": "tuple", "items": [1, {"$kind": "bytes", "hex": "0001ff"}]}
        self.assertEqual(self.measure("alias", item, module="toy"), {"status": "ok", "value": item})
        expected = worker._output({1: [("a", b"x"), None], "$kind": "text"})
        self.assertEqual(self.measure("nested"), {"status": "ok", "value": expected})
        original = [9]
        for _ in range(3):
            self.assertEqual(self.measure("state", original), {"status": "ok", "value": [9, 1]})
        self.assertEqual(original, [9])

    def test_constructors_methods_attributes_and_string_observation(self):
        result = self.measure(
            "Box", 5, module="toy", method="multiply", method_args=[3], method_kwargs={"plus": 2}
        )
        self.assertEqual(result, {"status": "ok", "value": 17})
        self.assertEqual(self.measure("Box", 5, observe="attr:value"), {"status": "ok", "value": 5})
        self.assertEqual(self.measure("Box", 5, observe="str"), {"status": "ok", "value": "box(5)"})
        for method in ("missing", "static"):
            self.assertEqual(self.measure("Box", 5, method=method)["detail"], worker.METHOD)
        self.assertEqual(self.measure("Box", 5, method="multiply")["detail"], worker.ARGUMENTS)
        self.assertEqual(self.measure("Box", None, method="fail")["detail"], worker.CONSTRUCTOR)
        self.assertEqual(
            self.measure("Box", 5, method="fail"), {"status": "exception", "exception": "ValueError"}
        )

    def test_call_exception_is_distinct_from_import_binding_and_runtime_errors(self):
        self.assertEqual(self.measure("fail"), {"status": "exception", "exception": "TypeError"})
        self.assertEqual(self.measure("echo")["detail"], worker.ARGUMENTS)
        self.assertEqual(self.measure("crash")["detail"], worker.RUNTIME)
        self.assertEqual(self.measure("fail", module="brokenpkg")["detail"], worker.IMPORT)
        for name in ("missing", "builtin", "foreign"):
            self.assertEqual(self.measure(name)["detail"], worker.SYMBOL)

    def test_iterables_are_bounded_and_unsupported_values_never_inferred(self):
        self.assertEqual(self.measure("iterator", 128, observe="list")["value"], list(range(128)))
        self.assertEqual(self.measure("options", observe="sorted")["value"], ["one", "three", "two"])
        for result in (
            self.measure("iterator", 129, observe="list"),
            self.measure("Box", 1),
            self.measure("options"),
            self.measure("huge"),
            self.measure("nonfinite"),
        ):
            self.assertEqual(result, {"status": "error", "detail": worker.UNSUPPORTED})

    def test_actual_resource_limits_and_environment(self):
        with patch.dict(os.environ, {"STILLBROKEN_TEST_SECRET": "private", "PYTHONPATH": "private"}):
            info = self.measure("info")["value"]
        self.assertEqual(info["env"], {"TZ": "UTC", "LANG": "C.UTF-8"})
        self.assertEqual(info["limits"], [worker.CPU_SECONDS, 0, 1, 48, 0])
        self.assertTrue(info["isolated"])
        self.assertFalse(info["site"])

    def test_host_read_writes_external_network_and_subprocess_unavailable(self):
        denied = {"status": "error", "detail": worker.RUNTIME}
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp).resolve() / "private.txt"
            outside.write_text("private")
            self.assertEqual(self.measure("read_host", str(outside)), denied)
            self.assertEqual(self.measure("write_file", str(outside)), denied)
            self.assertEqual(self.measure("write_file", "newfile.txt"), denied)
            self.assertEqual(outside.read_text(), "private")
        self.assertEqual(self.measure("process"), denied)
        if self.backend == "macos":
            self.assertEqual(self.measure("bind_local"), denied)
        else:
            self.assertLessEqual(set(self.measure("interfaces")["value"]), {"lo"})

    def test_cancel_timeout_and_cleanup(self):
        spec = dict(BASE, function="delay", args=[])
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp):
            for expected in ("cancelled", "timeout"):
                start = time.monotonic()
                cancel = (lambda: time.monotonic() - start > 0.15) if expected == "cancelled" else None
                timeout = 6.0 if cancel else 0.15
                result = isolate.run(PACKAGE, spec, backend=self.backend, cancel=cancel, timeout=timeout)
                self.assertEqual(result["status"], expected)
                self.assertLess(time.monotonic() - start, 5)
                self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertEqual(self.measure("echo", 2), {"status": "ok", "value": 2})
