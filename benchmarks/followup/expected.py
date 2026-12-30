"""Verify E and optionally download its public, pinned Python archives.

This sample permits repositories from previous samples. Each individual issue
and its text fingerprint must be new. Run without arguments to verify metadata
alone. The runtime reader returns only the ordinary issue title and body.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile

from benchmarks.repository.sampling import verify as sampling
from benchmarks.repository.sampling.verify import require

from . import inputs

SAMPLING = inputs.HERE / "oracle"
PINS = {
    "manifest.json": "6156d90834a7415d445d60a216b6f7fd89e5d7ec34508684377bb060d9428c34",
    "bases.json": "0fe3e3103e496bd42afec2066ea02407da07424afcae51f4068fe085aaa1604b",
    "freeze.json": "65414a0da1b58cb4638e0d57bda04551a89e952e0761b485e5e9c066fc770cfb",
    "precommit.json": "100f3c8b0dc6d17f79a99d78bd536d653ea8fb9c63823a2be07d50e42bc9f847",
}
RUNTIME = "2028b0673f679b5607ed3ed461f73c060cf2e2d98732eb4efa9b0f6e85d36bf3"


def _pinned(name):
    data = (SAMPLING / name).read_bytes()
    require(sha256(data).hexdigest() == PINS[name], "Changed group E sampling artifact.")
    return json.loads(data)


def _exclusions(plan):
    first = inputs._pinned("precommit.json")
    require(
        first["prior"] == plan["prior"] and all(inputs.PINS[k] == v for k, v in plan["transfer"].items()),
        "Previous sample pins differ.",
    )
    identities, hashes, repos = inputs._exclusions(first)
    for row in inputs.rows():
        identities.add((row["repo"], row["number"]))
        hashes.add(row["sha256"])
    repos.update(r["repository_id"] for r in inputs._pinned("manifest.json")["repositories"])
    require(
        plan["prior_exclusions"]
        == {
            "identities": len(identities),
            "fingerprints": len(hashes),
            "previous_repository_ids": len(repos),
            "sha256": sampling.digest([sorted(identities), sorted(hashes), sorted(repos)]),
        },
        "Prior exclusion totals differ.",
    )
    return identities, hashes


def rows() -> list[dict]:
    manifest, bases = _pinned("manifest.json"), _pinned("bases.json")
    plan, freeze = _pinned("precommit.json"), _pinned("freeze.json")
    pins = freeze["sha256"]
    for name in ("protocol.md", "repositories.json", "method.md"):
        require(sha256((SAMPLING / name).read_bytes()).hexdigest() == pins[name], "Changed method.")
        if name != "method.md":
            require(plan["plan"][name] == pins[name], "Sampling plan differs.")
    require(
        all(PINS[name] == pins[name] for name in ("manifest.json", "bases.json", "precommit.json"))
        and pins["private/runtime.json"] == RUNTIME
        and manifest["group"] == "E"
        and manifest["cutoff"] == sampling.CUTOFF
        and not manifest["cutoff_inclusive"]
        and sampling.CUTOFF
        < inputs._pinned("freeze.json")["sealed_at"]
        < plan["sealed_at"]
        < manifest["selected_at"]
        < freeze["sealed_at"],
        "Sampling chronology or freeze differs.",
    )
    candidates = json.loads((SAMPLING / "repositories.json").read_bytes())
    repos = manifest["repositories"]
    require(
        [repo.lower() for repo in candidates] == [r["repo"] for r in repos]
        and len({r["repository_id"] for r in repos}) == len(repos) == 16
        and sum(r["screened"] for r in repos) == 1417
        and sum(r["selected"] > 0 for r in repos) == 9
        and sum(r["shortfall"] for r in repos) == manifest["shortfall"] == 28
        and manifest["target"] == 48
        and manifest["withheld"] == 0,
        "Unexpected repository order or counts.",
    )
    identities, hashes = _exclusions(plan)
    order = []
    for entry in repos:
        count = entry["selected"]
        require(
            entry["repo"] == entry["canonical"].lower()
            and 0 <= count <= 3
            and count + entry["shortfall"] == 3
            and count <= entry["screened"] <= entry["returned"] == 100
            and (count == 3 or entry["screened"] == 100),
            "Changed repository quota.",
        )
        order.extend([entry["canonical"]] * count)
    require(
        len(order) == len(manifest["rows"]) == manifest["selected"] == len(bases) == 20, "Changed E count."
    )
    result = []
    for i, (canonical, row, base) in enumerate(zip(order, manifest["rows"], bases, strict=True), 1):
        key = row["repo"], row["number"]
        require(
            set(row) == sampling.FIELDS
            and key == (base["repo"], base["number"])
            and re.fullmatch("[0-9a-f]{40}", base["base"])
            and canonical.lower() == row["repo"]
            and row["url"] == f"https://github.com/{canonical}/issues/{row['number']}"
            and sampling.utc(row["created_at"]) < sampling.utc(sampling.CUTOFF)
            and row["skip"] is False,
            "Issue order or first parent differs.",
        )
        require(key not in identities and row["sha256"] not in hashes, "Duplicate issue or fingerprint.")
        identities.add(key)
        hashes.add(row["sha256"])
        result.append({"case": f"E{i:02d}", **row, "base": base["base"]})
    return result


def reports(root: Path, alt: Path | None = None) -> dict[str, dict]:
    expected = rows()
    path = Path(alt) if alt is not None else Path(root) / "oracle/private/runtime.json"
    data = inputs._read_file(path, inputs.MAX_REPORTS)
    if alt is None:
        require(sha256(data).hexdigest() == RUNTIME, "Runtime packet changed.")
    raw = json.loads(data)
    sampling.compare(expected, raw)
    by_id = {}
    for item in raw:
        repo = sampling.URL.fullmatch(item["html_url"])[1] if "html_url" in item else item["repo"]
        by_id[repo.lower(), item["number"]] = {"title": item["title"], "body": item["body"] or ""}
    return {row["case"]: by_id[row["repo"], row["number"]] for row in expected}


def location(root: Path, repo: str, sha: str) -> Path:
    allowed = {entry["repo"] for entry in _pinned("bases.json")}
    require(
        isinstance(repo, str)
        and repo in allowed
        and re.fullmatch(sampling.SLUG, repo)
        and isinstance(sha, str)
        and re.fullmatch("[0-9a-f]{40}", sha),
        "Expected a group E repository and commit.",
    )
    # GitHub emits the canonical repository name in the archive root, including case.
    entry = next(r for r in _pinned("manifest.json")["repositories"] if r["repo"] == repo)
    return Path(root) / "trees" / sha / entry["canonical"].split("/")[1]


def download(root: Path, repo: str, sha: str, *, merge_pin: tuple[str, str] | None = None) -> Path:
    """Reuse group D's bounded inert extraction for E's approved revisions."""
    target = location(root, repo, sha)
    allowed = {(item["repo"], item["base"]) for item in _pinned("bases.json")}
    require(
        (merge_pin is None and (repo, sha) in allowed)
        or (type(merge_pin) is tuple and merge_pin == (repo, sha)),
        "Expected a group E first parent or a verified merge.",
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
    parser.add_argument("--download", action="store_true", help="GET public first-parent archives")
    args = parser.parse_args()
    expected = rows()
    pairs = dict.fromkeys((row["repo"], row["base"]) for row in expected)
    print("Verified", len(expected), "issues and", len(pairs), "first parents.", flush=True)
    if args.download:
        for i, (repo, sha) in enumerate(pairs, 1):
            download(args.workspace, repo, sha)
            print(f"Verified {i}/{len(pairs)} trees.", flush=True)


if __name__ == "__main__":
    main()
