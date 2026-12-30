#!/usr/bin/env python3
"""Audit and package all sixteen original drafts, including unsuccessful attempts."""

from __future__ import annotations
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from benchmarks.grounding import claim_trial, original_reader, original_recovery as assisted  # noqa: E402
from benchmarks.grounding import wheel_recovery  # noqa: E402
from benchmarks.grounding.outcomes import validate, success, scope  # noqa: E402
from benchmarks.grounding.study import HERE, load, digest  # noqa: E402
from workbench import contract, check_privacy  # noqa: E402

FIRST = HERE / "setup/first-drafts.json"
PIN = "5cecfa4bb3dca2fe58de7bbbc822ce7197151da1f59e495a23108d1294bb5bd6"
OUT = ROOT / "dist/Still Broken - Original 16.zip"
PREFIX = "Still Broken - Original 16/"


def _check(draft, row, case, extra):
    receipt = draft["receipt"]
    spec = receipt["spec"]
    want = receipt["expected"]
    check_privacy.operation(spec, want)
    call = spec["expression"] if "expression" in spec else contract.call_text(spec)
    value = contract.format_outcome(want)
    clean = success(row)
    validate(
        row["case"] == draft["case"] == case["case"]
        and row["arm"] == "repo-v9"
        and row["votes"] == [["yes", "yes"]] * 2
        and draft["success"] is clean
        and draft["scope"] == row["scope"] == scope(call, want)
        and call == draft["call"]
        and value == draft["expected"]
        and row["proposal"] == contract.fingerprint([row["case"], call, value])[:16],
        "Unexpected first draft.",
    )
    file = draft["test"]
    checksum = sha256(file["source"].encode()).hexdigest()
    validate(
        checksum == row["artifact"] == file["sha256"]
        and file["filename"] == f"test_regression_{checksum[:12]}.py"
        and receipt["sha256"] == row["receipt"] == assisted._hash(receipt)
        and receipt["verdict"] == row["verdict"] == ("changed_to_expected" if clean else "inconclusive")
        and receipt["test_sha256"] == (checksum if clean else None),
        "Test or measured evidence changed.",
    )
    validate(
        bool(extra) != clean and draft["assisted"] == (extra["id"] if extra else None),
        "Assisted evidence does not match the case.",
    )
    if extra:
        validate(
            extra["case"] == case["case"]
            and extra["primary"]
            and (file == extra["test"]) == (case["case"] != "G13"),
            "Unexpected change to a first draft.",
        )
    for view, key, test in zip(
        receipt["snapshots"], ("before_digest", "after_digest"), row["replay"], strict=True
    ):
        check_privacy.outcome(view["outcome"])
        validate(
            view["digest"] == case[key]
            and view["stable"] is clean
            and view["test"] == test
            and view["backend"] == "macos"
            and view["runs"] == 2,
            "First draft has different execution evidence.",
        )


def entries():
    assisted.audit()
    root = HERE / "claims/G"
    result = claim_trial.audit(root, "G")
    validate(
        result["reports"] == 16
        and result["arms"]["repo-v9"]["success"] == 11
        and not FIRST.is_symlink()
        and digest(FIRST) == PIN,
        "Unexpected study.",
    )
    cases = load(root / "cases.json")
    rows = {r["case"]: r for r in load(root / "records.json") if r["arm"] == "repo-v9"}
    additions = {r["case"]: r for r in assisted.read()["records"] if r["primary"]}
    out = {}
    for draft, case in zip(load(FIRST), cases, strict=True):
        key = case["case"]
        extra = additions.get(key)
        _check(draft, rows[key], case, extra)
        out[key] = dict(
            issue=case["url"],
            base=case["base"],
            merge=case["merge"],
            first=draft,
            followup=extra,
            note=assisted.LABELS.get(key),
        )
    return out


def _encoded(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


DETAILS = HERE / "drafts/assisted.json"

_EXPLAIN = {
    "G05": (
        "A missing dependency",
        "Both checkouts needed Unidecode to import the package. Installing the pinned 1.4.0 wheel in the isolated runner let the same test run. Version 0.04.20 gave the same result.",
    ),
    "G13": (
        "A different import root and assertion",
        "The library lives under src. We opened the package directory and rewrote the test by hand to check whether this file URL is accepted. The old version returned a failure object rather than a Boolean.",
    ),
    "G14": (
        "Missing package metadata",
        "The isolated runner supplied temporary package version metadata and mypy_extensions 1.1.0. The same assertion caught the missing comment marker. Version 1.0.0 gave the same result.",
    ),
    "G15": (
        "The fix was already present",
        "With temporary metadata and a dependency, the test passed on both benchmark revisions. We went back 105 commits to the revision cited in the issue. It failed there. This comparison cannot establish which pull request fixed the bug.",
    ),
    "G16": (
        "Two oversized dictionaries",
        "The original dictionary files exceeded the source limit. Reading both files intact exceeded the worker memory limit. We generated smaller Python modules with the same dictionary entries. The test stayed the same, but the source bytes changed.",
    ),
}


def followups():
    """Small browser projection. Keep the recorded receipt bytes separate from JS number formatting."""

    def view(data, base):
        receipt = data["receipt"]
        m = receipt.get("measurement", receipt)
        outcome = m["snapshots"][0]["outcome"]
        return dict(
            base=base,
            call=data["call"],
            expected=data["expected"],
            before=contract.format_outcome(outcome) if outcome is not None else None,
            test=data["test"],
            receipt=_encoded(receipt).decode(),
        )

    out = {}
    for key, row in entries().items():
        extra = row["followup"]
        if not extra:
            continue
        title, detail = _EXPLAIN[key]
        out[key] = dict(
            issue=row["issue"],
            title=title,
            detail=detail,
            merge=row["merge"],
            first=view(row["first"], row["base"]),
            assisted=view(extra, extra["base"]),
        )
    validate(out.keys() == _EXPLAIN.keys(), "Unexpected assisted case IDs.")
    # The separate pyexcel case is included only in the browser projection.
    data = wheel_recovery.read()
    item = next(r for r in data["records"] if r["primary"])
    case = next(c for c in load(HERE / "revised/K/cases.json") if c["case"] == item["case"])
    out[item["case"]] = dict(
        issue=case["url"],
        title="Two missing dependencies",
        detail=wheel_recovery.NOTE
        + " The earlier revision sorted the names. The fix kept the order supplied by the caller. A third declared dependency, texttable, was unnecessary for this operation.",
        merge=item["merge"],
        first=view(dict(item, receipt=data["strict"]), item["base"]),
        assisted=view(item, item["base"]),
    )
    return out


def files():
    results = entries()
    history = original_reader.audit()
    titles = load(HERE / "G/notes.json")
    files = {}
    lines = [
        "# Still Broken? · The original 16 tests",
        "",
        "These are development examples. The original reader found 15 calls and one disputed answer. No test verified a change. The new local reader drafted a check for each report before execution. Two AI reviewers accepted all 16 calls and assertions.",
        "",
        "**Eleven tests failed before and passed after the linked change under the original constraints.** Seven checked the requested result, including a collected list or a final method result. Three checked displayed lines. One checked only that parsing returned a value.",
        "",
        "Five runs could not import their package. Their first tests have an inconclusive receipt. Follow-up investigations reproduced each failure with help. Four kept the same test. G13 changed the assertion. G15 also changed the starting commit, so the comparison cannot isolate the effect of the linked pull request. None of the follow-ups earn benchmark credit.",
        "",
        "## Why the original reader scored zero",
        "",
        "In nine reports the model selected an example but the reader never established a result. Five proposed values were removed. One disputed assertion came from a literal rule, and both attempts at a final call were invalid on the remaining report.",
        "",
        "A diagnostic replay recovered all five removed values. Accepting them would have exposed two changes. On both number translations the recovered value generated the same file and receipt as the new reader. The other three stopped before a usable comparison. These later checks do not change either score.",
        "",
        "## How to inspect a case",
        "",
        "Each folder has a `first` draft, receipt and metadata. A separate `assisted` folder holds the selected follow-up when available. Use `experiments.json` to inspect the other setups, including unsuccessful runs. The original GitHub report and exact revisions are linked in `case.json`. Tests are standalone Python unittest files that import third-party code. Read them first. Run only in an isolated environment with the intended revision and dependencies. This archive omits package sources, model weights and issue bodies.",
        "",
        "The Still Broken workbench can replay strict successes with `python3.12 -IBS scripts/replay_prediction.py G02 --open`. It checks identical v8 test bytes and receipts. On the original local machine, `python3.12 -IBS scripts/replay_assisted.py G15 --open` opens the historical comparison. Choose the case ID you want.",
        "",
        "| Case | Report | Original reader | Revised first test | Follow-up |",
        "|---|---|---|---|---|",
    ]
    for key, item in results.items():
        draft = item["first"]
        details = {k: v for k, v in item.items() if k not in ("first", "followup")}
        details["original_reader"] = history[key]
        for tag, example in (("first", draft), ("assisted", item["followup"])):
            if not example:
                continue
            details[tag] = {k: v for k, v in example.items() if k not in ("receipt", "test")}
            details[tag].update(file=example["test"]["filename"], test_sha256=example["test"]["sha256"])
            files[f"{key}/{tag}/" + example["test"]["filename"]] = example["test"]["source"].encode()
            files[f"{key}/{tag}/receipt.json"] = _encoded(example["receipt"])
        files[f"{key}/case.json"] = _encoded(details)
        label = "Fail → pass" if draft["success"] else "Inconclusive"
        lines.append(
            f"| {key} | [{titles[key][0]}]({item['issue']}) | {history[key]['explanation']} | {label} | {item['note'] or '—'} |"
        )
    files["README.md"] = ("\n".join(lines) + "\n").encode()
    files["experiments.json"] = assisted.PATH.read_bytes()
    files["SHA256SUMS"] = "".join(
        f"{sha256(v).hexdigest()}  {k}\n" for k, v in sorted(files.items())
    ).encode()
    return files


def verify(path, data):
    with ZipFile(path) as z:
        validate(
            z.namelist() == [PREFIX + n for n in sorted(data)],
            "Missing, duplicate or unexpected case files.",
        )
        for key, expected in data.items():
            meta = z.getinfo(PREFIX + key)
            validate(meta.file_size == len(expected) and z.read(meta) == expected, "Changed case file.")


def build(path=OUT):
    data = files()
    path.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        interim = Path(temp) / "drafts.zip"
        with ZipFile(interim, "x") as z:
            for key, value in sorted(data.items()):
                row = ZipInfo(PREFIX + key, (2026, 1, 1, 0, 0, 0))
                row.create_system = 3
                row.external_attr = 0o100644 << 16
                z.writestr(row, value, compress_type=ZIP_DEFLATED)
        verify(interim, data)
        interim.replace(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    p.add_argument(
        "--export", action="store_true", help="Create local inspector data for the assisted cases."
    )
    p.add_argument("--audit", action="store_true", help="Verify the evidence without a ZIP.")
    a = p.parse_args()
    if a.export:
        from benchmarks.grounding.study import write

        write(DETAILS, followups())
        print(digest(DETAILS))
    elif a.audit:
        files()
        validate(load(DETAILS) == followups(), "The assisted case inspector differs from its evidence.")
    elif a.check:
        verify(OUT, files())
    else:
        build()
    print("Verified 16 original drafts and five original follow-ups.")
