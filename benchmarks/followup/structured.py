"""Audit G's neutral metadata offline or restore its pinned first-parent trees.

Only --download contacts GitHub. Only reports() or --reports opens ordinary
report text. This module does not read any private outcome evidence.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tarfile
import tempfile
import zlib

from benchmarks.repository.sampling import verify as sampling
from benchmarks.repository.sampling.verify import require

from . import inputs, precise

SAMPLING = inputs.HERE / "structured"
PINS = {
    "manifest.json": "1ac4918f911bed6666d3a1193f78571f730a91ab08c35a1f3e034070cca8705b",
    "bases.json": "6be96cb417c94dcb5271ed8f2c707bb37dc027f64716281f3ea0ad302fdf1f1f",
    "freeze.json": "aa6a4957fa2a0439412a71c7162696e3829d0022ebbe673fb57a5eea1c5011b0",
    "precommit.json": "c5303851e35992d081d31a5aeb8becbda1dd170279f81697262c7b2d054a84c4",
}
RUNTIME = "4f21a04c2b7f7d58745650c5b256c1d0f79fca8d8741c5548dbd9240ca018b77"
TARGET = 24
SELECTED = 16
QUOTA = 2
WINDOW = 100


def _pinned(name):
    require(name in PINS, "Unknown G sampling artifact.")
    data = inputs._read_file(SAMPLING / name, inputs.MAX_REPORTS)
    require(sha256(data).hexdigest() == PINS[name], "Changed group G sampling artifact.")
    return json.loads(data)


def _exclusions(plan):
    """Add F to the verified archive, replication and A through E exclusions."""
    prior = precise._pinned("precommit.json")
    require(
        all(plan[key] == prior[key] for key in ("prior", "sampling", "oracle"))
        and plan["precise"] == {
            name: precise.PINS[name] for name in ("manifest.json", "precommit.json", "freeze.json")
        },
        "Prior sampling pins differ.",
    )
    identities, hashes, ids = precise._exclusions(prior)
    manifest = precise._pinned("manifest.json")
    freeze = precise._pinned("freeze.json")
    require(
        prior["sealed_at"] < manifest["selected_at"] < freeze["sealed_at"] < plan["sealed_at"],
        "Previous study chronology differs.",
    )
    ids.update(r["repository_id"] for r in manifest["repositories"])
    for row in manifest["rows"]:
        identities.add((row["repo"], row["number"]))
        hashes.add(row["sha256"])
    pool = {
        "identities": sorted(identities),
        "fingerprints": sorted(hashes),
        "previous_repository_ids": sorted(ids),
    }
    require(
        plan["prior_exclusions"]
        == {name: len(values) for name, values in pool.items()} | {"sha256": sampling.digest(pool)},
        "Prior exclusion pool differs.",
    )
    return identities, hashes, ids


def _order(candidates, repos, prior_ids):
    """G allows prior projects but requires a distinct window for each candidate."""
    require(
        len(candidates) == len(repos) == len({r["repo"] for r in repos}) == 36
        and [name.lower() for name in candidates] == [r["repo"] for r in repos]
        and len({r["repository_id"] for r in repos}) == len(repos)
        and sum(r["repository_id"] in prior_ids for r in repos) == 30
        and sum(r["selected"] for r in repos if r["repository_id"] in prior_ids) == 10
        and sum(r["returned"] for r in repos) == 3384
        and sum(r["screened"] for r in repos) == 3107
        and all(r["screened"] > 0 for r in repos)
        and sum(r["selected"] > 0 for r in repos) == 10,
        "G candidate order or screening counts differ.",
    )
    order = []
    for r in repos:
        n, seen, returned = r["selected"], r["screened"], r["returned"]
        remaining = TARGET - len(order)
        require(
            type(r["repository_id"]) is int and r["repository_id"] > 0
            and r["repo"] == r["canonical"].lower()
            and re.fullmatch(sampling.SLUG, r["repo"])
            and 0 <= n <= min(QUOTA, remaining)
            and n + r["shortfall"] == QUOTA
            and r["withheld"] == 0
            and n <= seen <= returned <= WINDOW
            and (seen == 0 if remaining == 0 else n == min(QUOTA, remaining) or seen == returned),
            "Invalid repository, quota or stopping position.",
        )
        order.extend([r["canonical"]] * n)
    return order


def rows() -> list[dict]:
    """Return G01 through G16 with verified metadata and first parents."""
    manifest, bases = _pinned("manifest.json"), _pinned("bases.json")
    plan, freeze = _pinned("precommit.json"), _pinned("freeze.json")
    pins = freeze["sha256"]
    for name in ("protocol.md", "repositories.json", "method.md", "preregister.py", "audit.py"):
        data = inputs._read_file(SAMPLING / name, inputs.MAX_REPORTS)
        require(sha256(data).hexdigest() == pins[name], "Changed G method.")
        if name in ("protocol.md", "repositories.json", "preregister.py"):
            require(plan["plan"][name] == pins[name], "Changed G precommit.")
        if name == "repositories.json":
            candidates = json.loads(data)
    require(
        all(PINS[name] == pins[name] for name in ("manifest.json", "bases.json", "precommit.json"))
        and pins["private/runtime.json"] == RUNTIME
        and manifest["schema"] == 1
        and manifest["group"] == "G"
        and manifest["cutoff"] == sampling.CUTOFF
        and manifest["cutoff_inclusive"] is False
        and sampling.utc(sampling.CUTOFF)
        < sampling.utc(plan["sealed_at"])
        < sampling.utc(manifest["selected_at"])
        < sampling.utc(freeze["sealed_at"]),
        "Sampling chronology or freeze differs.",
    )
    identities, hashes, ids = _exclusions(plan)
    order = _order(candidates, manifest["repositories"], ids)
    entries = manifest["rows"]
    require(
        len(entries) == len(bases) == len(order) == manifest["selected"] == SELECTED
        and manifest["target"] == TARGET
        and manifest["shortfall"] == TARGET - SELECTED
        and manifest["withheld"] == 0
        and manifest["unit"] == "linked_issue_with_literal_input_and_exact_transformation_expectation"
        and manifest["source_sort_key"] == "pull_request"
        and manifest["quota_per_repository"] == QUOTA
        and manifest["page_size"] == manifest["max_pull_requests_per_repository"] == WINDOW
        and manifest["sort"] == "merged desc, number desc"
        and manifest["earliest_issue"] == min(row["created_at"] for row in entries)
        and manifest["latest_issue"] == max(row["created_at"] for row in entries),
        "Changed G sample size or window.",
    )
    result = []
    for i, (canonical, row, base) in enumerate(zip(order, entries, bases, strict=True), 1):
        key = row["repo"], row["number"]
        require(
            set(row) == sampling.FIELDS
            and set(base) == {"repo", "number", "base"}
            and key == (base["repo"], base["number"])
            and re.fullmatch("[0-9a-f]{40}", base["base"])
            and canonical.lower() == row["repo"]
            and type(row["number"]) is int
            and row["number"] > 0
            and row["url"] == f"https://github.com/{canonical}/issues/{row['number']}"
            and sampling.utc(row["created_at"]) < sampling.utc(sampling.CUTOFF)
            and re.fullmatch("[0-9a-f]{64}", row["sha256"])
            and row["skip"] is False,
            "Changed issue order or first parent.",
        )
        require(key not in identities and row["sha256"] not in hashes, "Duplicate issue or fingerprint.")
        identities.add(key)
        hashes.add(row["sha256"])
        result.append({"case": f"G{i:02d}", **row, "base": base["base"]})
    return result


def reports(root: Path, alt: Path | None = None) -> dict[str, dict]:
    """Verify a sealed runtime packet or a supplied JSON array of the same reports."""
    entries = rows()
    path = Path(alt) if alt is not None else Path(root) / "structured/private/runtime.json"
    data = inputs._read_file(path, inputs.MAX_REPORTS)
    if alt is None:
        require(sha256(data).hexdigest() == RUNTIME, "Runtime packet changed.")
    raw = json.loads(data)
    sampling.compare(entries, raw)
    by_id = {}
    for item in raw:
        repo = sampling.URL.fullmatch(item["html_url"])[1] if "html_url" in item else item["repo"]
        by_id[repo.lower(), item["number"]] = {"title": item["title"], "body": item["body"] or ""}
    return {row["case"]: by_id[row["repo"], row["number"]] for row in entries}


def location(root: Path, repo: str, sha: str) -> Path:
    """Use GitHub's case-preserving archive root for a selected project."""
    allowed = {entry["repo"] for entry in _pinned("bases.json")}
    require(
        isinstance(repo, str)
        and repo in allowed
        and re.fullmatch(sampling.SLUG, repo)
        and isinstance(sha, str)
        and re.fullmatch("[0-9a-f]{40}", sha),
        "Expected a group G repository and commit.",
    )
    entry = next(r for r in _pinned("manifest.json")["repositories"] if r["repo"] == repo)
    return Path(root) / "trees" / sha / entry["canonical"].split("/")[1]


def download(root: Path, repo: str, sha: str, *, merge_pin: tuple[str, str] | None = None) -> Path:
    """Use the same inert archive staging and verified cache as F.

    Only a caller that has independently verified the later merge lock can
    provide a merge pin. The command-line interface admits first parents only.
    """
    target = location(root, repo, sha)
    allowed = {(item["repo"], item["base"]) for item in _pinned("bases.json")}
    require(
        (merge_pin is None and (repo, sha) in allowed)
        or (type(merge_pin) is tuple and merge_pin == (repo, sha)),
        "Expected a group G first parent or a verified merge.",
    )
    trees = target.parent.parent
    require(not Path(root).is_symlink() and not trees.is_symlink(), "Unsafe workspace.")
    trees.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not target.parent.is_symlink(), "Unsafe staging directory.")
    if target.parent.exists():
        inputs._check_cache(target)
        return target
    with tempfile.TemporaryDirectory(dir=trees) as temp:
        folder = Path(temp) / sha
        folder.mkdir(mode=0o700)
        inputs._stage(f"https://codeload.github.com/{repo}/tar.gz/{sha}", folder / target.name, sha)
        folder.rename(target.parent)
    return target


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", type=Path, default=inputs.HERE.parents[1] / ".work/flagship")
    parser.add_argument("--download", action="store_true", help="GET pinned public first-parent archives")
    parser.add_argument("--reports", type=Path, help="Verify an offline JSON array of the same reports")
    args = parser.parse_args()
    entries = rows()
    pairs = dict.fromkeys((row["repo"], row["base"]) for row in entries)
    print("Verified", len(entries), "issues and", len(pairs), "first parents.", flush=True)
    if args.reports:
        print("Verified", len(reports(args.workspace, args.reports)), "ordinary reports.", flush=True)
    if args.download:
        for i, (repo, sha) in enumerate(pairs, 1):
            try:
                download(args.workspace, repo, sha)
            except (OSError, EOFError, HTTPException, ValueError, tarfile.TarError, zlib.error) as exc:
                parser.error(f"First-parent archive {i} failed verification ({type(exc).__name__}).")
            print(f"Verified {i}/{len(pairs)} trees.", flush=True)


if __name__ == "__main__":
    main()
