"""Post-study review of the *report*, kept separate from prediction judgments."""

from __future__ import annotations

from collections import Counter
import json
import re

from .outcomes import validate
from .study import HERE, digest, load

PATH = HERE / "setup/report-fit-N.json"
PIN = "734419d9830586e6707ea6e0e68a21b1861d399605082f72cb73fd12bb3ec8b8"
KEYS = ("input", "bounded", "answer")


def summarize(rows, labels):
    validate(
        [r["case"] for r in rows] == labels and len(set(labels)) == len(labels),
        "Missing, repeated or reordered report.",
    )
    counts = {key: Counter() for key in KEYS}
    for row in rows:
        validate(set(row) == {"case", *KEYS}, "Unexpected report data.")
        for key in KEYS:
            votes = row[key]
            validate(
                type(votes) is list
                and len(votes) == 2
                and all(v in ("yes", "no", "unclear") for v in votes),
                "Invalid independent ratings.",
            )
            counts[key][votes[0] if votes[0] == votes[1] else "disagree"] += 1
        validate(
            all(a != "yes" or b == "yes" for a, b in zip(row["bounded"], row["input"], strict=True)),
            "A literal example needs a concrete input.",
        )

    def jointly(*keys):
        return [r["case"] for r in rows if all(r[k] == ["yes", "yes"] for k in keys)]

    return dict(
        reports=len(rows),
        agreement=counts,
        input_with_requirement=jointly("input", "answer"),
        simple_with_requirement=jointly("bounded", "answer"),
    )


def audit():
    validate(not PATH.is_symlink() and digest(PATH) == PIN, "Report review changed.")
    data = load(PATH)
    cases = HERE / "N/cases.json"
    validate(
        data["schema"] == "still-broken.report-review/1"
        and data["retrospective"] is True
        and data["planner_blind"] is True
        and digest(cases) == data["cases"]
        and len(data["review_hashes"]) == len(set(data["review_hashes"])) == 2
        and all(re.fullmatch("[0-9a-f]{64}", h) for h in data["review_hashes"]),
        "Different sample or protocol.",
    )
    return summarize(data["rows"], [row["case"] for row in load(cases)])


if __name__ == "__main__":
    print(json.dumps(audit()))
