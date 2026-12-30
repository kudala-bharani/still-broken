"""Repeat original A–E workbench import failures with opt-in metadata only.

Offline verification uses the public ledgers. --run requires the private first
proposals and original source caches, and only executes through macOS isolation.
"""

from __future__ import annotations

import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import platform
import sys

from workbench import checkout_support, contract, index, predicates

from . import outcomes, review, score
from .trial import HERE, ROOT, digest, get, require, save

CARD = HERE / "checkout-study.json"
# These files bind experiment membership, original source revisions and proposal
# identities before any project can reach an isolated worker.
PINS = {
    "repository": (
        "e9add9f82bd384fe3cbae91d0f817acc400ac75bf68edafb29f5b8fd56b321da",
        "6748381cc5aa1d0e88a9c213f708e802d7fd95a8ba5cd2cb8209120aeb864786",
    ),
    "followup/D": (
        "f959967e95159a60bc12a697d21f0ba04e5d336bee7144de175d1361a2f606f5",
        "3400dfef5fa451cbceb49a805893fa89656081d991b1c6e726c53bd26877ab16",
    ),
    "followup/E": (
        "859f05386eeb14dc28a37cd766c41849c3660efc4522d77ee4877b16cc2c899b",
        "83f2e36bce4e053955c46f7d6300100cae8d1505cfb0fcf123e4b63c66a1f299",
    ),
}
HUMANIZE = "python-humanize/humanize"
REVISION = "5455ef847853c62582bcb03092e85b042ab45ad8"


def _read(path, expected=None):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size < 4 << 20, "Bad record.")
    data = path.read_bytes()
    if expected:
        require(hashlib.sha256(data).hexdigest() == expected, "The original ledger changed.")
    return json.loads(data)


def population():
    counts = Counter()
    selected = {}
    for group, (ledger, summary) in PINS.items():
        parent = HERE.parent / group
        record = _read(parent / "records.json", ledger)
        public = _read(parent / "public.json", summary)
        require(contract.fingerprint(record) == public["record_digest"], "Mismatched archive.")
        for row, info in zip(record["rows"], public["cases"], strict=True):
            case = row["case"]
            require(case == info["case"], "Different report.")
            counts["reports"] += 1
            arm = row["arms"]["workbench"]
            trial = arm.get("trial")
            if not trial:
                continue
            counts["proposals"] += 1
            if outcomes.decision(arm, case[0] != "A")["stable"]:
                counts["strict_stable"] += 1
                continue
            # Check worker attempts before any scoring exclusions such as
            # reviewer disagreement. Generic runtime errors remain separate.
            failures = {s for side in trial["observations"] for s in side if not outcomes.is_hash(s)}
            require(len(failures) <= 1, "Mixed errors need separate review.")
            reason = next(iter(failures), "inconsistent")
            require(reason in {"runtime", "import", "unsupported", "inconsistent"}, "Unexpected failure.")
            counts[reason] += 1
            if reason in ("import", "runtime"):
                require(case not in selected, "Duplicate report.")
                selected[case] = (info, arm, reason)
    return counts, selected


@lru_cache(2)
def _checkout(root, repo, sha):
    folder = root / "trees" / sha
    require(not folder.is_symlink() and not folder.parent.is_symlink(), "Unsafe archive directory.")
    paths = [p for p in folder.iterdir() if p.name.lower() == repo.split("/")[1].lower()]
    require(len(paths) == 1, "Missing or ambiguous source archive.")
    return index.scan(paths[0])


def _restore(root, key, info, arm):
    where = root if key[0] in "ABC" else root / "followup" / key[0]
    where /= "trial"
    trial = arm["trial"]
    record = _read(where / "proposals" / f"{key}-workbench.json")
    require(contract.fingerprint(record) == arm["proposal"], "First proposal differs.")
    plan = record["plan"]
    require(review.unique_id(key, plan) == trial["execution"], "Wrong operation.")
    original = _read(where / "measurements" / (trial["execution"] + ".json"))
    require(all(trial[k] == v for k, v in score.projection(original).items()), "Strict attempts differ.")
    pair = [_checkout(root, info["repo"], info[k]) for k in ("revision", "merge") if info.get(k)]
    receipt = original["receipt"]
    spec, want = predicates.inspect_receipt(receipt, pair[0], pair[1] if len(pair) == 2 else None)
    require(
        review.unique_id(key, {"spec": spec, "expected": want}) == trial["execution"], "Receipt differs."
    )
    return spec, want, [checkout_support.prepare(s, version_files=True) for s in pair], pair


def _eligible(info, arm, reason):
    # This is a check on the observed static eligibility in this archived
    # cohort. Fail closed if a different source would now be executed.
    return (
        info["repo"] == HUMANIZE
        and info["revision"] == REVISION
        and "merge" not in info
        and reason == "import"
        and arm["trial"]["expected"] is None
    )


def _measure(snapshot, spec, want):
    result = predicates.run(snapshot, None, spec, want, backend="macos")
    receipt = result["receipt"]
    predicates.inspect_receipt(receipt, snapshot, None)
    attempts = result["base"]["attempts"]
    require(
        result["probes"] == len(attempts) == 2
        and all(a["backend"] == "macos" for a in attempts)
        and result["test"] is None,
        "Two isolated observations are required.",
    )
    return {
        "receipt": receipt["sha256"],
        "statuses": [a["status"] for a in attempts],
        "readings": [score.attempt(a) for a in attempts],
    }


def replay(root):
    require(
        sys.platform == "darwin" and platform.python_version() == "3.12.14", "Use the recorded Mac runtime."
    )
    _, cases = population()
    rows = {}
    _checkout.cache_clear()
    for key, (info, arm, reason) in cases.items():
        spec, want, supports, original = _restore(root, key, info, arm)
        changed = any(s.caveated for s in supports)
        require(changed == _eligible(info, arm, reason), "Eligibility changed. Review the snapshots.")
        row = rows[key] = {
            "original": [s.digest for s in original],
            "assisted": [s.snapshot.digest if s.caveated else None for s in supports],
        }
        if not changed:
            continue
        (support,) = supports
        require(support.added == ("humanize/_version.py",), "Unexpected setup change.")
        strict = _measure(original[0], spec, want)
        trial = arm["trial"]
        require(
            strict["readings"] == trial["observations"][0] and strict["receipt"] == trial["receipt"],
            "The fresh strict control disagreed with its archive.",
        )
        row["control"] = strict
        row["exploratory"] = _measure(support.snapshot, spec, want)
    return rows


def _stable(item):
    require(
        set(item) == {"receipt", "statuses", "readings"} and outcomes.is_hash(item["receipt"]),
        "Bad repeat.",
    )
    statuses = item["statuses"]
    readings = item["readings"]
    require(len(statuses) == len(readings) == 2, "Missing attempt.")
    for kind, value in zip(statuses, readings, strict=True):
        require(
            kind in ("ok", "exception", "error", "timeout")
            and ((kind in ("ok", "exception")) == outcomes.is_hash(value)),
            "Bad observation status.",
        )
    consistent = outcomes.observed(readings) is not None
    require(not consistent or statuses[0] == statuses[1], "Inconsistent observation.")
    return consistent


def summarize(rows):
    counts, cases = population()
    require(set(rows) == set(cases), "Missing or extra cases.")
    revisions = {}
    for key, (info, arm, reason) in cases.items():
        row = rows[key]
        eligible = _eligible(info, arm, reason)
        required = {"original", "assisted"} | ({"control", "exploratory"} if eligible else set())
        require(set(row) == required, "Missing or unexpected measurements.")
        versions = [info[k] for k in ("revision", "merge") if info.get(k)]
        for version, before, after in zip(versions, row["original"], row["assisted"], strict=True):
            require(outcomes.is_hash(before), "Bad original digest.")
            require(
                (outcomes.is_hash(after) and after != before) if eligible else after is None,
                "Bad support digest.",
            )
            require(
                revisions.setdefault(version, (before, after)) == (before, after), "Inconsistent revision."
            )
        if not eligible:
            continue
        counts["eligible"] += 1
        prior = row["control"]
        trial = arm["trial"]
        require(
            not _stable(prior)
            and prior["statuses"] == ["error", "error"]
            and prior["readings"] == trial["observations"][0]
            and prior["receipt"] == trial["receipt"],
            "Bad strict control.",
        )
        current = row["exploratory"]
        require(current["receipt"] != prior["receipt"], "Unchanged receipt.")
        if _stable(current):
            counts["assisted_stable"] += 1
            counts["stable_" + current["statuses"][0]] += 1
            if trial["direct"] == ["yes", "yes"]:
                counts["stable_with_prior_input_votes"] += 1
    counts["revisions"] = len(revisions)
    counts["changed_revisions"] = sum(after is not None for before, after in revisions.values())
    counts["fresh_workers"] = 4 * counts["eligible"]
    return dict(sorted(counts.items()))


def card(rows):
    return {
        "schema": 1,
        "mode": "exploratory_version_files",
        "backend": "macos",
        "python": "3.12.14",
        "policy": digest(Path(checkout_support.__file__)),
        "audit": digest(Path(__file__)),
        "counts": summarize(rows),
        "cases": rows,
        "rows_sha256": contract.fingerprint(rows),
    }


def verify(payload):
    require(contract.fingerprint(payload) == contract.fingerprint(card(payload["cases"])), "Audit differs.")
    return payload["counts"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument(
        "--check", action="store_true", help="Verify public metadata without execution (default)."
    )
    commands.add_argument(
        "--run", action="store_true", help="Approve replay of eligible archived calls in macOS workers."
    )
    parser.add_argument("--workspace", type=Path, default=ROOT / ".work/flagship")
    parser.add_argument(
        "--output", type=Path, help="Save a new replay to a fresh file instead of comparing."
    )
    args = parser.parse_args()
    if args.output and not args.run:
        parser.error("--output requires --run")
    if args.run:
        result = card(replay(args.workspace))
        if args.output:
            save(args.output, result)
        else:
            require(result == get(CARD), "Fresh replay differs from the recorded sample.")
    else:
        result = get(CARD)
    print(json.dumps(verify(result), sort_keys=True))


if __name__ == "__main__":
    main()
