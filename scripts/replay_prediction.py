#!/usr/bin/env python3
"""Review one verified prediction offline. Download or execute only by explicit request."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from hashlib import sha256
from http.client import HTTPException
from itertools import islice
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from benchmarks.followup import archives, inputs  # noqa: E402
from benchmarks.repository.trial import require  # noqa: E402
from scripts import verified_drafts  # noqa: E402
from workbench import contract, index, isolate, server, service  # noqa: E402

CACHE = ROOT / ".work/replays"
_INVALID = "The verified prediction or its checksums changed."
_UNSAFE = "Unexpected file or link in the local replay cache."
_MISSING = "Pinned source is absent. Use --fetch to download the missing public archives."
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")


@dataclass(frozen=True)
class _Pins:
    """Bind the archive provider to one catalog entry, including canonical GitHub case."""

    repo: str
    base: str
    merge: str

    def _pinned(self, name):
        require(name == "bases.json", _INVALID)
        return [{"repo": self.repo, "base": self.base}]

    def location(self, root, repo, sha):
        require(root == CACHE and repo == self.repo and sha in (self.base, self.merge), _INVALID)
        return root / "trees" / sha / repo.split("/")[1]


def _validate(key, item):
    # verified_drafts binds the public scores, commits and receipt. Independently
    # constrain every field used to address a local file or remote archive.
    require(
        type(key) is str
        and re.fullmatch("[A-Z][0-9]{2}", key)
        and type(item) is dict
        and item["case"] == key
        and item["phase"] in ("development", "secondary", "unseen")
        and type(item["repo"]) is str
        and _REPO.fullmatch(item["repo"])
        and not item["repo"].endswith(".")
        and type(item["number"]) is int
        and item["number"] > 0
        and all(type(item[k]) is str and re.fullmatch("[0-9a-f]{40}", item[k]) for k in ("base", "merge"))
        and item["base"] != item["merge"],
        _INVALID,
    )
    receipt, test = item["receipt"], item["test"]
    spec, expected = receipt["spec"], receipt["expected"]
    contract.validate_expected(expected, optional=False)
    require(
        receipt["verdict"] == "changed_to_expected"
        and receipt["sha256"] == contract.fingerprint({k: v for k, v in receipt.items() if k != "sha256"})
        and test["sha256"] == receipt["test_sha256"] == sha256(test["source"].encode()).hexdigest()
        and test["filename"] == f"test_regression_{test['sha256'][:12]}.py"
        and item["call"] == (spec["expression"] if "expression" in spec else contract.call_text(spec))
        and item["expected"] == contract.format_outcome(expected)
        and [row["test"] for row in receipt["snapshots"]] == ["fail", "pass"]
        and all(
            row["stable"] is True
            and row["runs"] == 2
            and contract.matches(row["outcome"], expected) == (row["test"] == "pass")
            and re.fullmatch("[0-9a-f]{64}", row["digest"])
            for row in receipt["snapshots"]
        ),
        _INVALID,
    )
    return _Pins(item["repo"], item["base"], item["merge"])


def _directory(path):
    # The only cache is under the resolved repository, never a CLI argument.
    for component in (CACHE.parent, CACHE, path.parent.parent, path.parent, path):
        require(not component.is_symlink() and (not component.exists() or component.is_dir()), _UNSAFE)
    if not path.parent.exists():
        return False
    require(path.is_dir(), "The replay cache is incomplete. Existing folders will not be replaced.")
    return True


def _check_tree(path):
    # Apply the archive's Python-only, regular-file and size bounds to locally
    # staged trees too, including ignored source that the index does not see.
    pending = [(path, 1)]
    files = size = entries = 0
    while pending:
        folder, depth = pending.pop()
        with os.scandir(folder) as children:
            for child in children:
                entries += 1
                require(
                    entries <= index.MAX_ENTRIES and re.fullmatch(r"[\w][\w .-]{0,127}", child.name),
                    _UNSAFE,
                )
                meta = child.stat(follow_symlinks=False)
                if stat.S_ISDIR(meta.st_mode):
                    require(depth < 23, _UNSAFE)
                    pending.append((child.path, depth + 1))
                else:
                    files += 1
                    size += meta.st_size
                    require(
                        stat.S_ISREG(meta.st_mode)
                        and meta.st_nlink == 1
                        and child.name.endswith(".py")
                        and meta.st_size <= index.MAX_FILE_BYTES
                        and files <= 2000
                        and size <= 16 * 1024 * 1024,
                        _UNSAFE,
                    )
    require(files, "Empty replay tree.")


def _snapshot(path, digest, *, fetched=False):
    require(_directory(path), _MISSING)
    siblings = {p.name for p in islice(path.parent.iterdir(), 4)}
    marked = siblings == {path.name, "archive.sha256", "index.sha256"}
    # Offline bundles can contain source alone. A fresh download or a
    # partially marked cache must meet the complete archive contract.
    require(marked or (not fetched and siblings == {path.name}), _UNSAFE)
    _check_tree(path)
    if marked:
        inputs._check_cache(path)
    snapshot = index.scan(path)
    require(snapshot.digest == digest, "Cached source differs from the recorded prediction.")
    return snapshot


def source_pair(pins, digests, *, fetch=False):
    """Load the immutable inputs without requiring a saved description of a test."""
    snapshots = {}
    missing = []
    for sha, checksum in zip((pins.base, pins.merge), digests, strict=True):
        path = pins.location(CACHE, pins.repo, sha)
        if _directory(path):
            snapshots[sha] = _snapshot(path, checksum)
        else:
            missing.append((sha, path, checksum))
    # Validate both existing cache entries before authorizing either fetch.
    require(not missing or fetch is True, _MISSING)
    for sha, path, digest in missing:
        pin = (pins.repo, sha) if sha == pins.merge else None
        staged = archives.download(pins, CACHE, pins.repo, sha, merge_pin=pin)
        require(staged == path, _UNSAFE)
        snapshots[sha] = _snapshot(path, digest, fetched=True)
    return snapshots[pins.base], snapshots[pins.merge]


def load(key, *, fetch=False):
    """Return an offline review project built solely from the bound case ID."""
    item = verified_drafts.entries().get(key)
    require(item is not None, "Choose a verified case using --list.")
    pins = _validate(key, item)
    receipt = item["receipt"]
    before, after = source_pair(pins, [s["digest"] for s in receipt["snapshots"]], fetch=fetch)
    project = service.Project(
        before, after, False, f"{pins.repo} #{item['number']}", pins.base[:8], pins.merge[:8]
    )
    # Both service methods delegate to observations, covering all supported calls
    # and checking privacy before the regenerated check reaches the editor.
    spec, expected = service.inspect_receipt(project, receipt)
    draft = service.draft(contract.Catalog(before), spec, expected)
    target = service.draft(contract.Catalog(after), spec, expected)
    require(
        draft["call"] == target["call"] == item["call"] and draft["test"] == target["test"] == item["test"],
        _INVALID,
    )
    planner = "v10" if key[0] in "KLMNO" else "v8"
    replay = {
        "id": key,
        "url": f"https://github.com/{pins.repo}/issues/{item['number']}",
        "summary": f"Verified {planner} prediction from the {item['phase']} sample. Review the original test before running it.",
        "source": "proposal",
        "phase": item["phase"],
        "scope": item["scope"],
        "base": pins.base,
        "merge": pins.merge,
        "draft": draft,
        "receipt": contract.wire(receipt).decode(),
    }
    return replace(project, replay=replay)


def _report(**values):
    print(json.dumps(values, indent=2, allow_nan=False))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="With --run, exit 0 requires an exact receipt match. A mismatch or unavailable runner "
        "exits 1. Invalid arguments, inputs or cache entries exit 2.",
        allow_abbrev=False,
    )
    parser.add_argument("case", nargs="?", help="Case identifier from --list")
    parser.add_argument("--fetch", action="store_true", help="Download only missing pinned GitHub archives")
    parser.add_argument("--backend", default="auto", choices=("auto", "macos", "docker", "podman"))
    parser.add_argument("--port", type=int, default=0)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--list", action="store_true", help="List verified cases and study phases")
    modes.add_argument(
        "--run", action="store_true", help="Approve this saved operation in isolated workers"
    )
    modes.add_argument(
        "--open", action="store_true", help="Open local review. Execution requires approval there."
    )
    modes.add_argument("--serve", action="store_true", help="Start local review without opening a browser")
    args = parser.parse_args(argv)
    try:
        require(0 <= args.port < 65536, "Invalid local port.")
        if args.list:
            require(args.case is None and not args.fetch, "Use --list without a case or --fetch.")
            for key, item in sorted(verified_drafts.entries().items()):
                _validate(key, item)
                print(key, item["phase"], f"{item['repo']}#{item['number']}")
            return 0
        require(args.case and args.case.isascii(), "Choose a verified case using --list.")
        if args.open or args.serve:
            server.require_ui()
        project = load(args.case.upper(), fetch=args.fetch)
        if args.open or args.serve:
            server.serve(project, port=args.port, launch=args.open, backend=args.backend, with_model=False)
            return 0
        replay = project.replay
        receipt = json.loads(replay["receipt"])
        test = replay["draft"]["test"]
        if not args.run:
            _report(
                stage="preview",
                case=replay["id"],
                phase=replay["phase"],
                scope=replay["scope"],
                url=replay["url"],
                base=replay["base"],
                merge=replay["merge"],
                call=replay["draft"]["call"],
                expected=contract.format_outcome(receipt["expected"]),
                receipt_sha256=receipt["sha256"],
                test_sha256=test["sha256"],
                test=test,
                receipt=receipt,
            )
            return 0
        spec, expected = service.inspect_receipt(project, receipt)
        if not isolate.available(backend=args.backend)["available"]:
            _report(
                stage="run",
                case=replay["id"],
                matched_receipt=False,
                verdict="unavailable",
                recorded_sha256=receipt["sha256"],
                detail="No verified isolated runner is available.",
            )
            return 1
        result = service.execute(project, spec, expected, backend=args.backend)
        same = (
            result["verdict"] == "changed_to_expected"
            and (result["test"] or {}).get("verified") is True
            and contract.wire(result["receipt"]).decode() == replay["receipt"]
        )
        _report(
            stage="run",
            case=replay["id"],
            matched_receipt=same,
            recorded_sha256=receipt["sha256"],
            receipt_sha256=result["receipt"]["sha256"],
            result=result,
        )
        return 0 if same else 1
    except ValueError as exc:
        parser.error(str(exc))
    except (
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
        OverflowError,
        OSError,
        HTTPException,
        EOFError,
        tarfile.TarError,
        zlib.error,
    ):
        parser.error("Could not verify the pinned prediction, archive or local cache.")


if __name__ == "__main__":
    raise SystemExit(main())
