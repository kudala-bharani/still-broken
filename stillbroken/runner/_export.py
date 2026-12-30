"""Export the very same callables used for the live measurements."""

from __future__ import annotations

import inspect
from functools import lru_cache

from ._catalog import find_probe, validate_params
from ._recipes import Check, checks


@lru_cache(maxsize=32)
def _source(function) -> str:
    return inspect.getsource(function).rstrip()


def _call(check: Check) -> str:
    args = ", ".join(repr(arg) for arg in check.args)
    return f"{check.function.__name__}({args})"


def snippet(check: Check) -> str:
    return f"{_source(check.function)}\n\n\nprint({_call(check)})\n"


def describe(check: Check) -> dict:
    return {
        "id": check.id,
        "label": check.label,
        "kind": check.kind,
        "expected": check.expected,
        "code": snippet(check),
    }


def preview_checks(probe_id: str, params: dict) -> list[dict]:
    """Describe the planned symptoms and controls without starting a worker."""
    return [describe(case) for case in checks(probe_id, validate_params(probe_id, params))]


def operation_label(probe: dict, params: dict) -> str:
    """Display the selected operation even when it differs from the catalog default."""
    if probe["id"] == "click-typed-flag" and not params["typed"]:
        return "Boolean flag with an inferred type"
    if probe["id"] == "jsonpath-nonmapping":
        if params["operations"] != "both" or params["inputs"] != "both":
            method = {"both": "Update and filter", "filter": "Filter", "update": "Update"}
            value = {"both": "lists and strings", "string": "a string", "list": "a list"}
            return f"{method[params['operations']]} on {value[params['inputs']]}"
    return probe["label"]


def _test_args(module):
    """Select and verify the import before running this file as a script."""
    import argparse
    from importlib import import_module
    from pathlib import Path
    import sys

    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--checkout", type=Path, metavar="PATH", help="Local repository root")
    args, remaining = parser.parse_known_args()
    expected = None
    if args.checkout is not None:
        root = args.checkout.expanduser().resolve()
        paths = [base / module / "__init__.py" for base in (root, root / "src")]
        found = [path for path in paths if path.is_file()]
        if len(found) != 1:
            parser.error(f"Expected exactly one of {paths[0]} or {paths[1]}")
        expected = found[0].resolve()
        if root not in expected.parents:
            parser.error(f"{expected} is outside the checkout at {root}")
        sys.path.insert(0, str(found[0].parent.parent))
    try:
        source = getattr(import_module(module), "__file__", None)
    except ImportError as exc:
        parser.error(f"Cannot import {module}. Check the environment and dependencies. {exc}")
    if not source:
        parser.error(f"Cannot verify the import path for {module}")
    actual = Path(source).resolve()
    if expected is not None and actual != expected:
        parser.error(f"Imported {actual} but expected {expected}")
    print(f"Python {sys.version.split()[0]} | {module} from {actual}", file=sys.stderr)
    return [sys.argv[0], *remaining]


def export_test(probe_id: str, params: dict) -> str:
    """Build a self-contained unittest file for an environment with this package."""
    params = validate_params(probe_id, params)
    cases = checks(probe_id, params)
    probe = find_probe(probe_id)
    module = probe["package"].replace("-", "_")
    parts = [
        f'"""Still Broken?  |  {operation_label(probe, params)}\n\n'
        f"python -B FILE.py                  # use {probe['package']} from this environment\n"
        "python -B FILE.py --checkout PATH  # use a local repo with dependencies installed\n\n"
        "Check the printed import path. Each test runs once. OK covers these inputs only.\n"
        "A test_symptom_* failure shows a mismatch if all controls pass.\n"
        'Any test_control_* failure or ERROR makes the result inconclusive.\n"""\n'
        "import unittest",
        *dict.fromkeys(_source(case.function) for case in cases),
    ]
    methods = []
    for case in cases:
        name = case.id.replace("-", "_")
        body = [
            f"    def test_{case.kind}_{name}(self):",
            f'        """{case.label}."""',
        ]
        if case.exception is not None:
            exc, fragment = case.exception
            body.extend(
                [
                    "        try:",
                    f"            observed = {_call(case)}",
                    f"        except {exc.__name__} as exc:",
                    f"            if {fragment!r} not in str(exc):",
                    "                raise",
                    '            self.fail(f"{type(exc).__name__}: {exc}")',
                    f"        self.assertEqual(observed, {case.expected!r})",
                ]
            )
        else:
            body.append(f"        self.assertEqual({_call(case)}, {case.expected!r})")
        methods.append("\n".join(body))
    parts.append("class ReleaseCheck(unittest.TestCase):\n" + "\n\n".join(methods))
    parts.append(_source(_test_args))
    parts.append(
        f'if __name__ == "__main__":\n    unittest.main(argv=_test_args("{module}"), verbosity=2)\n'
    )
    return "\n\n\n".join(parts)
