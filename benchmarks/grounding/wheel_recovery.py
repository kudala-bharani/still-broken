"""Check the pyexcel dependency follow-up without changing any first result."""

from hashlib import sha256

from workbench import contract
from .outcomes import validate
from .setup_trial import _audit, _hash
from .study import HERE, digest, load

PATH = HERE / "setup/sheet-order.json"
PIN = "ea1d238752b47a81e0e33c4d8c1e979e5803fae5498d6af82a131c2e1cd5a249"
TITLE = "Preserve sheet order"
NOTE = "The same test failed before the change and passed afterward once the runner could import lml and pyexcel-io. Both were needed for this call."


def check(data, row, case):
    original = data["strict"]
    items = data["records"]
    validate(
        data["schema"] == "still-broken.wheel-recovery/1"
        and data["strict_credit"] is False
        and case["case"] == row["case"] == "K08"
        and not row["verified"]
        and original["sha256"] == row["receipt"] == _hash(original)
        and original["verdict"] == "inconclusive"
        and original["test_sha256"] is None
        and [s["digest"] for s in original["snapshots"]] == [case["before_digest"], case["after_digest"]]
        and len(items) == 2,
        "Unexpected first attempt or setup count.",
    )
    for count, item in enumerate(items, 2):
        result = _audit(
            dict(item, decision=item["strict_decision"], accepted=True), row, case, arm="repo-v10"
        )
        test = item["test"]
        body = sha256(test["source"].encode()).hexdigest()
        measurement = item["receipt"]["measurement"]
        wheels = item["receipt"]["compatibility"]["base"]["wheels"]
        validate(
            item["id"] == f"K08-{count}-wheels"
            and item["primary"] is (count == 2)
            and item["mode"] == "wheels"
            and item["reported"] is False
            and item["base"] == case["base"]
            and item["merge"] == case["merge"]
            and body == test["sha256"] == row["artifact"]
            and test["filename"] == f"test_regression_{body[:12]}.py"
            and result["supported"]
            and result["call"] == item["call"]
            and result["expected"] == item["expected"]
            and all(
                contract.wire(original[k]) == contract.wire(measurement[k]) for k in ("spec", "expected")
            )
            and len(wheels) == count
            and wheels[:2] == items[0]["receipt"]["compatibility"]["base"]["wheels"],
            "The file, source, configuration or assertion changed.",
        )
    controls = data["controls"]
    validate(
        [c["omitted"] for c in controls] == [w["filename"] for w in wheels]
        and all(c["replay"] == [None, None] and c["verdict"] == "inconclusive" for c in controls[:2])
        and controls[2]["receipt"] == items[0]["receipt"]["sha256"]
        and controls[2]["replay"] == ["fail", "pass"]
        and controls[2]["verdict"] == "changed_to_expected",
        "Wheel controls do not match the selected setup.",
    )


def read():
    validate(not PATH.is_symlink() and digest(PATH) == PIN, "Changed dependency evidence.")
    data = load(PATH)
    root = HERE / "revised/K"
    (case,) = (c for c in load(root / "cases.json") if c["case"] == "K08")
    (row,) = (r for r in load(root / "records.json") if r["case"] == "K08" and r["arm"] == "repo-v10")
    check(data, row, case)
    return data
