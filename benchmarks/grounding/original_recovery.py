"""Verify the later investigations into the five remaining G failures.

These are deliberately retrospective. Never add them to first-attempt scores.
"""

from __future__ import annotations
from collections import Counter
from hashlib import sha256
import json
import re

from workbench import check_privacy, checks, contract, experiment
from .outcomes import validate
from .study import HERE, digest, load
from .setup_trial import _hash

PATH = HERE / "setup/original.json"
PIN = "c95b5e96cf1634866bb1f6d5fc6a707648c8df53308b8c9f930b280bede32044"
REPORTED = "c85a44fd9f27881ce16b7fa10a833afdf8d919ec"
SOURCE = "5fc7ec179831ff7eed34863fbd8c4ea3459adbd8c3863e1e4013279218002853"
LABELS = {
    "G05": "Added a pinned Unidecode wheel. The proposed assertion stayed the same.",
    "G13": "Opened the package directory and checked whether the URL is accepted. The assertion uses an explicit Boolean comparison.",
    "G14": "Added a pinned mypy_extensions wheel and temporary package version metadata. The proposed assertion stayed the same.",
    "G15": "The benchmark pair already sorted the example. This diagnostic starts at the earlier revision named in the issue and adds temporary package metadata and a dependency.",
    "G16": "Rebuilt two oversized dictionaries from smaller generated modules. The data came from the recorded revisions. The generated source bytes differ.",
}
COUNTS = {"G05": 2, "G13": 1, "G14": 2, "G15": 16, "G16": 2}


def read():
    validate(not PATH.is_symlink() and digest(PATH) == PIN, "Assisted examples changed.")
    return load(PATH)


def _check(item, decision, case):
    key = item["case"]
    receipt = item["receipt"]
    alternate = item["reported"]
    m = receipt.get("measurement", receipt)
    validate(
        key in LABELS
        and key == decision["case"] == case["case"]
        and decision["verdict"] == "inconclusive"
        and decision["arm"] == "repo-v8"
        and decision["decision"] == item["strict_decision"]
        and decision["receipt"] == item["strict_receipt"]
        and item["merge"] == case["merge"]
        and type(alternate) is bool
        and (not alternate or key == "G15")
        and item["base"] == (REPORTED if alternate else case["base"]),
        "Different study case or revisions.",
    )
    validate(
        receipt["sha256"] == _hash(receipt) and m["sha256"] == _hash(m), "Measurement or setup changed."
    )
    expected = m["expected"]
    spec = m["spec"]
    check_privacy.operation(spec, expected)
    call = spec["expression"] if "expression" in spec else contract.call_text(spec)
    test = item["test"]
    body = sha256(test["source"].encode()).hexdigest()
    validate(
        m["schema"] == (checks.SCHEMA if "expression" in spec else experiment.SCHEMA)
        and call == item["call"]
        and contract.format_outcome(expected) == item["expected"]
        and body == test["sha256"]
        and test["filename"] == f"test_regression_{body[:12]}.py"
        and (key not in ("G05", "G14") or body == decision["artifact"])
        and m["test_sha256"] == (None if m["verdict"] == "inconclusive" else body),
        "Wrong assertion, recorded test or output.",
    )
    if key == "G13":
        validate(m is receipt and call.endswith(" is True"), "Wrong manual check.")
    else:
        validate(receipt["schema"] == "still-broken.exploratory/1", "Missing setup disclosure.")
    sides = []
    for tag, view, field in zip(
        ("base", "target"), m["snapshots"], ("before_digest", "after_digest"), strict=True
    ):
        raw = SOURCE if alternate and tag == "base" else case[field]
        if key == "G13":
            validate(view["digest"] != raw, "Expected reopened source root.")
        else:
            setup = receipt["compatibility"][tag]
            validate(
                setup["original_digest"] == raw
                and setup["digest"] == view["digest"] != raw
                and setup["caveated"] is True,
                "Setup does not match the initial snapshot.",
            )
            if key == "G16":
                validate(
                    setup["mode"] == ("rendered_tables" if item["mode"] == "rendered" else "literal_tables")
                    and len(setup["tables"]) == 2
                    and bool(setup.get("derived")) == (item["mode"] == "rendered"),
                    "Missing dictionary evidence.",
                )
            else:
                validate(
                    len(setup["wheels"]) == 1
                    and setup["wheels"] == receipt["compatibility"]["base"]["wheels"]
                    and setup.get("distribution") == ("isort" if key in {"G14", "G15"} else None),
                    "Different support wheels or metadata.",
                )
        actual = view["outcome"]
        check_privacy.outcome(actual)
        stable = view["stable"]
        validate(
            stable is (actual is not None) and view["runs"] == 2 and view["backend"] == "macos",
            "Wrong repeated observation.",
        )
        sides.append(
            dict(
                stable=stable,
                outcome=actual,
                matches=contract.matches(actual, expected) if stable else None,
            )
        )
    verdict = experiment.classify(*sides)
    replay = [v["test"] for v in m["snapshots"]]
    target = (
        [None, None] if verdict == "inconclusive" else ["pass" if s["matches"] else "fail" for s in sides]
    )
    validate(
        verdict == m["verdict"]
        and replay == target
        and type(item["primary"]) is bool
        and (not item["primary"] or (verdict == "changed_to_expected" and replay == ["fail", "pass"])),
        "Observations and test results do not agree.",
    )
    return verdict


def audit():
    data = read()
    items = data["records"]
    validate(
        data["schema"] == "still-broken.assisted/1"
        and data["reported"] == REPORTED
        and re.fullmatch("[0-9a-f]{64}", data["archive"]),
        "Unexpected setup archive.",
    )
    cases = {r["case"]: r for r in load(HERE / "paired/G/cases.json")}
    original = {r["case"]: r for r in load(HERE / "paired/G/records.json") if r["arm"] == "repo-v8"}
    validate(
        Counter(r["case"] for r in items) == COUNTS
        and len({r["id"] for r in items}) == len(items)
        and Counter(r["case"] for r in items if r["primary"]) == Counter(LABELS.keys()),
        "Unexpected assisted examples.",
    )
    results = Counter(_check(r, original[r["case"]], cases[r["case"]]) for r in items)
    # For each earlier isort run hold the artifact and the fixed snapshot constant.
    pairs = {r["id"]: r for r in items}
    for r in items:
        if r["reported"]:
            control = pairs[r["id"].removesuffix("-reported").removesuffix("-code")]
            validate(
                control["test"] == r["test"]
                and control["receipt"]["compatibility"]["target"] == r["receipt"]["compatibility"]["target"]
                and control["receipt"]["measurement"]["verdict"] in ("matched", "inconclusive"),
                "Historical comparison changed more than the initial revision.",
            )
    for tag, field in (("base", "base"), ("target", "merge")):
        blobs = data["blobs"][cases["G16"][field]]
        rendered = pairs["G16-rendered"]["receipt"]["compatibility"][tag]
        raw = pairs["G16-tables"]["receipt"]["compatibility"][tag]
        validate(
            rendered["tables"] == raw["tables"]
            and rendered["literal_digest"] == raw["digest"]
            and {(b["path"], b["size"]) for b in blobs} == {(b["path"], b["bytes"]) for b in raw["tables"]}
            and all(b["type"] == "blob" and re.fullmatch("[0-9a-f]{40}", b["sha"]) for b in blobs),
            "Wrong dictionary revision or size.",
        )
    return dict(cases=len(COUNTS), configurations=len(items), results=results, strict_credit=0)


if __name__ == "__main__":
    print(json.dumps(audit(), sort_keys=True))
