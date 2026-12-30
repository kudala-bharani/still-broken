"""Score the four-arm evidence study using the frozen H decision rules."""

from __future__ import annotations

from unittest.mock import patch

from . import outcomes
from .outcomes import sign, validate

ARMS = ("repo-v4", "repo-v5", "repo-v6", "without-model")
CHALLENGER = "repo-v6"
_FIELDS = {
    "case",
    "arm",
    "status",
    "decision",
    "proposal",
    "ms",
    "turns",
    "input_tokens",
    "output_tokens",
    "votes",
    "scope",
    "stable",
    "matches",
    "verdict",
    "replay",
    "verified",
    "artifact",
    "receipt",
}


def _evidence(row):
    """Check the public projection of measurement._record, including abstentions."""
    validate(type(row) is dict and set(row) == _FIELDS, "Unexpected public record.")
    validate(
        all(type(row[k]) is list and len(row[k]) == 2 for k in ("matches", "replay", "stable"))
        and all(type(item) is bool for item in row["stable"])
        and all(item is None or type(item) is bool for item in row["matches"])
        and type(row["votes"]) is list
        and all(type(v) is list and len(v) == 2 for v in row["votes"]),
        "Malformed public result.",
    )
    proposed = row["proposal"] is not None
    expected = row["scope"] != "open"
    validate(
        proposed == (row["receipt"] is not None) and expected == (row["artifact"] is not None),
        "Missing or unexpected evidence.",
    )
    if not proposed:
        validate(row["verdict"] == "abstain" and row["stable"] == [False, False], "Bad abstention.")
        return
    validate(
        [item is not None for item in row["matches"]] == [expected and s for s in row["stable"]],
        "Missing or unexpected comparison.",
    )
    if not all(row["stable"]):
        allowed = {"inconclusive"}
    elif not expected:
        allowed = {"different", "unchanged"}
    else:
        replay = row["replay"]
        validate(None not in replay, "Missing test replay.")
        validate(
            all(
                check in ("inconclusive", "pass" if match else "fail")
                for match, check in zip(row["matches"], replay, strict=True)
            ),
            "Replay disagrees with observation.",
        )
        validate(row["verified"] == ("inconclusive" not in replay), "Replay verification disagrees.")
        allowed = (
            {
                (False, True): {"changed_to_expected"},
                (True, False): {"changed_away"},
                (True, True): {"matched"},
                (False, False): {"different", "missed"},
            }[tuple(row["matches"])]
            if row["verified"]
            else {"inconclusive"}
        )
    validate(row["verdict"] in allowed, "Verdict disagrees with reported observations.")


def summary(cases, records):
    """Keep H's row checks, shared-proposal consistency and all per-arm metrics."""
    try:
        for row in records:
            _evidence(row)
        # The frozen scorer reads its arm list at call time. Its pairwise comparison
        # specifically targets v5, so recompute the pairs from the strict success IDs.
        with patch.object(outcomes, "ARMS", ARMS):
            result = outcomes.summary(cases, records)
    except (KeyError, TypeError) as exc:
        raise ValueError("Malformed public ledger.") from exc
    count = result["reports"]
    result["paired"] = {}
    new = set(result["arms"][CHALLENGER]["success_ids"])
    for arm in ARMS:
        if arm == CHALLENGER:
            continue
        baseline = set(result["arms"][arm]["success_ids"])
        gained, lost = sorted(new - baseline), sorted(baseline - new)
        wins, losses = len(gained), len(lost)
        result["paired"][arm] = dict(
            wins=wins,
            losses=losses,
            ties=count - wins - losses,
            gained=gained,
            lost=lost,
            sign_p=sign(wins, losses),
            delta_points=round(100 * (wins - losses) / count, 2),
        )
    return result
