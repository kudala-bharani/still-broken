#!/usr/bin/env python3
"""Open a recorded GitHub case locally. Download public snapshots only on explicit request."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks.followup import expected as paired_sources  # noqa: E402
from benchmarks.followup import archives, precise, structured  # noqa: E402
from benchmarks.repository import outcomes, score, snapshots, trial  # noqa: E402
from workbench import index, server, service, showcase, projections as checks  # noqa: E402
from workbench.contract import Catalog, fingerprint  # noqa: E402

EXAMPLES = ROOT / "benchmarks/repository/replays.json"
PAIRED = ROOT / "benchmarks/followup/E"
CACHE = ROOT / ".work/replays"


def catalog():
    obj = trial.get(EXAMPLES)
    study = score.verify()
    evidence = trial.get(score.LEDGER)
    # Full rescoring runs in scripts/verify.py. Only check the ledger digest
    # and the selected proposal here so a local preview can start promptly.
    rows = {row["case"]: row for row in study["cases"]}
    records = {row["case"]: row for row in evidence["rows"]}
    for tag in ("E", "F", "G"):
        paired = trial.get(PAIRED.parent / tag / "public.json")
        ledger = trial.get(PAIRED.parent / tag / "records.json")
        trial.require(
            paired["group"] == ledger["group"] == tag and paired["record_digest"] == fingerprint(ledger),
            "The paired study ledger differs from its summary.",
        )
        rows.update({row["case"]: row for row in paired["cases"]})
        records.update({row["case"]: row for row in ledger["rows"]})
    entries = {}
    for ex in obj["items"]:
        key = ex["case"]
        trial.require(key in records and key not in entries, "Missing or duplicate case.")
        row = rows[key]
        proposal = records[key]["arms"]["workbench"]
        record = proposal["trial"]
        source = ex["source"]
        if source == "characterization":
            trial.require(row["arms"]["workbench"]["characterized"], "Unverified characterization.")
            sha = record["post"]["receipt"]
        else:
            trial.require(
                source == "proposal" and row["arms"]["workbench"]["reason"] == "success",
                "Unverified proposal.",
            )
            if row.get("merge"):
                trial.require(
                    outcomes.decision(proposal, True)["red_green"],
                    "The proposed test did not fail and then pass on the recorded revisions.",
                )
            sha = record["receipt"]
        body = {k: v for k, v in ex["receipt"].items() if k != "sha256"}
        trial.require(
            sha == ex["receipt"]["sha256"] == fingerprint(body),
            "The receipt differs from the published run.",
        )
        entries[key] = {
            **ex,
            "repo": row["repo"],
            "number": row["number"],
            "url": row["url"],
            "revisions": [row["revision"]] + ([row["merge"]] if row.get("merge") else []),
        }
    trial.require(obj["default"] in entries, "Missing default case.")
    return obj["default"], entries


def load(entry, cache=CACHE, fetch=False):
    trees = []
    receipt = entry["receipt"]
    if fetch:
        # Only the exact reviewed repository, commits and receipt authorize a download.
        trial.require(showcase.entries().get(entry["case"]) == entry, "Unexpected replay download.")
    provider = {"E": paired_sources, "F": precise, "G": structured}.get(entry["case"][:1], snapshots)
    for sha, side in zip(entry["revisions"], receipt["snapshots"], strict=True):
        path = provider.location(cache, entry["repo"], sha)
        if any(p.is_symlink() for p in (cache.parent, cache, path.parent.parent, path.parent, path)):
            raise ValueError("Unexpected link in the local replay cache.")
        if not path.is_dir():
            if not fetch:
                raise ValueError(
                    "Public source is absent. Use --fetch to download the pinned GitHub archive(s) first."
                )
            print("Reading public source for", entry["repo"], sha[:12], flush=True)
            if provider is not snapshots:
                merge = None if sha == entry["revisions"][0] else (entry["repo"], sha)
                path = archives.download(provider, cache, entry["repo"], sha, merge_pin=merge)
            else:
                path = provider.download(cache, entry["repo"], sha)
        snapshot = index.scan(path)
        trial.require(snapshot.digest == side["digest"], "Source differs from the sealed measurement.")
        trees.append(snapshot)
    before = trees[0]
    after = trees[1] if len(trees) > 1 else None
    spec, expected = checks.inspect_receipt(receipt, before, after)
    draft = service.draft(Catalog(before), spec, expected)
    trial.require(
        (draft["test"] or {}).get("sha256") == receipt["test_sha256"],
        "The generated file differs from the original replay.",
    )
    feature = {
        "id": entry["case"],
        "url": entry["url"],
        "summary": entry["summary"],
        "source": entry["source"],
        "exercise": entry.get("exercise"),
        "draft": draft,
        "receipt": json.dumps(receipt, separators=(",", ":"), allow_nan=False),
    }
    return service.Project(
        before,
        after,
        False,
        f"{entry['repo']} #{entry['number']}",
        entry["revisions"][0][:8],
        entry["revisions"][1][:8] if after else None,
        replay=feature,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("case", nargs="?", help="Case identifier from --list")
    parser.add_argument("--fetch", action="store_true", help="Download missing commit-pinned public source")
    parser.add_argument("--backend", default="auto", choices=("auto", "macos", "docker", "podman"))
    parser.add_argument("--port", type=int, default=0)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--list", action="store_true")
    options.add_argument(
        "--open", action="store_true", help="Open the review page. Requires confirmation there."
    )
    options.add_argument("--serve", action="store_true", help="Start a local review page without a browser")
    options.add_argument(
        "--run", action="store_true", help="Explicitly approve replay of this saved operation"
    )
    args = parser.parse_args()
    try:
        if not 0 <= args.port < 65536:
            raise ValueError("Invalid local port.")
        default, items = catalog()
        trial.require(items == showcase.entries(), "The case metadata differs from the pinned catalog.")
        if args.list:
            for case, entry in items.items():
                print(case, entry["url"], entry["source"], entry["summary"])
            return 0
        key = (args.case or default).upper()
        if key not in items:
            raise ValueError("Select a recorded case using --list.")
        item = items[key]
        if args.open or args.serve:
            server.require_ui()
        project = load(item, fetch=args.fetch)
        if args.open or args.serve:
            server.serve(project, port=args.port, launch=args.open, backend=args.backend)
            return 0
        if not args.run:
            print(json.dumps({"stage": "preview", **project.replay}, indent=2))
            return 0
        receipt = item["receipt"]
        spec, expected = checks.inspect_receipt(receipt, project.base, project.target)
        result = checks.run(project.base, project.target, spec, expected, backend=args.backend)
        same = result["verdict"] != "inconclusive" and result["receipt"]["sha256"] == receipt["sha256"]
        print(json.dumps({"matched_receipt": same, "result": result}, indent=2, allow_nan=False))
        return 0 if same else 1
    except (OSError, KeyError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
