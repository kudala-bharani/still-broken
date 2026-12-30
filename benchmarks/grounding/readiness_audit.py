"""Retrospective audit of source-only warnings, separate from prediction scores.

Inspect the operation chosen by each sample's final reader. Include every call,
even without an assertion or a positive judgment. Do not run upstream code.
The UI can only see the prepared call and two indexed snapshots. Only the
offline scorer joins these clues to measurements from the original studies.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from workbench import index, service
from . import diagnostics
from .outcomes import validate
from .study import HERE, digest, load, write

PINS = {
    "G": "3a44cacbd21ddc48a4eb7359a86a8cfe5745ce4c8204638eb3106879d3a4f282",
    "H": "c2771117a5e66aec9ae1f237ed6ec2bc51efb9b0a3cff36e398eefc45fe1ffc0",
    "I": "8f2aad29ad0183bdbec62f23dfd0103928da52f67e920cd42905e15877ee9b93",
    "J": "da93f981cebdc82cbe0b1348c7b49bf0f14fd6a465a2d5646d34a8f8cb4296c6",
    "K": "a90f518dc59aed3cd8bd936cb9de44b318fcdd7968cbcf67640749af2eba3de1",
    "L": "90f7646cac2d087572c73dca5bdbe5a9874e6c01e1283b0be082bf697bc72eff",
    "M": "bba7d9c33d1f3c7f087237dc578aa537d7bb08242a62a60f5d37740cd8eceeb1",
    "N": "1f7f069f8dba1eebbfbefcd6dc40144d89926c3441716011f0d93c2907b40450",
    "O": "afee93556522ae5b3e0caed6ca3e8a11ce9e3be6d7da0d84e5c7c733bec01da4",
}
KINDS = {"dependency", "module", "metadata", "root", "identical"}


def source(group):
    if group in "GHIJ":
        return HERE / "claims" / group, "repo-v9", group + "9"
    if group in "KLMN":
        return HERE / "revised" / group, "repo-v10", group + "10"
    validate(group == "O", "Unknown group.")
    return HERE / group, "repo-v10", group


def proposals(group):
    folder, reader, _ = source(group)
    return [r for r in load(folder / "records.json") if r["arm"] == reader and r["proposal"]]


def warnings(project, spec, expected):
    """Use the real preview API without requesting approval or running the call."""
    app = service.Service(project, with_model=False, backend="none")
    try:
        preview = service.draft(app.catalog, spec, expected)
        ticket = app.dispatch(dict(op="prepare", **{k: preview[k] for k in ("call", "literal", "kind")}))
        validate(
            ticket["test"] == preview["test"] and ticket["call"] == preview["call"], "Changed preview."
        )
        items = app.dispatch(dict(op="setup", ticket=ticket["ticket"]))["items"]
        validate(app.dispatch(dict(op="activity"))["totals"]["submitted"] == 0, "Unexpected job.")
        return [
            sorted({item["kind"] for item in items if item["side"] in (side, "both")})
            for side in ("base", "target")
        ]
    finally:
        app.close()


def generate(group, root):
    folder, _, work = source(group)
    cases = {r["case"]: r for r in load(folder / "cases.json")}
    result = {}
    for row in proposals(group):
        key = row["case"]
        issue = cases[key]
        data = load(root / work / "measurements" / (row["proposal"] + ".json"))
        receipt = data["receipt"]
        validate(
            receipt["sha256"] == row["receipt"]
            and service.fingerprint({k: v for k, v in receipt.items() if k != "sha256"}) == row["receipt"],
            "Different receipt.",
        )
        snapshots = [
            index.scan(root / group / "trees" / issue[side] / issue["url"].split("/")[4])
            for side in ("base", "merge")
        ]
        validate(
            [s.digest for s in snapshots] == [s["digest"] for s in receipt["snapshots"]], "Source changed."
        )
        project = service.Project(*snapshots, False, key, "Before", "After")
        result[key] = warnings(project, receipt["spec"], receipt["expected"])
    return {"records": digest(folder / "records.json"), "checks": result}


def summarize(rows, reasons, alerts):
    """Count by issue. Report the actual overlap and alerts on stable cases."""
    validate(set(alerts) == {r["case"] for r in rows}, "Unaccounted case.")
    counts = Counter()
    for row in rows:
        clues = alerts[row["case"]]
        validate(
            len(clues) == 2 and all(v == sorted(set(v)) and set(v) <= KINDS for v in clues),
            "Unknown setup clue.",
        )
        blocked = reasons.get(row["receipt"], [None, None])
        validate([s is None for s in blocked] == row["stable"], "Different worker evidence.")
        hit = any(
            code == "import" and set(hints) - {"identical"}
            for code, hints in zip(blocked, clues, strict=True)
        )
        warning = any(set(hints) - {"identical"} for hints in clues)
        counts["calls"] += 1
        counts["import_failed"] += int("import" in blocked)
        counts["warned"] += int(warning)
        counts["overlap"] += int(hit)
        counts["stable"] += int(all(row["stable"]))
        counts["stable_warned"] += int(warning and all(row["stable"]))
        counts["same_files"] += int("identical" in clues[0])
    return counts


def audit():
    diagnostics.audit()
    reasons = load(diagnostics.ARCHIVE)["reasons"]
    result = {}
    for group, pin in PINS.items():
        path = HERE / "setup" / f"readiness-{group}.json"
        validate(digest(path) == pin, "Setup warning records changed.")
        packet = load(path)
        folder, _, _ = source(group)
        validate(packet["records"] == digest(folder / "records.json"), "Different prediction study.")
        result[group] = summarize(proposals(group), reasons, packet["checks"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path)
    parser.add_argument("--groups", default="".join(sorted(PINS)))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.local:
        for group in args.groups:
            packet = generate(group, args.local)
            name = f"readiness-{group}.json"
            if args.out:
                write(args.out / name, packet)
                print(group, digest(args.out / name), flush=True)
            else:
                validate(load(HERE / "setup" / name) == packet, "Local setup clues changed.")
    if not args.out:
        for group, counts in audit().items():
            print(group, dict(counts))


if __name__ == "__main__":
    main()
