"""Emit one portable unittest from validated data. No report text or model code."""

from __future__ import annotations

import hashlib

from .contract import arguments, decode, fingerprint, observe_text, validate_expected
from .isolate import validate_spec


def _typed_assertions(value):
    if type(value) not in (tuple, list, dict, float):
        kind = "type(None)" if value is None else type(value).__name__
        return [f"self.assertIs(type(actual), {kind})", f"self.assertEqual(actual, {value!r})"]
    if type(value) is float:
        return ["self.assertIs(type(actual), float)", f"self.assertEqual(actual.hex(), {value.hex()!r})"]
    # Python equality treats True and 1 alike, including inside containers.
    # Check the nested types and dictionary iteration order as observed.
    return [
        "def assert_same(got, wanted):",
        "    self.assertIs(type(got), type(wanted))",
        "    if type(wanted) is dict:",
        "        assert_same(list(got.items()), list(wanted.items()))",
        "    elif type(wanted) in (tuple, list):",
        "        self.assertEqual(len(got), len(wanted))",
        "        for left, right in zip(got, wanted):",
        "            assert_same(left, right)",
        "    elif type(wanted) is float:",
        "        self.assertEqual(got.hex(), wanted.hex())",
        "    else:",
        "        self.assertEqual(got, wanted)",
        "",
        f"assert_same(actual, {value!r})",
    ]


def render(spec, expected) -> str:
    validate_spec(spec)
    validate_expected(expected, optional=False)
    call = f"subject({arguments(spec)})"
    setup = []
    fn = "subject"
    args = arguments(spec)
    if "method" in spec:
        setup.append(f"instance = {call}")
        fn = f"instance.{spec['method']}"
        args = arguments(spec, "method_")
        call = f"{fn}({args})"
    imports = ["import unittest"]
    if expected["status"] == "exception":
        imports.insert(0, "import inspect")
        # A TypeError from binding and constructor errors must not count as
        # exceptions raised by the requested operation.
        body = [
            f"inspect.signature({fn}).bind({args})",
            "with self.assertRaises(Exception) as raised:",
            f"    {observe_text(call, spec.get('observe'))}",
            f"self.assertEqual(type(raised.exception).__name__, {expected['exception']!r})",
        ]
    else:
        expr = observe_text(call, spec.get("observe"))
        body = [f"actual = {expr}", *_typed_assertions(decode(expected["value"]))]
    check_id = fingerprint([spec, expected])[:16]
    lines = [
        f'"""Regression check {check_id}. Run with the intended package installed."""',
        "",
        *imports,
        "",
        f"from {spec['module']} import {spec['function']} as subject",
        "",
        "",
        "class RegressionTest(unittest.TestCase):",
        "    def test_reported_behavior(self):",
        *[("        " + line) if line else "" for line in (*setup, *body)],
        "",
        "",
        'if __name__ == "__main__":',
        "    unittest.main()",
        "",
    ]
    return "\n".join(lines)


def artifact(spec, expected):
    code = render(spec, expected)
    digest = hashlib.sha256(code.encode()).hexdigest()
    return {"filename": f"test_regression_{digest[:12]}.py", "sha256": digest, "source": code}


def trial(files, check):
    """Stage the exact export as a test module, then invoke its unittest method."""
    module = check["filename"][:-3]
    if check["filename"] in files or module + "/__init__.py" in files:
        raise ValueError("A test file by this name already exists.")
    return (
        {**files, check["filename"]: check["source"].encode()},
        {
            "module": module,
            "function": "RegressionTest",
            "args": [],
            "kwargs": {},
            "method": "test_reported_behavior",
        },
    )
