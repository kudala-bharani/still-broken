"""Recover exact D, E, F or G inputs in an independent local folder.

Public GitHub reads require the explicit --fetch-reports or --download flag.
Only ordinary report text with a matching frozen fingerprint may enter the run.
Later revisions are staged separately, after prediction.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import tarfile
import time

from benchmarks.repository import restore, trial

from . import archives, inputs, final as predict


def recover(root, group, supplied=None, online=False):
    loader = predict.provider(group)
    rows = loader.rows()
    folder = predict.directory(root, group)
    output = folder / "reports.json"
    if supplied is None and output.exists():
        return len(loader.reports(root, output))
    if supplied is not None:
        by_case = loader.reports(root, supplied)
    else:
        trial.require(online, "Supply --reports or --fetch-reports.")
        by_case = {}
    reports = []
    for row in rows:
        key = row["case"]
        cache = folder / "downloads" / (key + ".json")
        try:
            if supplied is not None:
                info = {k: row[k] for k in ("repo", "number", "created_at")}
                raw = {**info, **by_case[key]}
                entry = restore.project(row, raw)
            elif cache.exists():
                entry = restore.project(row, json.loads(inputs._read_file(cache, inputs.MAX_REPORTS)))
            else:
                entry = restore.project(row, restore.fetch(row))
                trial.save(cache, entry)
                time.sleep(1)
        except (TypeError, KeyError, ValueError, OSError, RecursionError, AttributeError) as exc:
            raise ValueError(
                f"{key} unavailable or edited. Check access and limits, or supply a verified original copy."
            ) from exc
        reports.append(entry)
    if output.exists():
        trial.require(
            json.loads(inputs._read_file(output, inputs.MAX_REPORTS)) == reports,
            "Prior inputs differ. Use a fresh folder.",
        )
    else:
        trial.save(output, reports)
    return len(loader.reports(root, output))


def sources(root, group, online=False):
    lock = predict.verify(group)
    loader = predict.provider(group)
    seen = set()
    for row in lock["rows"]:
        pin = row["repo"], row["base"]
        if pin not in seen:
            if online:
                archives.download(loader, root, *pin)
            predict.tree(root, lock, row)
            seen.add(pin)
    return len(seen)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("group", choices=predict.STUDIES)
    parser.add_argument("--workspace", required=True, type=Path)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--reports", type=Path, help="Verified private issue array")
    flags.add_argument("--fetch-reports", action="store_true", help="GET normal issue title and body")
    parser.add_argument("--download", action="store_true", help="GET pinned first-parent archives")
    args = parser.parse_args()
    try:
        predict.verify(args.group)
        count = recover(args.workspace, args.group, args.reports, args.fetch_reports)
        print("Verified", count, "reports.", flush=True)
        print("Verified", sources(args.workspace, args.group, args.download), "first parents.")
    except (
        OSError,
        EOFError,
        tarfile.TarError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        AttributeError,
    ) as exc:
        if type(exc) is ValueError and "unavailable or edited" in str(exc):
            parser.error(str(exc))
        parser.error(
            "Could not verify the selected reports and Python snapshots. Check the inputs and workspace."
        )


if __name__ == "__main__":
    main()
