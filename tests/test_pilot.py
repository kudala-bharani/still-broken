"""Artificial sessions here exercise the scorer only. They are never study results."""

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from benchmarks import pilot
from benchmarks.evaluate import DATASETS
from stillbroken.runner._pins import wheel_dir


def fixture(schedule="A", manual=2000, assisted=3000):
    cases = pilot._cases()
    packet = pilot.packet(schedule)
    answers = []
    for task in packet.pop("tasks"):
        case = cases[task["id"]]
        elapsed = (manual if task["arm"] == "manual" else assisted) + 120
        answers.append(
            {
                "id": task["id"],
                "arm": task["arm"],
                "choice": case["choice"],
                "action": case["action"],
                "candidate": case["candidate"],
                "elapsed_ms": elapsed,
                "hidden_ms": 120,
                "runs": int(case["choice"] in pilot.PROBES),
            }
        )
    return dict(packet, session_id=str(uuid4()), answers=answers)


class PilotTests(unittest.TestCase):
    def test_new_wording_and_exact_inputs_across_three_existing_benchmarks(self):
        cases = pilot._cases().values()
        for path, _ in DATASETS.values():
            rows = json.loads(path.read_text(encoding="utf-8"))
            old = {row["text"].strip().casefold() for row in rows}
            for case in cases:
                self.assertNotIn(case["body"].strip().casefold(), old)
                if "params" in case:
                    previous = [
                        r["expected"].get("params")
                        for r in rows
                        if r["expected"].get("probe_id") == case["choice"]
                    ]
                    self.assertNotIn(case["params"], previous)

    def test_packets_have_no_key_and_condition_and_order_are_crossed(self):
        with (
            patch.object(pilot.service, "analyze", side_effect=AssertionError),
            patch.object(pilot.service, "investigate", side_effect=AssertionError),
        ):
            packets = [pilot.packet(letter) for letter in "ABCD"]
        order = [f"p{i:02}" for i in range(1, 9)]
        counts = Counter()
        for i, packet in enumerate(packets):
            self.assertEqual(set(packet), {"schema", "study_id", "schedule", "tasks"})
            self.assertEqual(packet["schedule"], "ABCD"[i])
            tasks = packet["tasks"]
            self.assertEqual([t["id"] for t in tasks], order if i < 2 else order[::-1])
            self.assertEqual(tasks[0]["arm"], "assisted" if i % 2 else "manual")
            for pos, task in enumerate(tasks):
                self.assertEqual(set(task), {"id", "body", "arm"})
                counts[task["id"], task["arm"], pos // 4] += 1
        expected = {(k, arm, half): 1 for k in order for arm in pilot.ARMS for half in (0, 1)}
        self.assertEqual(counts, expected)
        with self.assertRaises(ValueError):
            pilot.packet("AB")

    def test_mutated_reference_cannot_be_served_or_replayed(self):
        edited = json.loads(pilot.CASES.read_text(encoding="utf-8"))
        edited["cases"][0]["candidate"] = "8.5.1"
        with (
            patch.object(Path, "read_text", return_value=json.dumps(edited)),
            patch.object(pilot.service, "investigate", side_effect=AssertionError),
        ):
            for operation in (lambda: pilot.packet("A"), pilot.check):
                with self.assertRaisesRegex(ValueError, "frozen"):
                    operation()

    @unittest.skipUnless(wheel_dir().exists(), "The pinned wheels are required for reference replay.")
    def test_replay_default_releases_and_approved_inputs_without_planning(self):
        with (
            patch.object(pilot.service, "analyze", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
            redirect_stdout(StringIO()) as out,
        ):
            self.assertEqual(pilot.main(["--check"]), 0)
        self.assertIn("8 reports, 4 schedules, 4 reference plans and 19 release rows", out.getvalue())
        self.assertIn("No human sessions were scored", out.getvalue())

    @unittest.skipUnless(wheel_dir().exists(), "The pinned wheels are required for reference replay.")
    def test_replay_detects_altered_inputs_even_with_the_same_action_and_candidate(self):
        investigate = pilot.service.investigate

        def change_name(request):
            result = investigate(request | {"params": request["params"] | {"name": "different"}})
            self.assertEqual(result["decision"]["candidate"], "8.3.2")
            return result

        with (
            patch.object(pilot.service, "investigate", side_effect=change_name),
            self.assertRaisesRegex(ValueError, "replay failed for p01"),
        ):
            pilot.check()

    def test_missing_wheels_fail_closed(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict("os.environ", STILLBROKEN_WHEELS=tmp),
            self.assertRaisesRegex(ValueError, "replay failed"),
        ):
            pilot.check()

    def test_wrong_release_wrong_family_skips_and_risky_upgrades_are_distinct(self):
        session = fixture()
        rows = session["answers"]
        rows[0].update(candidate="8.5.1")  # Correct family and action, wrong eligible release.
        rows[1].update(action="verified", candidate="8.0.5")
        rows[2].update(choice="click-typed-flag", action="verified", candidate="8.2.1", runs=1)
        rows[3].update(choice="skip", action="skip")
        rows[4].update(choice="click-typed-flag")  # Correct action and version by coincidence.
        for row in rows[:5]:
            row.update(elapsed_ms=90000)
        rows[6].update(runs=2)  # A reviewer may abstain after inspecting a test.
        result = pilot.aggregate([session])
        self.assertFalse(result["balanced"])
        self.assertTrue(result["warnings"])
        self.assertEqual(result["correct_active_ms"]["median_paired_difference"], 1000)
        self.assertEqual(
            result["arms"]["manual"],
            {
                "trials": 4,
                "route_correct": 3,
                "exact_correct": 2,
                "ineligible": 3,
                "overconfident_upgrades": 0,
                "skips": 1,
                "runs": 4,
            },
        )
        self.assertEqual(
            result["arms"]["assisted"],
            {
                "trials": 4,
                "route_correct": 2,
                "exact_correct": 1,
                "ineligible": 3,
                "overconfident_upgrades": 2,
                "skips": 0,
                "runs": 3,
            },
        )
        self.assertEqual(
            result["paired_assisted_minus_manual_pp"],
            {"route_correct": -25, "exact_correct": -25, "overconfident_upgrades": 66.67},
        )

    def test_median_of_paired_differences_excludes_only_unpaired_times(self):
        sessions = [fixture(), fixture("B", 5000, 2000), fixture("C", 6000, 9000), fixture("D")]
        sessions[0]["answers"][0].update(elapsed_ms=9000, hidden_ms=7000)
        sessions[0]["answers"][3].update(elapsed_ms=99999)
        for row in sessions[3]["answers"]:
            if row["arm"] == "manual":
                row.update(choice="skip", action="skip", candidate=None)
        result = pilot.aggregate(sessions)
        self.assertTrue(result["balanced"])
        self.assertFalse(result["warnings"])
        self.assertEqual(result["arms"]["manual"]["trials"], 16)
        self.assertEqual(result["paired_assisted_minus_manual_pp"]["exact_correct"], 25)
        self.assertEqual(
            result["correct_active_ms"],
            {
                "paired_sessions": 3,
                "excluded_sessions": 1,
                "manual_median": 5000,
                "assisted_median": 3000,
                "median_paired_difference": 1000,
            },
        )
        unpaired = pilot.aggregate(sessions[-1:])["correct_active_ms"]
        self.assertEqual(unpaired["paired_sessions"], 0)
        self.assertIsNone(unpaired["median_paired_difference"])
        for row in sessions[0]["answers"]:
            row.update(elapsed_ms=500, hidden_ms=375 if row["arm"] == "manual" else 100)
        times = pilot.aggregate(sessions[:1])["correct_active_ms"]
        self.assertEqual(times["median_paired_difference"], 275)

    def test_invalid_or_duplicate_sessions_reject_the_whole_batch(self):
        good = fixture()
        for edit in (
            {"schema": True},
            {"study_id": "old"},
            {"schedule": "B"},
            {"email": "no"},
            {"session_id": "01234567-89ab-1def-8000-0123456789ab"},
            {"session_id": good["session_id"].upper()},
            {"answers": good["answers"][:-1]},
            {"answers": good["answers"][::-1]},
            {"answers": [good["answers"][0]] * 8},
        ):
            with self.subTest(edit=list(edit)), self.assertRaises(ValueError):
                pilot.aggregate([good, fixture() | edit])
        with self.assertRaises(ValueError):
            pilot.aggregate([])

    def test_reject_unexpected_input_malformed_timing_and_impossible_decisions(self):
        for edit in (
            {"body": "private"},
            {"arm": "assisted"},
            {"hidden_ms": 2121},
            {"runs": 0},
            {"elapsed_ms": 0, "hidden_ms": 0},
            {"runs": 2**53},
            {"elapsed_ms": -1},
            {"runs": True},
            {"hidden_ms": 0.0},
            {"choice": []},
            {"choice": "skip"},
            {"choice": "clarify", "action": "clarify"},
            {"action": "unknown"},
            {"action": "limited"},
            {"candidate": None},
            {"candidate": "1.9.1"},
            {"choice": "unlisted"},
        ):
            session = fixture()
            session["answers"][0].update(edit)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                pilot.aggregate([session])

    def test_cli_only_prints_aggregates_and_rejects_duplicate_json_fields(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(pilot.service, "analyze", side_effect=AssertionError),
            patch.object(pilot.service, "investigate", side_effect=AssertionError),
        ):
            path = Path(tmp) / "fixture.json"
            session = fixture()
            path.write_text(json.dumps(session), encoding="utf-8")
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(pilot.main([str(path)]), 0)
            self.assertEqual(json.loads(out.getvalue()), pilot.aggregate([session]))
            self.assertNotIn(session["session_id"], out.getvalue())
            self.assertNotRegex(out.getvalue(), r"p01|folio|candidate|answers|session_id|fixture")
            duplicate = '{"schema":"private",' + json.dumps(session)[1:]
            path.write_text(duplicate, encoding="utf-8")
            for args in ([], ["--check", str(path)], [str(path)]):
                with (
                    redirect_stderr(StringIO()) as err,
                    redirect_stdout(StringIO()) as out,
                    self.assertRaises(SystemExit) as failure,
                ):
                    pilot.main(args)
                self.assertEqual(failure.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertNotIn("private", err.getvalue())


if __name__ == "__main__":
    unittest.main()
