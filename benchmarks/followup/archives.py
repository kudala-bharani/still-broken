"""Portable transport for the four frozen studies and the live replay picker.

Keep the original evaluator sources byte-for-byte intact. A TemporaryFile can
report wb+ on CPython 3.15, so the historical loader's implicit gzip mode can
select a writer. All current downloads use an explicit reader. The original
byte limits, member policy, cache checks and per-group pins still apply.
"""

from __future__ import annotations

import gzip
from pathlib import Path
import tempfile
from urllib import request

from benchmarks.repository.trial import require
from workbench import index
from . import inputs


def _stage(url, target, sha):
    with (
        tempfile.TemporaryFile(dir=target.parent) as packed,
        tempfile.TemporaryFile(dir=target.parent) as tar,
    ):
        with request.build_opener(inputs._NoRedirect).open(url, timeout=45) as response:
            require(response.status == 200 and response.url == url, "Unexpected archive response.")
            length = response.getheader("Content-Length")
            received, digest = inputs._copy(response, packed, inputs.MAX_DOWNLOAD)
            require(length is None or received == int(length), "Incomplete archive.")
        with gzip.GzipFile(fileobj=packed, mode="rb") as stream:
            size, _ = inputs._copy(stream, tar, inputs.MAX_EXPANDED)
        inputs._extract(tar, size, target, sha)
    (target.parent / "archive.sha256").write_text(digest + "\n", encoding="ascii")
    (target.parent / "index.sha256").write_text(index.scan(target).digest + "\n", encoding="ascii")


def download(
    provider, root: Path, repo: str, sha: str, *, merge_pin: tuple[str, str] | None = None
) -> Path:
    """Stage a pinned first parent or a merge independently verified by the caller."""
    target = provider.location(root, repo, sha)
    allowed = {(item["repo"], item["base"]) for item in provider._pinned("bases.json")}
    if merge_pin is None:
        require((repo, sha) in allowed, "Expected a pinned first parent.")
    else:
        require(
            type(merge_pin) is tuple and merge_pin == (repo, sha) and repo in {name for name, _ in allowed},
            "Expected a verified merge pin.",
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
        _stage(f"https://codeload.github.com/{repo}/tar.gz/{sha}", folder / target.name, sha)
        folder.rename(target.parent)
    return target
