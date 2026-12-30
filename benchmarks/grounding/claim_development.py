"""Reassemble the earlier votes for G–J development replays.

The historical v8 directories saved only the votes on new submissions. The
older shared judgments remain sealed in the two predecessor directories.
Unlike those four archives, K and L use a contemporaneous complete packet.
"""

from __future__ import annotations
import argparse
from pathlib import Path

from . import claim_trial, paired_trial, semantic_trial
from .outcomes import validate
from .study import digest, load


def read_votes(folder, name):
    validate(name in ("review-1.json", "review-2.json"), "Unexpected reviewer.")
    path = folder / name
    validate(digest(path) == load(folder / "reviews.json")["sha256"][name], "Changed archived votes.")
    rows = load(path)
    votes = {r["id"]: r for r in rows}
    validate(len(votes) == len(rows), "Duplicate archived vote.")
    return votes


def complete(reference, previous, initial, name):
    rows = {}
    for folder in (initial, previous, reference):
        received = read_votes(folder, name)
        paired_trial._same_votes(rows, received)
        rows.update(received)
    return rows


class Development(claim_trial.Study):
    def __init__(self, group, sample, out, lock, reference, trees, previous):
        validate(group in ("G", "H", "I", "J"), "Fresh reviews must cover the full packet.")
        self.previous = previous.resolve()
        validate(
            not out.resolve().is_relative_to(self.previous)
            and not self.previous.is_relative_to(out.resolve()),
            "Keep previous results separate.",
        )
        paired_trial.audit(semantic_trial._public(reference), previous, group, trees)
        super().__init__(group, sample, out, lock, reference, trees)

    def _sealed(self, stage, name):
        rows = super()._sealed(stage, name)
        if stage != "reviews" or name not in ("review-1.json", "review-2.json"):
            return rows
        available = complete(self.reference, self.previous, self.trees, name)
        required = super()._sealed("blinding", "blind.json")
        validate({r["id"] for r in required} <= available.keys(), "Missing archived votes.")
        return [available[p["id"]] for p in required]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("review", "run", "verify", "export"))
    p.add_argument("--group", choices=list("GHIJ"), required=True)
    for name in ("sample", "out", "lock", "reference", "trees", "previous"):
        p.add_argument("--" + name, type=Path, required=True)
    a = p.parse_args()
    trial = Development(a.group, a.sample, a.out, a.lock, a.reference, a.trees, a.previous)
    if a.stage == "review":
        print(len(trial.review()), "judgments.")
    elif a.stage in ("verify", "run"):
        trial.measure(execute=a.stage == "run")
    else:
        from unittest.mock import patch
        from . import next_trial

        with patch.object(next_trial, "summary", claim_trial.summary):
            next_trial.export(trial)
        print("Verified", claim_trial.audit(trial.out / "public", a.group)["reports"], "cases.")


if __name__ == "__main__":
    main()
