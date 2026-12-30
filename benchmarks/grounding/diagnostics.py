"""Explain incomplete runs without distributing private measurements.

A receipt commits to the outcomes and stability, not to the worker's explanation.
Derive coarse labels from both private attempts. The portable audit checks their
separate digest, coverage, and alignment with the archived measurements.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import re

from workbench import contract, experiment

from .outcomes import REPEATS, accepted, success, validate
from .study import HERE, digest, load, write

ARCHIVE = HERE / "diagnostics.json"
PIN = "c5ad2999186087a9724124742f7bf3dcf316ee270094dca3f9b79fcfa611e9f2"
GROUPS = "GHIJKLMNO"
READERS = {
    "": "GHIJKLMNO",
    "revised": "KLMN",
    "dev": "GH",
    "semantic": "GHIJ",
    "paired": "GHIJK",
    "claims": "GHIJKL",
    "app": "KL",
}
SUFFIX = {"": "", "dev": "2", "semantic": "7", "paired": "8", "claims": "9", "app": "app", "revised": "10"}

REASONS = {
    "Package import failed.": "import",
    "Unsupported return value.": "unsupported",
    "Probe could not complete.": "probe",
    "The indexed call is unavailable on the comparison.": "unavailable",
}
CODES = frozenset(REASONS.values()) | {"other", "disagreement"}


def paths():
    for section, groups in READERS.items():
        for group in groups:
            if group in GROUPS:
                yield HERE / section / group / "records.json", group + SUFFIX[section]


def label(side, expected):
    runs = side["attempts"]
    validate(
        len(runs) == REPEATS and contract.wire(experiment.summarize(runs, expected)) == contract.wire(side),
        "Inconsistent observation summary.",
    )
    if side["stable"]:
        return None
    if side["detail"] == "The two runs disagreed." and all(
        r["status"] in ("ok", "exception") for r in runs
    ):
        return "disagreement"
    codes = {REASONS.get(r.get("detail"), "other") for r in runs}
    # Do not imply a repeated setup problem from a single failed observation.
    return (
        codes.pop()
        if len(codes) == 1 and all(r["status"] not in ("ok", "exception") for r in runs)
        else "other"
    )


def derive(row, result):
    receipt = result["receipt"]
    snapshots = receipt["snapshots"]
    validate(
        receipt["sha256"]
        == row["receipt"]
        == contract.fingerprint({k: v for k, v in receipt.items() if k != "sha256"})
        and len(snapshots) == 2
        and receipt["verdict"] == result["verdict"] == row["verdict"] == "inconclusive",
        "Measurement and receipt disagree.",
    )
    labels = []
    for i, name in enumerate(("base", "target")):
        side = result[name]
        snap = snapshots[i]
        code = label(side, receipt["expected"])
        validate(
            side["stable"] is snap["stable"] is row["stable"][i]
            and side["matches"] is row["matches"][i]
            and snap["runs"] == REPEATS
            and contract.wire(side["outcome"]) == contract.wire(snap["outcome"]),
            "Different result or stability.",
        )
        labels.append(code)
    return labels


def regenerate(root):
    by_receipt = {}
    ledgers = {}
    for path, key in paths():
        ledgers[str(path.relative_to(HERE))] = digest(path)
        for row in load(path):
            if row["proposal"] is None or all(row["stable"]):
                continue
            validate(re.fullmatch("[0-9a-f]{16}", row["proposal"]), "Invalid proposal.")
            private = root / key / "measurements" / (row["proposal"] + ".json")
            labels = derive(row, load(private))
            validate(
                by_receipt.setdefault(row["receipt"], labels) == labels, "Conflicting repeated reasons."
            )
    return {"ledgers": ledgers, "reasons": dict(sorted(by_receipt.items()))}


def check(row, reasons):
    if not row["proposal"] or all(row["stable"]):
        validate(row["receipt"] not in reasons, "No blocked run here.")
        return
    labels = reasons.get(row["receipt"])
    validate(
        row["verdict"] == "inconclusive"
        and type(labels) is list
        and len(labels) == 2
        and all(
            (code is None if flag else code in CODES)
            for code, flag in zip(labels, row["stable"], strict=True)
        ),
        "Invalid run labels.",
    )


def stage(row, reasons):
    """One reason per issue, in the same order as the benchmark explorer."""
    if row["status"] != "ok":
        return row["status"]
    if not row["proposal"]:
        return "no_call"
    if any(op != "yes" for op, _ in row["votes"]):
        return "call_disputed"
    if row["scope"] == "open":
        return "no_answer"
    if not accepted(row):
        return "answer_disputed"
    if not all(row["stable"]):
        labels = set(reasons[row["receipt"]]) - {None}
        return next(iter(labels)) if len(labels) == 1 else "multiple"
    if not row["verified"]:
        return "replay"
    if not success(row):
        return "no_fail_pass"
    return "narrow" if row["scope"] in {"property", "display", "non-null"} else "full"


def audit():
    validate(digest(ARCHIVE) == PIN, "Diagnostic archive changed.")
    packet = load(ARCHIVE)
    validate(
        set(packet) == {"ledgers", "reasons"}
        and packet["ledgers"] == {str(p.relative_to(HERE)): digest(p) for p, _ in paths()},
        "Different benchmark ledgers.",
    )
    reasons = packet["reasons"]
    required = set()
    for path, _ in paths():
        for row in load(path):
            check(row, reasons)
            if row["proposal"] and not all(row["stable"]):
                required.add(row["receipt"])
    validate(set(reasons) == required, "Extra or missing explanations.")
    totals = {}
    for group in GROUPS:
        section, arm = (
            ("claims", "repo-v9") if group in "GHIJ" else ("revised" if group in "KLMN" else "", "repo-v10")
        )
        folder = HERE / section / group
        rows = [r for r in load(folder / "records.json") if r["arm"] == arm]
        counts = Counter(stage(r, reasons) for r in rows)
        summary = load(folder / "summary.json")
        score = summary["arms"][arm]
        validate(
            counts.total() == summary["reports"]
            and counts["full"] == score["direct_or_exception"]
            and counts["full"] + counts["narrow"] == score["success"],
            "Scoring mismatch.",
        )
        totals[group] = counts
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-root", type=Path, help="Recompute labels from local measurements.")
    parser.add_argument("--out", type=Path, help="Write a new archive in a separate location.")
    args = parser.parse_args()
    if args.out and not args.private_root:
        parser.error("--out requires --private-root")
    if args.private_root:
        generated = regenerate(args.private_root)
        if args.out:
            write(args.out, generated)
            print(digest(args.out))
            return
        validate(generated == load(ARCHIVE), "Worker reports disagree with diagnostics.")
    for group, counts in audit().items():
        print(group, counts.total(), dict(sorted(counts.items())))


if __name__ == "__main__":
    main()
