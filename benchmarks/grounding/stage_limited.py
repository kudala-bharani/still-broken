"""Record source-limit misses without changing the frozen study or its caps.

The original stage stops the batch if any one archive is oversized. This
adapter uses that exact downloader and pre-fills a source_error for every
arm on an unavailable first parent. No dummy checkout enters planning.
The all-zero digest is a public missing-snapshot marker, never an index.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from benchmarks.followup import archives
from . import measurement, next_trial
from .study import write, load, validate

ABSENT = "0" * 64
LIMITS = {"Unsupported Python tree.": "python_tree", "Archive exceeds size limit.": "archive_size"}


def _unavailable(reason):
    return dict(archive=None, snapshot=ABSENT, files=0, stats=dict(truncated=True), unavailable=reason)


def _stage(trial, row, later):
    key, repo = row["case"], row["repo"]
    sha = later[key]["merge"] if later else row["base"]
    try:
        path = archives.download(trial, trial.out, repo, sha, merge_pin=(repo, sha) if later else None)
    except ValueError as error:
        if str(error) not in LIMITS:
            raise
        # Never suppress a decision or erase a valid first parent if a
        # comparison alone exceeds the limit. Stop for a separate diagnosis.
        if later and not load(trial.out / "base-index.json")[key].get("unavailable"):
            raise
        result = _unavailable(LIMITS[str(error)])
    else:
        result = trial.staged(path)
    print(key, result.get("unavailable", "staged"), flush=True)
    return key, result


def stage(trial, *, later=None, workers=2):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = dict(pool.map(lambda row: _stage(trial, row, later), trial.rows))
    write(trial.out / ("target-index.json" if later else "base-index.json"), records)
    if not later:
        for key, info in records.items():
            if reason := info.get("unavailable"):
                for arm in next_trial.ARMS:
                    # Same sealed decision shape as study.predict on source errors.
                    write(
                        trial.decision(key, arm),
                        dict(
                            case=key,
                            arm=arm,
                            ms=0,
                            status="source_error",
                            issue=reason,
                            trace=None,
                            usage={},
                            plan=None,
                        ),
                    )
    return records


def verify(folder, group):
    next_trial.audit(folder, group)
    cases = load(folder / "cases.json")
    rows = load(folder / "records.json")
    for case in cases:
        key = case["case"]
        absent = case["before_digest"] == ABSENT
        validate(case["after_digest"] != ABSENT or absent, "Missing comparison for a staged parent.")
        if absent:
            validate(case["partial"][0], "Missing parent must be marked partial.")
        for r in rows:
            if r["case"] == key:
                validate((r["status"] == "source_error") == absent, "Incorrect source error.")
                if absent:
                    validate(r["proposal"] is None and r["turns"] == r["ms"] == 0, "Unexpected decision.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("base", "target", "audit"))
    p.add_argument("--group", choices=("I", "J"), required=True)
    p.add_argument("--sample", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--lock", type=Path)
    p.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=2)
    a = p.parse_args()
    if a.action == "audit":
        verify(a.out, a.group)
        print("Source-limit accounting verified.")
        return
    if not a.sample or not a.lock:
        p.error("Supply --sample and --lock.")
    trial = next_trial.Study(a.group, a.sample, a.out, a.lock)
    refs = measurement.references(trial) if a.action == "target" else None
    stage(trial, later=refs, workers=a.workers)


if __name__ == "__main__":
    main()
