"""Read only public GitHub archive data. Never install, check out or execute it."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import tempfile
from urllib import request

HERE = Path(__file__).resolve().parent
HEADS = json.loads((HERE / "heads.json").read_text(encoding="utf-8"))
REPLICATION = json.loads((HERE / "replication.json").read_bytes())
LIMIT = 32 * 1024 * 1024


def python_files(data: bytes, commit: str) -> dict[str, bytes]:
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        payload = stream.read(LIMIT + 1)
    if len(payload) > LIMIT:
        raise ValueError("Archive is too large.")
    files = {}
    with tarfile.open(mode="r:", fileobj=io.BytesIO(payload)) as archive:
        for i, member in enumerate(archive):
            if i > 20_000 or member.size < 0 or member.offset_data + member.size > len(payload):
                raise ValueError("Invalid archive entry.")
            if member.type not in {tarfile.REGTYPE, tarfile.AREGTYPE} or member.sparse:
                continue
            parts = PurePosixPath(member.name).parts
            if (
                len(parts) < 2
                or len(parts) > 24
                or not re.fullmatch(r"[\w.-]+-" + re.escape(commit), parts[0])
                or not all(re.fullmatch(r"[\w][\w .-]{0,127}", s) for s in parts[1:])
                or not parts[-1].endswith(".py")
                or member.size > 512 * 1024
            ):
                continue
            path = "/".join(parts[1:])
            if path in files:
                raise ValueError("Duplicate archive member.")
            files[path] = payload[member.offset_data : member.offset_data + member.size]
    if not files or len(files) > 2000 or sum(map(len, files.values())) > 16 * 1024 * 1024:
        raise ValueError("Unsupported Python tree.")
    return files


def location(root: Path, repo: str, sha: str) -> Path:
    if (
        repo not in HEADS
        and repo not in REPLICATION
        or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo)
        or not re.fullmatch("[0-9a-f]{40}", sha)
    ):
        raise ValueError("Expected a pinned repository and commit.")
    return root / sha / repo.rsplit("/", 1)[-1]


def download(root: Path, repo: str, sha: str) -> Path:
    target = location(root, repo, sha)
    root.mkdir(exist_ok=True, parents=True)
    if target.parent.exists():
        if not target.is_dir() or target.parent.is_symlink() or target.is_symlink():
            raise ValueError("Use a separate staging directory.")
        return target
    canonical = REPLICATION.get(repo, repo)
    url = f"https://codeload.github.com/{canonical}/tar.gz/{sha}"
    with request.urlopen(url, timeout=45) as response:
        if response.url != url:
            raise ValueError("Unexpected archive redirect.")
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Download too large.")
    files = python_files(data, sha)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        folder = Path(temp) / sha
        for relative, content in sorted(files.items()):
            path = folder / target.name / relative
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("xb") as file:
                file.write(content)
        (folder / "archive.sha256").write_text(hashlib.sha256(data).hexdigest() + "\n", encoding="ascii")
        folder.rename(target.parent)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Local private working directory")
    parser.add_argument("--linked", type=Path, help="Optional JSON list of linked commits")
    parser.add_argument("--stage", choices=["base", "merge"], default="base")
    parser.add_argument("--download", action="store_true", required=True)
    args = parser.parse_args()
    pairs = (
        [(item["repo"], item[args.stage]) for item in json.loads(args.linked.read_bytes())]
        if args.linked
        else [(name, row["sha"]) for name, row in HEADS.items()]
    )
    for repo, sha in dict.fromkeys(pairs):
        destination = download(args.root, repo, sha)
        print(repo, sha[:12], len(list(destination.rglob("*.py"))), flush=True)


if __name__ == "__main__":
    main()
