"""Inspect the second-repository search evaluation offline, or re-fetch pinned public data."""

from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import build_opener

from scripts.index_tests import NoRedirect
from stillbroken.project import load_project
from . import field
from .evaluate import fingerprint
from .location_audit import _git
from .transfer_score import (
    ARCHIVE_DIGEST,
    Experiment,
    METHODS,
    REF,
    REPO,
    TEST_FILE,
    VERSION,
    sources,
    summaries,
)

BASE = f"https://github.com/{REPO}"
SOURCE_URL = f"https://codeload.github.com/{REPO}/tar.gz/refs/tags/{VERSION}"
HERE = Path(__file__).parent
RESULTS = HERE / "transfer-results.json"
FREEZE = HERE / "transfer-freeze.json"
BEFORE = "353b01e9dca6bf22baf9b2fbe3b0e82ef977ffcb31faca2a738e683175731f13"
INPUTS = "b56d2ec6d005ebccfccf2324864ee55b05cd34ea42d9675d6e92f0ecac5dc335"
SEALED = "2026-12-28T19:46:02+00:00"
AFTER = "8dc9d485cf6a735209ec3c49b58fcbc2cfab93387e9d419adee8a0408d4f9b77"


def load_results() -> dict:
    """Check the fixed methods, sample, label provenance, ranks and subgroup counts."""
    before = json.loads(FREEZE.read_bytes())
    results = json.loads(RESULTS.read_bytes())
    if fingerprint(before) != BEFORE or fingerprint(sources()) != before["sha256"]:
        raise ValueError("The cross-project methods changed after the freeze.")
    if fingerprint(results) != AFTER or results["inputs"] != INPUTS or results["freeze"] != BEFORE:
        raise ValueError("The archived cross-project sample or results changed.")
    if not (
        datetime.fromisoformat(before["frozen_at"])
        < datetime.fromisoformat(SEALED)
        < datetime.fromisoformat(results["started"])
        <= datetime.fromisoformat(results["finished"])
    ):
        raise ValueError("Unexpected cross-project study order.")
    rows, sizes = results["rows"], results["sizes"]
    if (
        len(rows) != 80
        or len({r["number"] for r in rows}) != len(rows)
        or rows != sorted(rows, key=lambda r: (r["commit_date"], r["number"]))
        or len(sizes) != 105
        or sum(sizes.values()) != 2209
        or results["ref"] != REF
        or results["version"] != VERSION
    ):
        raise ValueError("Unexpected issue order or index size.")
    for r in rows:
        if (
            set(r).intersection({"title", "body", "text", "author", "user"})
            or r["url"] != f"{BASE}/issues/{r['number']}"
            or r["commit_url"] != f"{BASE}/commit/{r['commit']}"
            or r["pr_url"] != f"{BASE}/pull/{r['pr']}"
            or not "2025-01-01" <= r["created_at"] < r["commit_date"] < "2026-12-28"
            or not r["reference_commits"]
            or any(
                not re.fullmatch("[a-f0-9]{40}", v)
                for v in (r["commit"], r["parent1"], *r["reference_commits"])
            )
            or not r["paths"]
            or r["paths"] != sorted(set(r["paths"]))
            or not all(TEST_FILE.fullmatch(path) for path in r["paths"])
            or set(r["predictions"]) != set(METHODS)
        ):
            raise ValueError("Invalid label or issue provenance.")
        for ranks in r["predictions"].values():
            if len(ranks) > 10 or len(set(ranks)) != len(ranks) or not set(ranks) <= sizes.keys():
                raise ValueError("Invalid historical ranking.")
    if fingerprint(results | summaries(rows, sizes)) != AFTER:
        raise ValueError("The results no longer yield the same scores.")
    return results


def verify_history(folder: Path, rows: list[dict]) -> None:
    """Optional local Git object check. Never check out, import or run the reference project."""
    if not (folder / ".git").exists() and not (folder / "objects").is_dir():
        raise ValueError("Supply a local pytest checkout containing the recorded history.")
    for row in rows:
        header = _git(folder, "cat-file", "commit", row["commit"]).partition("\n\n")[0]
        parent = re.search(r"^parent ([0-9a-f]{40})$", header, re.M)
        if not parent or parent[1] != row["parent1"]:
            raise ValueError("Unexpected first parent.")
        names = _git(
            folder,
            "diff-tree",
            "-r",
            "--no-commit-id",
            "--no-renames",
            "--no-ext-diff",
            "--diff-filter=AM",
            "--name-only",
            "-z",
            parent[1],
            row["commit"],
            "--",
            "testing/",
        ).split("\0")
        if sorted(p for p in names if TEST_FILE.fullmatch(p)) != row["paths"]:
            raise ValueError(f"Changed test files differ for #{row['number']}.")
        for commit in row["reference_commits"]:
            message = _git(folder, "cat-file", "commit", commit).partition("\n\n")[2]
            if not re.search(rf"\b{row['number']}\b", message):
                raise ValueError("Missing reference to the issue number in the recorded commit.")


def archive_index(data: bytes) -> Experiment:
    """Extract only pinned Python test files into a throwaway folder and build a fresh local index."""
    if sha256(data).hexdigest() != ARCHIVE_DIGEST:
        raise ValueError("Reference archive has changed.")
    prefix = f"pytest-{VERSION}/"
    with TemporaryDirectory() as temp, tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as items:
        if items.pax_headers.get("comment") != REF:
            raise ValueError("The release does not match the pinned commit.")
        for item in items:
            if not item.isfile() or not item.name.startswith(prefix):
                continue
            relative = item.name[len(prefix) :]
            if TEST_FILE.fullmatch(relative):
                dest = Path(temp) / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as out:
                    out.write(items.extractfile(item).read())
        return Experiment(load_project(Path(temp)))


def compare(rows: list[dict], issues: dict, model: Experiment) -> dict:
    counts = dict(same=0, changed=0, missing=0, drift=0)
    for r in rows:
        issue = issues.get(r["number"])
        if issue is None:
            counts["missing"] += 1
            continue
        title, body = issue["title"].strip(), (issue.get("body") or "").strip()
        if field.sha((title + "\n\n" + body).strip()) != r["input_sha256"]:
            counts["changed"] += 1
        elif model.predict(title, body) != r["predictions"]:
            counts["drift"] += 1
        else:
            counts["same"] += 1
    return counts


def refresh(rows: list[dict]) -> dict:
    with build_opener(NoRedirect).open(SOURCE_URL, timeout=45) as reply:
        model = archive_index(reply.read(4_000_000))
    ids = {r["number"] for r in rows}
    issues = {}
    for page in range(1, 10):
        query = urlencode(
            {
                "q": f"repo:{REPO} is:issue created:2025-01-01..2026-12-27",
                "sort": "created",
                "order": "asc",
                "per_page": 100,
                "page": page,
            }
        )
        data, info = field._get("/search/issues?" + query)
        if info["status"] != 200 or data.get("incomplete_results"):
            raise ValueError(f"Public issue search unavailable ({info['status']}).")
        issues.update(
            {r["number"]: r for r in data["items"] if r["number"] in ids and "pull_request" not in r}
        )
        if len(issues) == len(ids) or len(data["items"]) < 100:
            break
    return compare(rows, issues, model)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Recompute the recorded metrics offline.")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Download the pinned public archive and re-fetch public reports.",
    )
    parser.add_argument(
        "--checkout", type=Path, help="Verify changed files from a local pytest Git checkout."
    )
    args = parser.parse_args()
    if not (args.check or args.refresh or args.checkout):
        parser.error("Choose --check, --refresh or --checkout PATH.")
    try:
        data = load_results()
        for method, row in data["all"]["methods"].items():
            print(
                f"{method}: {row['top1']} at rank one, {row['top3']} in the first three, MRR@10 {row['mrr10']:.3f}"
            )
        print(
            f"Checked {len(data['rows'])} pytest issues against {sum(data['sizes'].values())} test definitions."
        )
        if args.checkout:
            try:
                verify_history(args.checkout.resolve(), data["rows"])
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                raise ValueError(
                    "Unable to verify the first-parent test changes. Check the local pytest history."
                ) from exc
            print("The first-parent test-file diffs match.")
        if args.refresh:
            counts = refresh(data["rows"])
            print(counts)
            return int(counts["same"] != len(data["rows"]))
        return 0
    except (ValueError, TypeError, OSError, KeyError, tarfile.TarError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
