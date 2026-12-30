"""Re-fetch fixed public IDs and accept only the exact original normalized text.

No comments, linked content, credentials, write calls or executable input. The
search pages are a way to batch reads. They never redefine the sample.
"""

from __future__ import annotations

from collections import defaultdict
from http.client import HTTPException
from time import sleep
from urllib.parse import urlencode

from stillbroken.intake import PUBLIC_PATH, REPOSITORIES

from . import field

MAX_SEARCH = 36
MAX_INDIVIDUAL = 48


def identity(row: dict) -> tuple[str, int]:
    repo = row["repo"].lower()
    number = row["number"]
    if type(number) is not int or not PUBLIC_PATH.fullmatch(f"/{repo}/issues/{number}"):
        raise ValueError("Bad issue identity.")
    return repo, number


def _read(path: str) -> dict:
    for attempt in range(3):
        try:
            data, metadata = field._get(path)
        except (OSError, HTTPException):
            if attempt == 2:
                raise
            sleep(2**attempt)
            continue
        if metadata["status"] == 200:
            return data
        if metadata["status"] not in {403, 429, 500, 502, 503, 504} or attempt == 2:
            raise ValueError(f"HTTP {metadata['status']} reading {path}. Original results unchanged.")
        if metadata["remaining"] == "0" and not path.startswith("/search/"):
            raise ValueError("GitHub read allowance exhausted. Retry after the quota resets.")
        sleep(63 if metadata["status"] in {403, 429} else 2**attempt)
    raise ValueError("Public read failed.")


def _page(repo: str, cutoff: str) -> list[dict]:
    query = urlencode(
        dict(q=f"repo:{repo} is:issue created:<={cutoff}", sort="created", order="desc", per_page=100)
    )
    return _read("/search/issues?" + query).get("items", [])


def fetch(rows: list[dict]) -> dict:
    """Return a report map only when every ID, timestamp and hash agrees."""
    entries = {identity(r): r for r in rows}
    if len(entries) != len(rows):
        raise ValueError("Repeated issue in sample.")
    found = {}
    errors = []

    def accept(key, item):
        row = entries[key]
        repo, n = key
        target = f"https://github.com/{repo}/issues/{n}"
        if (
            item.get("html_url", "").lower() != target
            or item.get("number") != n
            or "pull_request" in item
            or item.get("created_at") != row["created_at"]
        ):
            raise ValueError(f"Identity changed at {target}. Original results unchanged.")
        normalized = field._normalized(item)
        if not normalized or field.sha(normalized) != row["sha256"]:
            errors.append(target)
        found[key] = dict(repo=row["repo"], title=item["title"], body=item.get("body") or "")

    remaining = defaultdict(set)
    for key in entries:
        if key[0] in REPOSITORIES:
            remaining[key[0]].add(key)
    pages = 0
    for repo, missing in remaining.items():
        while len(missing) >= 3:
            cutoff = max(entries[key]["created_at"] for key in missing)
            pages += 1
            if pages > MAX_SEARCH:
                raise ValueError("Reached the limit on batch lookups.")
            before = len(missing)
            for item in _page(repo, cutoff):
                key = (repo, item.get("number"))
                if key in missing:
                    accept(key, item)
                    missing.remove(key)
            if len(missing) == before:
                # Skip a deleted record and let the direct read diagnose it.
                missing.difference_update({k for k in missing if entries[k]["created_at"] == cutoff})
    direct = sorted(entries.keys() - found.keys())
    if len(direct) > MAX_INDIVIDUAL:
        raise ValueError("Too many missing records for individual lookups.")
    for repo, n in direct:
        accept((repo, n), _read(f"/repos/{repo}/issues/{n}"))
    if errors:
        raise ValueError(
            f"Input changed for {len(errors)} issue(s), including {errors[0]}. No score computed."
        )
    return found
