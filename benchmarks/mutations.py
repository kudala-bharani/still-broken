"""Test the #104 recipe against two releases and four in-memory variants of Fields.update."""

from __future__ import annotations

import argparse
import importlib.metadata
import inspect
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and not __package__:  # The isolated worker starts from a clean directory.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks.evaluate import fingerprint
from stillbroken.runner import export_test, validate_params
from stillbroken.runner._pins import PINS, REPEATS, verified, wheel_dir
from stillbroken.runner._recipes import Check, checks

SNAPSHOT = Path(__file__).with_suffix(".json")
PACKAGE = "jsonpath-ng"
PROBE = "jsonpath-nonmapping"
PARAMS = validate_params(PROBE, {"field": "c", "operations": "both", "inputs": "both"})
RECIPE = checks(PROBE, PARAMS)
VARIANTS = {
    "original": ("1.8.0", "release", "Original release"),
    "pr-guard": ("1.8.0", "simulation", "PR #259 guard only"),
    "dict-only": ("1.8.0", "mutant", "Only update dicts"),
    "no-update": ("1.8.0", "mutant", "Skip every update"),
    "released": ("1.9.1", "release", "Released fix"),
    "bypass": ("1.9.1", "mutant", "Bypass the guard"),
}


def update_userdict(field):
    from collections import UserDict
    from jsonpath_ng import parse

    data = UserDict({field: 1})
    parse(repr(field)).update(data, 2)
    return repr(dict(data))


EXTRA = Check(
    "update-userdict",
    "Update a UserDict",
    update_userdict,
    (PARAMS["field"],),
    repr({PARAMS["field"]: 2}),
    "control",
)
CASES = (*RECIPE, EXTRA)


def extended_test() -> str:
    """Preserve the normal export and add the exact control measured in this study."""
    body, marker, main = export_test(PROBE, PARAMS).partition('if __name__ == "__main__":')
    if not marker:
        raise ValueError("Expected a standalone unittest entry point.")
    return (
        body + "# Supplementary control for issue #104. The original six checks are above.\n"
        f"{inspect.getsource(update_userdict)}\n\n"
        "class MappingControl(unittest.TestCase):\n"
        "    def test_control_update_userdict(self):\n"
        f"        self.assertEqual(update_userdict({EXTRA.args[0]!r}), {EXTRA.expected!r})\n\n\n"
        + marker
        + main
    )


def _load_variant(key: str) -> None:
    """Only called in a disposable child, also used to verify the standalone export."""
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        raise RuntimeError("Mutation workers require python -IBS.")
    from stillbroken.runner._worker import _restrict

    _restrict()
    version, kind, _ = VARIANTS[key]
    pin = PINS[PACKAGE][version]
    wheel = Path.cwd() / pin["filename"]
    verified(wheel, pin)
    sys.path.insert(0, str(wheel))
    if importlib.metadata.version(PACKAGE) != version:
        raise ValueError("Unexpected distribution version.")

    if kind != "release":
        from jsonpath_ng.jsonpath import Fields

        def update(self, data, val):
            if key == "no-update":
                return data
            if key == "dict-only" and not isinstance(data, dict):
                return data
            if key == "pr-guard" and not hasattr(data, "get"):
                return data
            # Both versions have this delegate. The bypass reaches it unconditionally.
            return self._update_base(data, val, create=False)

        Fields.update = update


def _worker(key: str) -> None:
    _load_variant(key)
    from stillbroken.runner._worker import _measure

    observed = {}
    for case in CASES:
        first, *rest = [_measure(case) for _ in range(REPEATS)]
        if first["status"] == "error" or any(item != first for item in rest):
            raise ValueError(f"Unreliable measurement for {case.id}.")
        observed[case.id] = first["observed"]
    print(json.dumps(observed))


def _invoke(key: str) -> dict:
    pin = PINS[PACKAGE][VARIANTS[key][0]]
    with tempfile.TemporaryDirectory(prefix="mutation-") as tmp:
        (Path(tmp) / pin["filename"]).write_bytes(verified(wheel_dir() / pin["filename"], pin))
        process = subprocess.run(
            [sys.executable, "-IBS", str(Path(__file__).resolve()), "--worker", key],
            cwd=tmp,
            env={"HOME": tmp, "TMPDIR": tmp, "TZ": "UTC", "LANG": "C.UTF-8"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=8,
        )
    if process.returncode or len(process.stdout) > 16_384:
        raise ValueError(f"Could not reliably measure {key}.")
    return json.loads(process.stdout)


def measure(saved: dict | None = None) -> dict:
    """Only fixed keys reach a worker. Saved observations can be scored without executing anything."""
    rows = []
    for i, (key, (version, kind, label)) in enumerate(VARIANTS.items()):
        observed = _invoke(key) if saved is None else saved["variants"][i]["observed"]
        if (
            not isinstance(observed, dict)
            or observed.keys() != {c.id for c in CASES}
            or any(not isinstance(v, str) or len(v) > 500 for v in observed.values())
        ):
            raise ValueError(f"Invalid observations for {key}.")
        rows.append(
            {
                "id": key,
                "label": label,
                "version": version,
                "kind": kind,
                "observed": observed,
                "recipe_passed": sum(observed[c.id] == c.expected for c in RECIPE),
                "extra_passed": int(observed[EXTRA.id] == EXTRA.expected),
            }
        )
    python = platform.python_version() if saved is None else saved["python"]
    return {
        "schema_version": 1,
        "package": PACKAGE,
        "probe_id": PROBE,
        "params": dict(PARAMS),
        "pr_url": "https://github.com/jsonpath-ng/jsonpath-ng/pull/259",
        "python": python,
        "repeats": REPEATS,
        "recording_sha256": fingerprint([python, rows]),
        "wheels": {v: PINS[PACKAGE][v]["sha256"] for v, _, _ in VARIANTS.values()},
        "checks": [
            {
                "id": c.id,
                "label": c.label,
                "kind": c.kind,
                "suite": "extra" if c is EXTRA else "recipe",
                "expected": c.expected,
            }
            for c in CASES
        ],
        "variants": rows,
    }


def load_results() -> dict:
    saved = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if fingerprint(measure(saved)) != fingerprint(saved):
        raise ValueError("The recorded inputs, observations or counts have changed.")
    return saved


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="Rerun every variant and compare the archive.")
    action.add_argument("--write", action="store_true", help="Rerun every variant and replace the archive.")
    args = parser.parse_args(argv)
    try:
        fresh = measure()
        if args.write:
            SNAPSHOT.write_text(json.dumps(fresh, indent=2) + "\n", encoding="utf-8")
        elif load_results()["variants"] != fresh["variants"]:
            raise ValueError("Fresh observations differ from the recorded study.")
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
    verb = "Recorded" if args.write else "Checked"
    print(f"{verb} {len(VARIANTS)} variants, {len(CASES)} checks each, {REPEATS} repeats per check.")
    for row in fresh["variants"]:
        print(
            f"{row['version']} {row['id']:<10}  recipe {row['recipe_passed']}/{len(RECIPE)}  "
            f"UserDict {row['extra_passed']}/1"
        )
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker" and sys.flags.isolated:
        _worker(sys.argv[2])
    else:
        raise SystemExit(main())
