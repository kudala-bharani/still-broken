"""Portable audit and counterexamples for a strict paired success."""

from copy import deepcopy
import unittest

from benchmarks.grounding.outcomes import ARMS, scope, sign, success, summary
from benchmarks.grounding.study import packet_for


def record(arm, ok=True):
    return {
        "case": "X01",
        "arm": arm,
        "status": "ok",
        "decision": "f" * 64,
        "proposal": None if not ok else "a" * 16,
        "ms": 4,
        "turns": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "scope": "value" if ok else "open",
        "votes": [["yes", "yes"], ["yes", "yes"]] if ok else [],
        "stable": [ok, ok],
        "matches": [False, True] if ok else [None, None],
        "replay": ["fail", "pass"] if ok else [None, None],
        "verdict": "changed_to_expected" if ok else "abstain",
        "verified": ok,
        "artifact": "3" * 64 if ok else None,
        "receipt": "2" * 64 if ok else None,
    }


class PairedAudit(unittest.TestCase):
    def test_a_single_failure_of_any_gate_removes_credit(self):
        row = record(ARMS[1])
        self.assertTrue(success(row))
        for risk in (
            {"status": "model_error"},
            {"status": "late"},
            {"verified": False},
            {"artifact": None},
            {"replay": ["inconclusive", "pass"]},
            {"replay": ["pass", "pass"]},
            {"stable": [False, True]},
            {"matches": [None, True]},
            {"matches": [True, True]},
            {"votes": [["yes", "yes"], ["yes", "unclear"]]},
            {"votes": [["unclear", "yes"], ["yes", "yes"]]},
            {"verdict": "different"},
            {"proposal": None},
            {"scope": "open"},
        ):
            self.assertFalse(success(dict(row, **risk)), risk)

    def test_summary_is_paired_and_rejects_contradictory_shared_votes(self):
        cases = [dict(case="X01", repo="owner/ex")]
        records = [record(arm, arm != ARMS[0]) for arm in ARMS]
        result = summary(cases, records)
        self.assertEqual(result["paired"][ARMS[0]]["wins"], 1)
        self.assertEqual(result["paired"][ARMS[2]]["ties"], 1)
        self.assertEqual(result["arms"][ARMS[1]]["success"], 1)
        wrong = deepcopy(records)
        wrong[1]["votes"][0][0] = "no"
        for invalid in (
            wrong,
            records[:-1],
            records + [records[0]],
            [records[1], records[1], records[2]],
        ):
            with self.assertRaises(ValueError):
                summary(cases, invalid)

    def test_scope_preserves_narrow_checks(self):
        answer = {"status": "ok", "value": True}
        self.assertEqual(scope("str(a()).splitlines()", answer), "display")
        self.assertEqual(scope("api.parse(1) is not None", answer), "non-null")
        self.assertEqual(scope("api.parse(1).sql()", answer), "terminal")
        self.assertEqual(scope("api.read(1)", None), "open")
        self.assertEqual(
            scope("api.read(1)", {"status": "exception", "exception": "ValueError"}), "exception"
        )

    def test_sign_test_ties_and_one_sided_discordance(self):
        self.assertEqual(sign(3, 3), 1.0)
        self.assertEqual(sign(0, 0), 1.0)
        self.assertEqual(sign(6, 0), 0.03125)
        self.assertEqual(sign(1, 9), sign(9, 1))

    def test_review_packet_excludes_planner_names_retrieval_and_answer_locations(self):
        r = dict(
            case="X01",
            arm=ARMS[0],
            trace={"after": "private"},
            plan={"call": "a.f(2)", "expected": {"status": "ok", "value": "ß"}, "line": 44},
        )
        report = {"title": "Issue", "body": "Expected output"}
        packet = packet_for(r, report)
        self.assertEqual(packet, packet_for(dict(r, arm=ARMS[1]), report))
        self.assertEqual(set(packet), {"title", "body", "call", "expected", "id"})
        self.assertEqual(packet["expected"], "'ß'")
        self.assertNotEqual(packet["id"], packet_for(dict(r, case="X02"), report)["id"])
