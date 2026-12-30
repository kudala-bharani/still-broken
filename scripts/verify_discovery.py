"""Audit or rerun standard unittest discovery on the exact exported regression files."""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from benchmarks.repository.trial import require  # noqa: E402
from scripts import replay_prediction, verified_drafts  # noqa: E402
from workbench import isolate  # noqa: E402

HERE = ROOT / "benchmarks/grounding/drafts"
RECORDS = HERE / "discovery.json"
SHA256 = "bb3dd2a6359be7539c0c08dca193e9e575b0171918df8441f2eb34d5def9d07b"
WORKER = Path(__file__).with_name("discovery_worker.py")
MODULE = "stillbroken_discovery"
INVALID = "The discovery record or its inputs changed."
UNAVAILABLE = "No verified isolated runner is available."


def _before(receipt):
    before = receipt["snapshots"][0]["outcome"]
    if receipt["expected"]["status"] == "ok" and before["status"] == "exception":
        if before["exception"] != "AssertionError":
            return "error " + before["exception"]
    return "failure AssertionError"


def expected(item, backend):
    test = item["test"]
    return {
        "case": item["case"],
        "filename": test["filename"],
        "test_sha256": test["sha256"],
        "receipt_sha256": item["receipt"]["sha256"],
        "backend": backend,
        "before": _before(item["receipt"]),
        "after": "pass",
    }


def _run(snapshot, test, backend):
    reserved = {
        MODULE,
        MODULE + ".py",
        "exported_checks",
        "exported_checks.py",
        test["filename"],
        test["filename"][:-3],
    }
    require(
        not {k.split("/")[0].casefold() for k in snapshot.files}.intersection(reserved),
        "Reserved discovery path already present.",
    )
    require(
        re.fullmatch(r"test_regression_[a-f0-9]{12}\.py", test["filename"])
        and sha256(test["source"].encode()).hexdigest() == test["sha256"]
        and test["filename"] == "test_regression_" + test["sha256"][:12] + ".py",
        INVALID,
    )
    files = {
        **snapshot.files,
        MODULE + ".py": WORKER.read_bytes(),
        "exported_checks/" + test["filename"]: test["source"].encode(),
    }
    spec = {"module": MODULE, "function": "discover", "args": [test["filename"]], "kwargs": {}}
    result = isolate.run(files, spec, backend=backend)
    require(
        result.get("status") == "ok" and result["backend"] == backend, "Isolated discovery did not finish."
    )
    # Never surface arbitrary worker text or stack traces.
    value = result.get("value")
    require(
        type(value) is str and re.fullmatch(r"pass|(?:failure|error) [a-zA-Z][a-zA-Z0-9_]{0,79}", value),
        "The export did not produce exactly one ordinary unittest result.",
    )
    return value


def measure(key, item, backend):
    project = replay_prediction.load(key)
    test = project.replay["draft"]["test"]
    require(test == item["test"] and project.target is not None, INVALID)
    row = expected(item, backend)
    before = _run(project.base, test, backend)
    after = _run(project.target, test, backend)
    require((before, after) == (row["before"], row["after"]), f"{key} differed from the recorded test.")
    return {**row, "before": before, "after": after}


def document(rows):
    return {
        "schema": "still-broken.discovery/1",
        "worker_sha256": sha256(WORKER.read_bytes()).hexdigest(),
        "python": sys.version.split()[0],
        "records": rows,
    }


def audit(entries):
    require(RECORDS.is_file() and not RECORDS.is_symlink(), INVALID)
    data = RECORDS.read_bytes()
    require(sha256(data).hexdigest() == SHA256, INVALID)
    actual = json.loads(data)
    want = document([expected(item, "macos") for item in entries.values()])
    want["python"] = "3.12.14"
    require(actual == want, INVALID)
    return actual


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--run", metavar="CASE", help="Execute one case, or ALL, using only cached snapshots."
    )
    parser.add_argument("--backend", choices=("auto", "macos", "docker", "podman"), default="auto")
    parser.add_argument(
        "--json", action="store_true", help="Emit per-file outcomes including exception classes"
    )
    args = parser.parse_args(argv)
    try:
        entries = verified_drafts.entries()
        if args.run is None:
            report = audit(entries)
        else:
            keys = entries if args.run.upper() == "ALL" else [args.run.upper()]
            require(
                all(k in entries for k in keys), "Choose a verified case from replay_prediction.py --list."
            )
            runner = isolate.available(backend=args.backend)
            require(runner["available"], UNAVAILABLE)
            report = document([measure(k, entries[k], runner["backend"]) for k in keys])
        if args.json:
            print(json.dumps(report, indent=2, allow_nan=False))
        else:
            rows = report["records"]
            types = Counter(r["before"].split()[0] for r in rows)
            label = "Reran" if args.run else "Checked saved results for"
            print(
                f"{label} {len(rows)} unittest files. Before the fix, {types['failure']} assertion failures and {types['error']} matching errors. After the fix, {len(rows)} passed."
            )
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(
            str(exc) if type(exc) is ValueError else "Discovery inputs or runner unavailable.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
