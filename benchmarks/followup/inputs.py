"""Verify group D offline. Only --download requests the pinned first-parent trees.

The command never opens a held-out report. Only reports() reads the separate
runtime array, verifies its fingerprints and returns plain title and body text.
"""

from __future__ import annotations

import argparse
from collections import Counter
import gzip
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import stat
import tarfile
import tempfile
from urllib import request
import zlib

from benchmarks.repository import snapshots
from benchmarks.repository.sampling import verify as sampling
from benchmarks.repository.sampling.verify import require
from workbench import index


HERE = Path(__file__).resolve().parent
SAMPLING = HERE / "sampling"
PINS = {
    "manifest.json": "ce8715272f72219cf9bba150e0230887d92ebecf842eecadf4159023f7d9910c",
    "bases.json": "871367ba5c65bc3d930192ca0c90f4cca840d63c7d43c0ea78c48be690e223bc",
    "freeze.json": "865fc576ab6b73888dfe606ba0d0ec460bc2f1ded5d006247e1db3099c25d2eb",
    "precommit.json": "267d294203478c8b97fa7c4ac4605f9cafa6268d1e848f3b6219744c2e2f57f7",
}
RUNTIME = "8089b00373c8e58742e029179845c4d21a04589fc1d0cfb7edf05ebeddf08438"
MAX_DOWNLOAD = 2 * snapshots.LIMIT
MAX_EXPANDED = 8 * snapshots.LIMIT
MAX_REPORTS = 16_000_000


def _pinned(name):
    data = (SAMPLING / name).read_bytes()
    require(sha256(data).hexdigest() == PINS[name], "Changed group D sampling artifact.")
    return json.loads(data)


def _exclusions(plan):
    """Rebuild the archived union and all public A/B/C additions."""
    for name, digest in plan["prior"].items():
        require(sha256((sampling.HERE / name).read_bytes()).hexdigest() == digest, "Prior pin differs.")
    groups = sampling.verify()
    require(groups["C"]["selected_at"] < plan["sealed_at"], "Prior sample chronology differs.")
    prior = sampling.read("prior.json")
    identities, hashes = sampling.prior(prior)
    hashes.update(prior["replication"]["additional_report_sha256"])
    repos = set()
    for group in groups.values():
        repos.update(item["repository_id"] for item in group["repositories"])
        for item in group["rows"]:
            identities.add((item["repo"], item["number"]))
            hashes.add(item["sha256"])
    expected = plan["prior_exclusions"]
    require(
        len(identities) == expected["identities"]
        and len(hashes) == expected["fingerprints"]
        and len(repos) == expected["previous_repository_ids"]
        and sampling.digest([sorted(identities), sorted(hashes), sorted(repos)]) == expected["sha256"],
        "Prior exclusion counts differ.",
    )
    return identities, hashes, repos


def _ordered(manifest, bases, exclusions):
    """Check the frozen order without reading any PR or merged revision."""
    identities, hashes, prior_repos = exclusions
    repos = manifest["repositories"]
    order = []
    for item in repos:
        repo = item["repo"]
        require(
            item["repository_id"] not in prior_repos and repo == item["canonical"].lower(),
            "Previously sampled repository or alias.",
        )
        prior_repos.add(item["repository_id"])
        count = item["selected"]
        require(
            0 <= count <= 3
            and count + item["shortfall"] == 3
            and count <= item["screened"] <= item["returned"] <= 100
            and (count == 3 or item["screened"] == item["returned"]),
            "Invalid repository quota.",
        )
        order.extend([item["canonical"]] * count)
    require(len(order) == len(manifest["rows"]) == len(bases) == 22, "Changed group D count.")
    result = []
    for i, (canonical, row, revision) in enumerate(zip(order, manifest["rows"], bases, strict=True), 1):
        key = (row["repo"], row["number"])
        require(
            set(row) == sampling.FIELDS
            and key == (revision["repo"], revision["number"])
            and re.fullmatch("[0-9a-f]{40}", revision["base"])
            and row["repo"] == canonical.lower()
            and row["url"] == f"https://github.com/{canonical}/issues/{row['number']}"
            and sampling.utc(row["created_at"]) < sampling.utc(sampling.CUTOFF)
            and row["skip"] is False,
            "Issue order or first parent differs.",
        )
        require(key not in identities and row["sha256"] not in hashes, "Duplicate issue or fingerprint.")
        identities.add(key)
        hashes.add(row["sha256"])
        result.append({"case": f"D{i:02d}", **row, "base": revision["base"]})
    return result


def rows() -> list[dict]:
    """Return D01–D22 with their neutral metadata and first-parent SHA."""
    manifest, bases = _pinned("manifest.json"), _pinned("bases.json")
    plan, freeze = _pinned("precommit.json"), _pinned("freeze.json")
    for name in ("protocol.md", "repositories.json"):
        require(
            sha256((SAMPLING / name).read_bytes()).hexdigest()
            == plan["plan"][name]
            == freeze["sha256"][name],
            "Sampling plan differs.",
        )
    for name in ("manifest.json", "bases.json", "precommit.json"):
        require(freeze["sha256"][name] == PINS[name], "Sampling freeze differs.")
    require(freeze["sha256"]["private/runtime.json"] == RUNTIME, "Runtime pin differs.")
    require(
        manifest["group"] == freeze["group"] == "D"
        and manifest["cutoff"] == sampling.CUTOFF
        and plan["sealed_at"] == freeze["precommitted_at"]
        and sampling.CUTOFF
        < plan["sealed_at"]
        < manifest["selected_at"]
        < freeze["verified_at"]
        < freeze["sealed_at"],
        "Sampling chronology differs.",
    )
    candidates = json.loads((SAMPLING / "repositories.json").read_bytes())
    transfers = {"kvesteri/validators": "python-validators/validators"}
    require(
        [transfers.get(repo.lower(), repo.lower()) for repo in candidates]
        == [item["repo"] for item in manifest["repositories"]],
        "Changed repository order.",
    )
    counts = freeze["counts"]
    repos = manifest["repositories"]
    require(
        len(repos) == counts["repositories"] == 12
        and all(
            sum(repo[key] for repo in repos) == counts[key]
            for key in ("returned", "screened", "selected", "shortfall")
        )
        and all(manifest[key] == counts[key] for key in ("target", "selected", "shortfall"))
        and counts["selected"] + counts["shortfall"] == counts["target"] == 36,
        "Frozen screening totals differ.",
    )
    return _ordered(manifest, bases, _exclusions(plan))


def _read_file(path: Path, limit: int) -> bytes:
    previous = path.lstat()
    require(stat.S_ISREG(previous.st_mode) and previous.st_nlink == 1, "Expected an ordinary file.")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        meta = os.fstat(stream.fileno())
        require(os.path.samestat(previous, meta) and meta.st_nlink == 1, "Input changed.")
        data = stream.read(limit + 1)
    require(len(data) == meta.st_size <= limit, "File exceeds limit or changed.")
    return data


def reports(root: Path, alt: Path | None = None) -> dict[str, dict]:
    """Load verified ordinary reports without returning labels or extra GitHub fields."""
    expected = rows()
    path = Path(alt) if alt is not None else Path(root) / "transfer/private/runtime.json"
    data = _read_file(path, MAX_REPORTS)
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
    """Address a revision of a group D project below the workspace's trees folder."""
    allowed = {entry["repo"] for entry in _pinned("manifest.json")["repositories"]}
    require(
        isinstance(repo, str)
        and repo in allowed
        and re.fullmatch(sampling.SLUG, repo)
        and isinstance(sha, str)
        and re.fullmatch("[0-9a-f]{40}", sha),
        "Expected a pinned group D repository and commit.",
    )
    return Path(root) / "trees" / sha / repo.split("/")[1]


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Unexpected archive redirect.")


def _copy(source, dest, limit):
    digest = sha256()
    total = 0
    while chunk := source.read(256 * 1024):
        total += len(chunk)
        require(total <= limit, "Archive exceeds size limit.")
        digest.update(chunk)
        dest.write(chunk)
    dest.seek(0)
    return total, digest.hexdigest()


def _extract(payload, size, target: Path, sha: str):
    """Apply the snapshots.python_files policy to bounded, disk-backed tar data.

    Some repos exceed the in-memory limit before filtering. Never extract
    links, trust file modes, or pass archive paths to tarfile.extract().
    """
    count = total = 0
    prefix = f"{target.name}-{sha}"
    with tarfile.open(fileobj=payload, mode="r:") as archive:
        # Git archives may also carry a commit ID in a global PAX header.
        require(archive.pax_headers.get("comment", sha) == sha, "Unexpected archive revision.")
        for i, member in enumerate(archive, 1):
            require(i <= 20_000 and 0 <= member.size <= size - member.offset_data, "Invalid archive entry.")
            root, *parts = member.name.split("/")
            require(root == prefix and ".." not in parts, "Wrong archive root or unsafe path.")
            if (
                member.type not in {tarfile.REGTYPE, tarfile.AREGTYPE}
                or member.sparse is not None
                or not 1 <= len(parts) <= 23
                or not parts[-1].endswith(".py")
                or member.size > 512 * 1024
                or not all(re.fullmatch(r"[\w][\w .-]{0,127}", x) for x in parts)
            ):
                continue
            count += 1
            total += member.size
            require(count <= 2000 and total <= 16 * 1024 * 1024, "Unsupported Python tree.")
            path = target.joinpath(*parts)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with archive.extractfile(member) as source, path.open("xb") as dest:
                content = source.read(member.size + 1)
                require(len(content) == member.size, "Truncated archive entry.")
                dest.write(content)
        # tarfile can treat a malformed header following a valid file as EOF.
        require(size - archive.offset >= 1024, "Truncated archive trailer.")
        payload.seek(archive.offset)
        while tail := payload.read(256 * 1024):
            require(not tail.strip(b"\x00"), "Invalid archive trailer.")
    require(count, "No Python files in archive.")


def _stage(url, target, sha):
    with (
        tempfile.TemporaryFile(dir=target.parent) as packed,
        tempfile.TemporaryFile(dir=target.parent) as tar,
    ):
        with request.build_opener(_NoRedirect).open(url, timeout=45) as response:
            require(response.status == 200 and response.url == url, "Unexpected archive response.")
            length = response.getheader("Content-Length")
            received, digest = _copy(response, packed, MAX_DOWNLOAD)
            require(length is None or received == int(length), "Incomplete archive.")
        with gzip.GzipFile(fileobj=packed) as stream:
            size, _ = _copy(stream, tar, MAX_EXPANDED)
        _extract(tar, size, target, sha)
    (target.parent / "archive.sha256").write_text(digest + "\n", encoding="ascii")
    (target.parent / "index.sha256").write_text(index.scan(target).digest + "\n", encoding="ascii")


def _check_cache(target: Path):
    require(target.is_dir() and not target.is_symlink(), "Unsafe cached tree.")
    for path in target.rglob("*"):
        meta = path.lstat()
        require(
            stat.S_ISDIR(meta.st_mode) or (stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1),
            "Unsafe cached entry.",
        )
    archive = _read_file(target.parent / "archive.sha256", 65)
    require(re.fullmatch(rb"[0-9a-f]{64}\n", archive), "Invalid archive marker.")
    expected = _read_file(target.parent / "index.sha256", 65)
    require(expected == (index.scan(target).digest + "\n").encode(), "Cached index changed.")


def download(root: Path, repo: str, sha: str, *, merge_pin: tuple[str, str] | None = None) -> Path:
    """Stage inert files from one pinned first parent or one caller-verified merge.

    Only the separate post-seal consumer can supply a merge_pin. That caller
    must verify its lock and provide the exact (repository, merge SHA) pair.
    The CLI has no option for alternate revisions.
    """
    target = location(root, repo, sha)
    allowed = {(item["repo"], item["base"]) for item in _pinned("bases.json")}
    if merge_pin is None:
        require((repo, sha) in allowed, "Expected a group D first parent.")
    else:
        require(
            type(merge_pin) is tuple and merge_pin == (repo, sha) and repo in {r for r, _ in allowed},
            "Expected the verified group D merge pin.",
        )
    trees = target.parent.parent
    require(not Path(root).is_symlink() and not trees.is_symlink(), "Unsafe workspace.")
    trees.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not target.parent.is_symlink(), "Unsafe staging directory.")
    if target.parent.exists():
        _check_cache(target)
        return target
    url = f"https://codeload.github.com/{repo}/tar.gz/{sha}"
    with tempfile.TemporaryDirectory(dir=trees) as temp:
        folder = Path(temp) / sha
        folder.mkdir(mode=0o700)
        _stage(url, folder / target.name, sha)
        folder.rename(target.parent)
    return target


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", type=Path, default=HERE.parents[1] / ".work/flagship")
    parser.add_argument("--download", action="store_true", help="GET public first-parent archives")
    args = parser.parse_args()
    expected = rows()
    pairs = dict.fromkeys((row["repo"], row["base"]) for row in expected)
    print("Verified", len(expected), "issues and", len(pairs), "first parents.", flush=True)
    if args.download:
        totals = Counter()
        for repo, sha in pairs:
            try:
                info = index.scan(download(args.workspace, repo, sha)).info()
            except (OSError, EOFError, HTTPException, ValueError, tarfile.TarError, zlib.error):
                parser.error("Could not stage a first parent. Check the network and cached tree integrity.")
            totals.update(
                {key: info[key] for key in ("files", "test_files", "symbols", "tests", "truncated")}
            )
        print("Indexed", len(pairs), "trees", dict(totals))


if __name__ == "__main__":
    main()
