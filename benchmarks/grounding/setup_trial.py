"""Audit retrospective setup changes. These runs never earn strict credit.

Each entry retains the exact exploratory receipt. Bind its snapshots to the
published first-attempt pair, its operation to the original anonymous packet
and its test to the same file hash. No network, checkouts or models required.
"""

from __future__ import annotations

from collections import defaultdict, Counter
import json

from workbench import checks, experiment, check_privacy, contract
from .outcomes import accepted, validate, scope
from .study import HERE, load, digest

PATH = HERE / "setup" / "diagnostics.json"
PIN = "082a8bd4a23bd80a9a7956bf083b285b3b2ee6b54665ddfdddb53365e2643714"


def _hash(receipt):
    return contract.fingerprint({k: v for k, v in receipt.items() if k != "sha256"})


def _audit(item, row, case, *, arm="repo-v8"):
    key = item["case"]
    validate(
        key == case["case"] == row["case"]
        and row["arm"] == arm
        and row["decision"] == item["decision"]
        and row["receipt"] == item["strict_receipt"]
        and row["verdict"] == "inconclusive"
        and item["accepted"] is accepted(row),
        "Different strict result or decision.",
    )
    receipt = item["receipt"]
    measurement = receipt["measurement"]
    support = receipt["compatibility"]
    validate(
        receipt["schema"] == "still-broken.exploratory/1"
        and receipt["sha256"] == _hash(receipt)
        and measurement["sha256"] == _hash(measurement)
        and measurement["test_sha256"]
        == (None if measurement["verdict"] == "inconclusive" else row["artifact"]),
        "Different exploratory setup, observations or test.",
    )
    expected = measurement["expected"]
    spec = measurement["spec"]
    check_privacy.operation(spec, expected)
    call = spec["expression"] if "expression" in spec else contract.call_text(spec)
    answer = contract.format_outcome(expected) if expected is not None else None
    validate(
        measurement["schema"] == (checks.SCHEMA if "expression" in spec else experiment.SCHEMA)
        and scope(call, expected) == row["scope"]
        and contract.fingerprint([key, call, answer])[:16] == row["proposal"],
        "Operation or expectation changed.",
    )
    configs = []
    sides = []
    for snap, name, field in zip(
        measurement["snapshots"], ("base", "target"), ("before_digest", "after_digest"), strict=True
    ):
        config = support[name]
        outcome = snap["outcome"]
        check_privacy.outcome(outcome)
        ok = snap["stable"]
        validate(
            config["original_digest"] == case[field]
            and config["caveated"] is True
            and config["digest"] == snap["digest"] != case[field]
            and snap["backend"] == "macos"
            and snap["runs"] == 2
            and ok is (outcome is not None),
            "Wrong setup or incompatible snapshot.",
        )
        configs.append(
            {k: v for k, v in config.items() if k not in ("digest", "original_digest", "diagnostics")}
        )
        matches = contract.matches(outcome, expected) if ok and expected is not None else None
        sides.append(dict(stable=ok, matches=matches, outcome=outcome))
    validate(configs[0] == configs[1], "Base and target used different setup options.")
    label = experiment.classify(*sides)
    replay = [s["test"] for s in measurement["snapshots"]]
    want = (
        [None, None]
        if label == "inconclusive" or expected is None
        else ["pass" if s["matches"] else "fail" for s in sides]
    )
    validate(
        label == measurement["verdict"] and replay == want,
        "Status does not match observations or replay.",
    )
    return dict(
        case=key,
        config=contract.fingerprint(configs[0]),
        verdict=label,
        supported=item["accepted"] and label == "changed_to_expected" and replay == ["fail", "pass"],
        call=call,
        expected=answer,
        scope=row["scope"],
    )


def audit():
    validate(not PATH.is_symlink() and digest(PATH) == PIN, "Exploratory records changed.")
    data = load(PATH)
    cases = {}
    decisions = {}
    for group in "GHIJ":
        root = HERE / "paired" / group
        cases.update({r["case"]: r for r in load(root / "cases.json")})
        decisions.update({r["case"]: r for r in load(root / "records.json") if r["arm"] == "repo-v8"})
    records = [_audit(r, decisions[r["case"]], cases[r["case"]]) for r in data]
    validate(len({(r["case"], r["config"]) for r in records}) == len(data), "Repeated configuration.")
    return records


def summary():
    records = audit()
    outcomes = defaultdict(set)
    for r in records:
        outcomes[r["case"]].add(r["verdict"])
    successes = [r for r in records if r["supported"]]
    return dict(
        configurations=len(records),
        cases=len(outcomes),
        results=Counter(r["verdict"] for r in records),
        supported_configurations=len(successes),
        supported_cases=sorted({r["case"] for r in successes}),
        version_sensitive=sorted(k for k, s in outcomes.items() if len(s) > 1),
    )


if __name__ == "__main__":
    print(json.dumps(summary(), indent=2))
