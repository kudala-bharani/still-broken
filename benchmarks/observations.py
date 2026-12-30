"""Check which differences the Click recipes can see in workflow pairs p18 and p21."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks.evaluate import fingerprint
from stillbroken.runner._pins import PINS, REPEATS, verified, wheel_dir
from stillbroken.runner._recipes import captured_output, parameter_source

SNAPSHOT = Path(__file__).with_name("measurement-observations.json")
VERSIONS = {"p18": ("8.1.8", "8.2.0", "8.2.1"), "p21": ("8.3.3", "8.4.0", "8.4.1")}


def _output(raw):
    return {"raw_output": raw, "recipe_output": repr(raw.strip())}


def _sources(conversions, callback):
    return {
        "convert_sources": conversions,
        "conversion_count": len(conversions),
        "callback_source": callback,
        "recipe_convert": str(conversions[-1]),
        "recipe_callback": str(callback),
    }


def synthetic_counterexamples():
    """Apply the same projections to invented inputs, independently of the release runs."""
    return {
        "p18": {
            "difference": "Final newline present or missing",
            "variants": [_output("test\n"), _output("test")],
        },
        "p21": {
            "difference": "One or two calls to convert",
            "variants": [_sources(["COMMANDLINE"] * count, "COMMANDLINE") for count in (1, 2)],
        },
    }


def _stderr():
    import click
    from click.testing import CliRunner

    @click.command()
    def cli():
        print("test", file=sys.stderr)
        sys.exit(3)

    result = CliRunner().invoke(cli)
    if result.exit_code != 3 or not isinstance(result.exception, SystemExit):
        raise ValueError("Unexpected command exit.")
    row = _output(result.output)
    if row["recipe_output"] != captured_output(3, "stderr"):
        raise ValueError("The instrumented output disagrees with the recipe.")
    return {"exit_code": result.exit_code, **row}


def _profile():
    import click
    from click.testing import CliRunner

    conversions, callbacks = [], []

    class Source(click.ParamType):
        name = "source"

        def convert(self, value, param, ctx):
            source = ctx.get_parameter_source(param.name)
            conversions.append(getattr(source, "name", None))
            return getattr(source, "name", "None")

    @click.command()
    @click.option("--profile", "value", type=Source(), default="fallback")
    @click.pass_context
    def cli(ctx, value):
        callbacks.append(getattr(ctx.get_parameter_source("value"), "name", None))
        click.echo(value)

    result = CliRunner().invoke(cli, ["--profile", "explicit"])
    if result.exit_code or not conversions or len(callbacks) != 1:
        raise ValueError("Incomplete conversion trace.")
    row = _sources(conversions, callbacks[0])
    if (
        row["recipe_convert"] != result.output.strip()
        or row["recipe_convert"] != parameter_source("profile", True, True)
        or row["recipe_callback"] != parameter_source("profile", True, False)
    ):
        raise ValueError("The instrumented sources disagree with the recipe.")
    return row


def _worker(pair, version):
    if sys.implementation.name != "cpython" or not (
        sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
    ):
        raise RuntimeError("Observation workers require CPython -IBS.")
    from stillbroken.runner._worker import _restrict

    _restrict()
    if version not in VERSIONS[pair]:
        raise ValueError("Unexpected release.")
    pin = PINS["click"][version]
    wheel = Path.cwd() / pin["filename"]
    verified(wheel, pin)
    sys.path.insert(0, str(wheel))
    if importlib.metadata.version("click") != version:
        raise ValueError("Unexpected distribution version.")
    observe = {"p18": _stderr, "p21": _profile}[pair]
    first, *rest = [observe() for _ in range(REPEATS)]
    if any(row != first for row in rest):
        raise ValueError("Inconsistent observations across repeats.")
    print(json.dumps(first))


def _invoke(pair, version):
    pin = PINS["click"][version]
    with tempfile.TemporaryDirectory(prefix="observations-") as tmp:
        (Path(tmp) / pin["filename"]).write_bytes(verified(wheel_dir() / pin["filename"], pin))
        result = subprocess.run(
            [sys.executable, "-IBS", str(Path(__file__).resolve()), "--worker", pair, version],
            cwd=tmp,
            env={"HOME": tmp, "TMPDIR": tmp, "LANG": "C.UTF-8", "TZ": "UTC"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=8,
        )
    if result.returncode or len(result.stdout) > 16_384:
        raise ValueError(f"Could not reliably measure {pair} on Click {version}.")
    return {"wheel_sha256": pin["sha256"], **json.loads(result.stdout)}


def measure():
    return {
        "schema_version": 1,
        "package": "click",
        "python": platform.python_version(),
        "repeats": REPEATS,
        "inputs": {
            "p18": {"probe_id": "click-exit-stderr", "stream": "stderr", "text": "test", "exit_code": 3},
            "p21": {"probe_id": "click-parameter-source", "argv": ["--profile", "explicit"]},
        },
        "releases": {
            pair: {version: _invoke(pair, version) for version in versions}
            for pair, versions in VERSIONS.items()
        },
        "synthetic_counterexamples": synthetic_counterexamples(),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", required=True, help="Verify the saved measurements."
    )
    parser.parse_args(argv)
    try:
        saved = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        fresh = measure()
        reference, current = saved.pop("python"), fresh.pop("python")
        if fingerprint(saved) != fingerprint(fresh):
            raise ValueError("Fresh observations differ from the archive.")
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
    print(f"Verified Click measurements on CPython {current} (reference {reference}, {REPEATS} repeats).")
    for version, row in fresh["releases"]["p18"].items():
        print(f"p18  {version}  output {row['raw_output']!r}  recipe {row['recipe_output']}")
    for version, row in fresh["releases"]["p21"].items():
        print(
            f"p21  {version}  convert {row['convert_sources']}  calls {row['conversion_count']}  "
            f"callback {row['callback_source']}"
        )
    for pair, example in fresh["synthetic_counterexamples"].items():
        print(f"Synthetic {pair}  {example['difference']}  same recipe observation")
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker" and sys.flags.isolated:
        _worker(*sys.argv[2:])
    else:
        raise SystemExit(main())
