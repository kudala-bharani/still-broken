"""Extract publication-safe coordinates from the private curators' locked references."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import trial
from .trial import digest, get, require


def links(root):
    trial.check_results(root)
    result = []
    pairs = {}
    for folder, metadata in trial.BOUNDARY.items():
        lock = root / folder / "sample-lock.json"
        source = root / folder / "private/labels.json"
        require(
            digest(lock) == metadata["custody"]
            and digest(source) == get(lock)["sha256"]["private/labels.json"],
            "Changed curator packet.",
        )
        for item in get(source):
            pair = (item["repo"], item["number"])
            require(pair not in pairs, "Duplicate issue.")
            pairs[pair] = item
    for case, meta in trial.metadata():
        if case.startswith("A"):
            continue
        item = pairs.pop((meta["repo"], meta["number"]))
        require(item["sha256"] == meta["sha256"], "Wrong report digest.")
        assertion = item["assertion"]
        path = item["test_path"]
        extra = []
        files = {path: item["test_sha256"]}
        for attr in ("case", "marker", "helper"):
            if attr in assertion:
                record = assertion[attr]
                key = record.get("path", path)
                extra.append([key, record["line"]])
                if key != path:
                    files[key] = record["file_sha256"]
        result.append(
            {
                "case": case,
                **{k: item[k] for k in ("repo", "number", "base", "merge", "pr")},
                "runtime": item["paths"]["runtime"],
                "tests": item["paths"]["test"],
                "assertions": [[path, assertion["line"]]],
                "context": extra,
                "file_sha256": files,
            }
        )
    require(not pairs, "Unexpected references.")
    return result


def main():
    from .measure import LINKS, link_index

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=trial.ROOT / ".work/flagship")
    args = parser.parse_args()
    items = links(args.workspace)
    if not LINKS.exists():
        trial.save(LINKS, items)
    require(items == get(LINKS), "Reference locations differ.")
    print("Checked", len(link_index()), "references against private originals.")


if __name__ == "__main__":
    main()
