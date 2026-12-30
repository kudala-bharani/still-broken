"""Exercise the prospective comparison on invented values, including failure accounting."""

import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from benchmarks.repository import localize, outcomes, review, score, trial
from workbench import examples, index
from workbench.contract import Catalog
from workbench.evidence import parse_call


YES = ["yes", "yes"]
EMPTY = ["absent", "absent"]
LEFT = "1" * 64
RIGHT = "a" * 64


def row():
    return {
        "status": "ok",
        "need": None,
        "route": "literal",
        "elapsed_ms": 11,
        "usage": {k: 0 for k in outcomes.USAGE},
        "trial": {
            "execution": "1" * 64,
            "receipt": "2" * 64,
            "expected": RIGHT,
            "observations": [[LEFT, LEFT], [RIGHT, RIGHT]],
            "tests": ["fail", "pass"],
            "probes": 6,
            "elapsed_ms": 55,
            "direct": YES,
            "endorsement": YES,
            "symptom": YES,
            "post": None,
            "upstream": ["yes", "yes"],
        },
    }


def blind():
    data = row()
    candidate = data["trial"]
    candidate.update(expected=None, endorsement=EMPTY, tests=[], probes=4, upstream=["yes", "absent"])
    candidate["post"] = {
        "expected": RIGHT,
        "observations": [[LEFT, LEFT], [RIGHT, RIGHT]],
        "tests": ["fail", "pass"],
    }
    return data


class PublicRules(unittest.TestCase):
    def test_types_and_order(self):
        values = [1, 1.0, True, "1", None, {"x": 1, "y": 2}, {"y": 2, "x": 1}]
        tokens = [score.opaque({"status": "ok", "value": v}) for v in values]
        tokens.append(score.opaque({"status": "exception", "exception": "TypeError"}))
        self.assertEqual(len(set(tokens)), len(tokens))
        self.assertIsNone(outcomes.observed(tokens[:2]))

    def test_both_votes_and_repeats_required(self):
        data = row()
        scores = outcomes.decision(data, True)
        for key in ["primary", "red_green", "visible", "upstream_exact", "stable", "changed"]:
            self.assertTrue(scores[key])
        for field in ("direct", "endorsement", "symptom"):
            wrong = copy.deepcopy(data)
            wrong["trial"][field] = ["yes", "unclear"]
            if field == "endorsement":
                wrong["trial"]["post"] = blind()["trial"]["post"]
            s = outcomes.decision(wrong, True)
            self.assertFalse(s["visible"])
            self.assertTrue(s["stable"])
            self.assertEqual(s["primary"], field == "symptom")
            self.assertEqual(s["red_green"], field == "symptom")

    def test_no_oracle_credit_after_observation(self):
        data = blind()
        result = outcomes.decision(data, True)
        self.assertTrue(result["primary"] and result["characterized"])
        self.assertFalse(result["red_green"] or result["expectation"] or result["verified"])
        data["trial"]["post"]["observations"][1][1] = LEFT
        self.assertFalse(outcomes.decision(data, True)["characterized"])
        data["trial"]["post"]["expected"] = LEFT
        with self.assertRaises(ValueError):
            outcomes.decision(data, True)

    def test_missing_replays_and_unstable_observations(self):
        for left in ("api", "import", "unavailable", "timeout", "arguments", "unsupported", RIGHT):
            data = row()
            data["trial"].update(tests=[], symptom=[], observations=[[LEFT, left], [RIGHT, RIGHT]])
            score_ = outcomes.decision(data, True)
            self.assertFalse(score_["primary"] or score_["stable"] or score_["red_green"])
        data = row()
        data["trial"]["tests"] = ["pass", "pass"]
        with self.assertRaises(ValueError):
            outcomes.decision(data, True)
        data["trial"].update(tests=["fail", "inconclusive"], symptom=[])
        result = outcomes.decision(data, True)
        self.assertEqual(result["reason"], "replay")
        self.assertFalse(result["primary"])

    def test_unlinked_relevance_is_weaker_than_symptom(self):
        data = row()
        data["trial"].update(
            tests=["pass"], observations=[[RIGHT, RIGHT]], upstream=[], symptom=["no", "no"]
        )
        result = outcomes.decision(data, False)
        self.assertTrue(result["primary"])
        self.assertFalse(result["visible"] or result["red_green"])
        with self.assertRaises(ValueError):
            outcomes.decision(data, True)

    def test_no_truncation_of_denominator(self):
        rows = [row() for _ in range(5)]
        for status, r in zip(("ok", "step_limit", "worker_error", "withheld"), rows):
            del r["trial"]
            r["status"] = status
            r["elapsed_ms"] = None
        scores = [outcomes.decision(r, True) for r in rows]
        stats = outcomes.arm_stats(rows, scores)
        self.assertEqual((stats["total"], stats["primary"], stats["planner_errors"]), (5, 1, 1))
        self.assertEqual(stats["planner_ms"]["n"], 1)
        self.assertEqual(sum(stats["reason"].values()), 5)
        with self.assertRaises(ValueError):
            outcomes.aggregate([], {})

    def test_paired_wins_count_both_tie_types(self):
        data = [
            {"workbench": {"primary": a}, "other": {"primary": b}}
            for a, b in [(1, 0), (0, 1), (0, 1), (1, 1), (0, 0)]
        ]
        self.assertEqual(
            outcomes.paired(data, "other"), {"win": 1, "loss": 2, "tie": 2, "both": 1, "neither": 1}
        )

    def test_distinct_docs_and_exact_assertions(self):
        old = {"a": "title\nmiddle\nassert 42\nend", "b": "x\nx"}
        new = {"a": "start\ntitle\nmiddle\nassert 42\nend", "b": "x\nx"}
        self.assertEqual(localize.unchanged(old, new, "a", 4), 3)
        self.assertIsNone(localize.unchanged(old, new, "a", 1))
        self.assertIsNone(localize.unchanged(old, new, "b", 1))
        line = ["tests/test_one.py", 8, 10]
        pair = {"tests": ["tests/test_one.py"]}
        info = {"assertion": [["tests/test_one.py", 14]]}
        self.assertTrue(localize.hit(line, "tests", info, pair))
        self.assertFalse(localize.hit(line, "assertion", info, pair))


class PacketIntegrity(unittest.TestCase):
    def test_equivalent_aliases_group_without_reusing_execution(self):
        catalog = Catalog(index.scan(examples.FIXTURES / "before"))
        first = {"spec": parse_call("shiftlog.elapsed_minutes('10:00','12:00')", catalog), "expected": None}
        second = {
            "spec": parse_call("shiftlog.clock.elapsed_minutes(start='10:00',end='12:00')", catalog),
            "expected": None,
        }
        self.assertEqual(review.canonical(catalog, "a", first), review.canonical(catalog, "a", second))
        self.assertNotEqual(review.unique_id("a", first), review.unique_id("a", second))
        second["expected"] = {"status": "ok", "value": 120}
        self.assertNotEqual(review.canonical(catalog, "a", first), review.canonical(catalog, "a", second))
        self.assertNotEqual(review.canonical(catalog, "b", first), review.canonical(catalog, "a", first))

    def test_wrong_or_duplicate_labels_fail_closed(self):
        items = [{"id": "test", "expected": None}]
        ok = {"id": "test", "direct": "yes", "expectation": "absent", "reason": "Correct case."}
        for rows in ([], [ok, ok], [dict(ok, expectation="yes")], [dict(ok, direct="maybe")]):
            with self.assertRaises(ValueError):
                review.validate(items, rows, "relevance")
        self.assertEqual(review.validate(items, [ok], "relevance")["test"]["direct"], "yes")

    def test_votes_are_locked_before_inspection(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            trial.save(root / "trial/predictions.lock.json", {"files": {}})
            review.packet(
                root,
                "relevance",
                {"key": [["A01", "mini"], ["A01", "workbench"]]},
                {"key": {"operation": "x(1)", "expected": None}},
            )
            folder = review.directory(root, "relevance")
            tags = []
            for judge in review.JUDGES:
                packet = trial.get(folder / judge / "packet.json")
                tag = packet["items"][0]["id"]
                tags.append(tag)
                trial.save(
                    folder / judge / "labels.json",
                    [{"id": tag, "direct": "yes", "expectation": "absent", "reason": "Valid operation."}],
                )
            self.assertNotEqual(tags[0], tags[1])
            with self.assertRaises(FileNotFoundError):
                review.ballots(root, "relevance")
            votes = review.ballots(root, "relevance", seal=True)
            self.assertEqual(votes["A01", "mini"], votes["A01", "workbench"])
            edited = folder / "one" / "labels.json"
            data = trial.get(edited)
            data[0]["direct"] = "unclear"
            edited.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                review.ballots(root, "relevance")

    def test_frozen_input_integrity(self):
        self.assertEqual(len(trial.verify()["rows"]), 107)
