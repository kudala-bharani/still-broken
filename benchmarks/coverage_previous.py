"""Run the archived reader on the same original texts, in a temporary directory."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import subprocess
import sys

from stillbroken.runner._pins import wheel_dir

from .coverage_run import BASE, ROOT, digest, load, lock_path, verify_sources
from .coverage_score import require

# Only the package implementation is historical. The original editor benchmark
# entry point and workflow used here are independently hash-locked in both runs.
_CHILD = """
import importlib.util,json,sys
from pathlib import Path
scratch, root = Path.cwd(), Path(sys.argv[1])
sys.path[:0] = [str(scratch), str(root)]
from stillbroken.lab import service
assert Path(service.__file__).resolve().is_relative_to(scratch)
spec = importlib.util.spec_from_file_location("benchmarks.historical_coverage",scratch/"coverage_run.py")
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
packet={}
rows=module.measure(json.load(sys.stdin),packet)
json.dump([rows, packet], sys.stdout, allow_nan=False)
"""


def archived_measure(pairs, stage="final"):
    require(stage in ("final", "expansion", "transfer"), "Unexpected archive.")
    verify_sources(stage)
    lock = load(lock_path(stage))
    directory = ROOT / ".work"
    directory.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="older-reader-", dir=directory) as temp:
        for name, expected in lock["files"].items():
            if not (name.startswith("stillbroken/") or name == "benchmarks/coverage_run.py"):
                continue
            relative = Path(name)
            require(".." not in relative.parts and not relative.is_absolute(), "Unexpected archived path.")
            file = BASE / "archive" / f"coverage-{stage}" / relative
            if not file.is_file():
                file = ROOT / relative
            require(digest(file) == expected, "Prior reader source differs.")
            dest = Path(temp) / ("coverage_run.py" if name.startswith("benchmarks/") else relative)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(file.read_bytes())
            require(digest(dest) == expected, "Historical copy differs.")
        env = {k: v for k, v in os.environ.items() if not k.startswith("STILLBROKEN_")}
        env["STILLBROKEN_WHEELS"] = str(wheel_dir().resolve())
        env["TMPDIR"] = temp
        job = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", "-c", _CHILD, str(ROOT)],
            input=json.dumps(pairs).encode(),
            capture_output=True,
            cwd=temp,
            env=env,
            timeout=720,
        )
        if job.returncode:
            raise ValueError(
                f"Could not replay previous workflow. {job.stderr.decode('utf-8', 'replace')[-650:]}"
            )
        rows, packet = json.loads(job.stdout)
        require(len(rows) == len(pairs), "Incomplete previous results.")
        return rows, packet
