"""Recover the public evaluation inputs in a fresh private workspace.

Without a network flag this only validates local data. Fetches use public GitHub
endpoints with no credentials. The original issue text may no longer be online.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time
from urllib import request

from . import snapshots, trial
from .sampling import verify as sampling

MAX_BYTES = 2 * 1024 * 1024


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Unexpected GitHub API redirect.")


def fetch(info):
    # The origin, path and number come exclusively from the verified manifest.
    url = "https://api.github.com/repos/" + info["url"].removeprefix("https://github.com/")
    req = request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Still-Broken-public-replication"},
    )
    with request.build_opener(NoRedirect).open(req, timeout=30) as res:
        data = res.read(MAX_BYTES + 1)
        trial.require(res.url == url and len(data) <= MAX_BYTES, "Invalid issue response.")
    return json.loads(data)


def project(info, raw):
    """Accept the original five fields or GitHub responses. Drop all other data."""
    sampling.compare([info], [raw])
    trial.require(not info["skip"], "Do not save withheld content.")
    return {
        "repo": info["repo"],
        "number": info["number"],
        "created_at": info["created_at"],
        "title": raw["title"],
        "body": raw["body"] or "",
    }


def recover(root, supplied=None, online=False):
    items = trial.metadata()
    out = root / "reports.json"
    if supplied is None and out.exists():
        return len(trial.load_reports(root, out))
    if supplied is not None:
        raw = trial.get(supplied)
        sampling.compare([item for _, item in items], raw)
        by_id = {}
        for item in raw:
            slug = sampling.URL.fullmatch(item["html_url"])[1] if "html_url" in item else item["repo"]
            by_id[slug.lower(), item["number"]] = item
    else:
        trial.require(online, "Supply --reports or --fetch-reports to prepare the report array.")
    reports = []
    for key, info in items:
        if info["skip"]:
            continue
        cache = root / "downloads" / (key + ".json")
        try:
            if supplied is not None:
                entry = project(info, by_id[info["repo"], info["number"]])
            elif cache.exists():
                entry = project(info, trial.get(cache))
            else:
                entry = project(info, fetch(info))
                trial.save(cache, entry)
                time.sleep(1)
        except (TypeError, KeyError, ValueError, OSError, RecursionError) as exc:
            raise ValueError(
                f"{key} unavailable or edited. Check GitHub access and limits, or supply original reports. Validated downloads are reusable."
            ) from exc
        reports.append(entry)
    if out.exists():
        trial.require(trial.get(out) == reports, "Existing private inputs differ. Use a new folder.")
    else:
        trial.save(out, reports)
    return len(trial.load_reports(root, out))


def sources(root, merges=False, online=False):
    lock = trial.verify()
    if merges:
        from .measure import link_index, merged

        trial.check_results(root)
        entries = link_index()
        for info in entries.values():
            if online:
                snapshots.download(root / "trees", info["repo"], info["merge"])
            merged(root, info)
        return len(entries)
    seen = set()
    for row in lock["rows"]:
        sha = row["revision"]
        if sha not in seen:
            if online:
                snapshots.download(root / "trees", lock["trees"][sha]["repo"], sha)
            trial.open_tree(root, lock, row)
            seen.add(sha)
    return len(seen)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", required=True, type=Path)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--reports", type=Path, help="Original private GitHub issue array")
    flags.add_argument(
        "--fetch-reports", action="store_true", help="GET public issue bodies, resumable on rate limits"
    )
    flags.add_argument(
        "--merges", action="store_true", help="Prepare after-snapshots only, once predictions are sealed"
    )
    parser.add_argument("--download", action="store_true", help="GET missing public source archives")
    args = parser.parse_args()
    root = args.workspace
    try:
        trial.verify()
        if not args.merges:
            print(
                "Verified local report count", recover(root, args.reports, args.fetch_reports), flush=True
            )
        print("Validated snapshot count", sources(root, args.merges, args.download))
    except (OSError, ValueError, TypeError, KeyError, RecursionError, AttributeError) as exc:
        if type(exc) is ValueError and "unavailable or edited" in str(exc):
            parser.error(str(exc))
        parser.error(
            "Input recovery failed. Check the frozen files, private reports, and local source archives. Use a fresh private workspace for a new experiment."
        )


if __name__ == "__main__":
    main()
