"""Check whether a returned dictionary or printed flag can hide a different state."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import importlib.metadata
import inspect
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks import mutations
from benchmarks.evaluate import fingerprint
from stillbroken.runner import export_test
from stillbroken.runner._pins import PINS, REPEATS, verified, wheel_dir
from stillbroken.runner._recipes import Check, checks

SNAPSHOT = Path(__file__).with_suffix(".json")
JSONPATH = mutations.PROBE
CLICK = "click-typed-flag"
FLAG = {"name": "version", "typed": True}


def dictionary_after_update():
    from jsonpath_ng import parse

    data = {"c": 1}
    parse("'c'").update(data, 2)
    return data


def callback_value(supplied):
    import click
    from click.testing import CliRunner

    received = []

    @click.command()
    @click.option("--version", "value", is_flag=True, default=False, type=click.BOOL)
    def cli(value):
        received.append(value)
        click.echo(value)

    result = CliRunner().invoke(cli, ["--version"] if supplied else [])
    if result.exit_code:
        raise RuntimeError(result.output) from result.exception
    (value,) = received
    return value


def _callback_observation(supplied):
    value = callback_value(supplied)
    return f"{value!r} ({type(value).__name__}, truthy={bool(value)})"


@dataclass(frozen=True)
class Study:
    package: str
    version: str
    params: dict
    prior: tuple[Check, ...]
    extra: tuple[Check, ...]
    mutant: str
    label: str


STUDIES = {
    JSONPATH: Study(
        mutations.PACKAGE,
        "1.9.1",
        mutations.PARAMS,
        mutations.CASES,
        (
            Check(
                "dict-in-place",
                "Inspect the original dictionary",
                lambda: repr(dictionary_after_update()),
                (),
                "{'c': 2}",
                "control",
            ),
        ),
        "copy-dict",
        "Update a copy of the dictionary",
    ),
    CLICK: Study(
        "click",
        "8.2.1",
        FLAG,
        checks(CLICK, FLAG),
        (
            Check(
                "callback-supplied",
                "Callback with --version",
                _callback_observation,
                (True,),
                "True (bool, truthy=True)",
            ),
            Check(
                "callback-omitted",
                "Callback without --version",
                _callback_observation,
                (False,),
                "False (bool, truthy=False)",
                "control",
            ),
        ),
        "text-flags",
        "Convert boolean flags to strings",
    ),
}


def strengthened_test(probe_id: str) -> str:
    """Extend one fixed export. The generated file contains no simulated behavior."""
    if probe_id == JSONPATH:
        source = mutations.extended_test()
        extra = (
            inspect.getsource(dictionary_after_update)
            + """

class DictionaryControl(unittest.TestCase):
    def test_control_dict_in_place(self):
        self.assertEqual(dictionary_after_update(), {"c": 2})
"""
        )
    elif probe_id == CLICK:
        source = export_test(CLICK, FLAG)
        extra = (
            inspect.getsource(callback_value)
            + """

class CallbackChecks(unittest.TestCase):
    def test_symptom_callback_supplied(self):
        self.assertIs(callback_value(True), True)

    def test_control_callback_omitted(self):
        self.assertIs(callback_value(False), False)
"""
        )
    else:
        raise ValueError("No supplementary test for this probe.")
    body, marker, main = source.partition('if __name__ == "__main__":')
    if not marker:
        raise ValueError("Expected a standalone unittest entry point.")
    return body + extra + "\n\n" + marker + main


def _load_variant(probe_id: str, kind: str) -> None:
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        raise RuntimeError("Study workers require python -IBS.")
    if kind not in ("release", "mutant"):
        raise ValueError("Unknown study variant.")
    from stillbroken.runner._worker import _restrict

    _restrict()
    study = STUDIES[probe_id]
    pin = PINS[study.package][study.version]
    wheel = Path.cwd() / pin["filename"]
    verified(wheel, pin)
    sys.path.insert(0, str(wheel))
    if importlib.metadata.version(study.package) != study.version:
        raise ValueError("Unexpected distribution version.")
    if kind == "release":
        return
    if probe_id == JSONPATH:
        from jsonpath_ng.jsonpath import Fields

        update = Fields.update

        def copy_dict(self, data, val):
            return update(self, data.copy() if isinstance(data, dict) else data, val)

        Fields.update = copy_dict
    elif probe_id == CLICK:
        from click.types import BoolParamType

        convert = BoolParamType.convert

        def text_flags(self, value, param, ctx):
            result = convert(self, value, param, ctx)
            return str(result) if getattr(param, "is_flag", False) and not param.is_eager else result

        BoolParamType.convert = text_flags


def _worker(probe_id: str, kind: str) -> None:
    _load_variant(probe_id, kind)
    from stillbroken.runner._worker import _measure

    study = STUDIES[probe_id]
    observed = {}
    for case in study.prior + study.extra:
        first, *rest = [_measure(case) for _ in range(REPEATS)]
        if first["status"] == "error" or any(other != first for other in rest):
            raise ValueError(f"Unreliable observation for {case.id}.")
        observed[case.id] = first["observed"]
    print(json.dumps(observed))


def _invoke(probe_id: str, kind: str) -> dict:
    study = STUDIES[probe_id]
    pin = PINS[study.package][study.version]
    with tempfile.TemporaryDirectory(prefix="strength-") as tmp:
        (Path(tmp) / pin["filename"]).write_bytes(verified(wheel_dir() / pin["filename"], pin))
        result = subprocess.run(
            [sys.executable, "-IBS", str(Path(__file__).resolve()), "--worker", probe_id, kind],
            cwd=tmp,
            env={"HOME": tmp, "TMPDIR": tmp, "LANG": "C.UTF-8", "TZ": "UTC"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=8,
        )
    if result.returncode or len(result.stdout) > 16_384:
        raise ValueError(f"Could not measure {probe_id} {kind}.")
    return json.loads(result.stdout)


def measure(saved: dict | None = None) -> dict:
    """Score observations from four isolated workers or a recording without executing it."""
    studies = {}
    for probe_id, study in STUDIES.items():
        cases = study.prior + study.extra
        variants = []
        for i, kind in enumerate(("release", "mutant")):
            observed = (
                _invoke(probe_id, kind)
                if saved is None
                else saved["studies"][probe_id]["variants"][i]["observed"]
            )
            if (
                not isinstance(observed, dict)
                or observed.keys() != {case.id for case in cases}
                or any(not isinstance(v, str) or len(v) > 500 for v in observed.values())
            ):
                raise ValueError("Invalid study observations.")
            variants.append(
                {
                    "id": study.mutant if i else "release",
                    "kind": kind,
                    "label": study.label if i else "Published release",
                    "observed": observed,
                    "prior_passed": sum(observed[c.id] == c.expected for c in study.prior),
                    "extra_passed": sum(observed[c.id] == c.expected for c in study.extra),
                }
            )
        studies[probe_id] = {
            "package": study.package,
            "version": study.version,
            "params": dict(study.params),
            "wheel_sha256": PINS[study.package][study.version]["sha256"],
            "prior_total": len(study.prior),
            "extra_total": len(study.extra),
            "checks": [
                {
                    "id": c.id,
                    "label": c.label,
                    "expected": c.expected,
                    "kind": c.kind,
                    "suite": "prior" if c in study.prior else "extra",
                }
                for c in cases
            ],
            "variants": variants,
        }
    python = platform.python_version() if saved is None else saved["python"]
    return {
        "schema_version": 1,
        "python": python,
        "repeats": REPEATS,
        "studies": studies,
        "recording_sha256": fingerprint([python, studies]),
    }


def load_results() -> dict:
    saved = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if fingerprint(measure(saved)) != fingerprint(saved):
        raise ValueError("The recorded checks, observations or counts changed.")
    return saved


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Compare fresh observations to the archive.")
    mode.add_argument("--test", choices=STUDIES, help="Print a standalone regression test.")
    args = parser.parse_args(argv)
    if args.test:
        print(strengthened_test(args.test), end="")
        return 0
    try:
        fresh = measure()
        if fresh["studies"] != load_results()["studies"]:
            raise ValueError("Fresh observations differ from the archive.")
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
    for study in fresh["studies"].values():
        for row in study["variants"]:
            print(
                f"Checked {study['package']} {study['version']} {row['id']}  "
                f"prior {row['prior_passed']}/{study['prior_total']}  "
                f"extra {row['extra_passed']}/{study['extra_total']}"
            )
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker" and sys.flags.isolated:
        _worker(sys.argv[2], sys.argv[3])
    else:
        raise SystemExit(main())
