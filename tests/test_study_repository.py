"""Synthetic protocol rehearsals only. None of these records are participant data."""

from collections import Counter
import copy
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench import experiment, isolate
from workbench.model import Cancelled
from workbench.study import scoring
from workbench.study.cases import CASES, LETTERS, LIMIT_MS, MAX_RUNS, schedule, snapshots
from workbench.study.server import Visit
from workbench.study.session import RequestError, Session, _evidence

BOX = {"backend": "macos", "available": True}


def fixture_result(case, *, replay=None):
    return {
        "verdict": "changed_to_expected" if case.answer == "fixed" else "missed",
        "base": {"stable": True, "outcome": {"status": "ok", "value": case.before}},
        "target": {"stable": True, "outcome": {"status": "ok", "value": case.after}},
        "test": {
            "verified": True,
            "replays": {
                "base": {"result": "fail"},
                "target": {"result": replay or ("pass" if case.answer == "fixed" else "fail")},
            },
        },
    }


def skip_rest(session):
    while len(session.rows) < len(CASES):
        task = session.begin()
        session.respond("answer", {"task": task["task"], "choice": "skip", "proof": None})


def mocked_record(letter="A"):
    """In-memory algebra fixture with only assisted answers correct."""
    s = Session(letter, "macos")
    skip_rest(s)
    record = s.export()
    for row, (case, arm) in zip(record["answers"], schedule(letter)):
        row["elapsed_ms"] = 1500
        if arm == "assisted":
            row.update(choice=case.answer, draft="abstained", route="literal", draft_ms=100)
            if case.key:
                row.update(evidence=case.answer, runs=1)
            if case.answer == "fixed":
                row["confirmed_ms"] = 1200
    return record


class DesignTests(unittest.TestCase):
    def test_balances_each_case_position_arm_and_adjacent_pair(self):
        positions = [Counter() for _ in range(8)]
        arms = Counter()
        adjacent = Counter()
        for letter in LETTERS:
            rows = schedule(letter)
            self.assertEqual({item for item, _ in rows}, set(CASES))
            for condition in ("manual", "assisted"):
                self.assertEqual(
                    Counter(case.answer for case, arm in rows if arm == condition),
                    {"fixed": 2, "persists": 1, "clarify": 1},
                )
            sequence = []
            for index, (case, arm) in enumerate(rows):
                positions[index][case.code] += 1
                arms[(case.code, arm)] += 1
                sequence.append(case.code)
            adjacent.update(zip(sequence, sequence[1:]))
            for first, second in zip(CASES, CASES[4:]):
                self.assertNotEqual(dict(rows)[first], dict(rows)[second])
        self.assertTrue(all(len(counts) == 8 and set(counts.values()) == {1} for counts in positions))
        self.assertEqual((len(arms), set(arms.values())), (16, {4}))
        self.assertEqual((len(adjacent), set(adjacent.values())), (56, {1}))

    def test_every_predeclared_actionable_key_replays_on_both_live_snapshots(self):
        backend = os.environ.get("STILLBROKEN_TEST_BOX", "auto")
        ready = isolate.available(backend=backend)
        if not ready["available"]:
            if backend != "auto":
                self.fail("The explicitly requested backend did not verify.")
            self.skipTest("No verified local isolation backend")
        for case in CASES:
            with self.subTest(case=case.code):
                before, after = snapshots(case)
                self.assertEqual(before.files[case.module + ".py"].decode(), case.source)
                self.assertEqual(after.files[case.module + ".py"].decode(), case.candidate)
                if not case.key:
                    self.assertEqual(case.answer, "clarify")
                    continue
                result = experiment.run(before, after, **case.key, backend=ready["backend"])
                self.assertEqual(_evidence(case, case.key, result), case.answer)
                self.assertEqual(result["probes"], 6)

    def test_matching_call_typed_outcomes_stability_and_replays_are_all_required(self):
        case = CASES[0]
        self.assertEqual(_evidence(case, case.key, fixture_result(case)), "fixed")
        self.assertEqual(_evidence(case, case.key, fixture_result(case, replay="fail")), "other")
        for field in ("base", "target"):
            result = fixture_result(case)
            result[field]["outcome"]["value"] = float(result[field]["outcome"]["value"])
            self.assertEqual(_evidence(case, case.key, result), "other")
            result[field]["stable"] = False
            self.assertEqual(_evidence(case, case.key, result), "inconclusive")
        plan = case.key
        plan["spec"]["args"] = [62, 30]
        self.assertEqual(_evidence(case, plan, fixture_result(case)), "other")
        self.assertEqual(_evidence(CASES[3], plan, fixture_result(case)), "other")


class TimingAndConsentTests(unittest.TestCase):
    def test_no_action_before_consent_no_partial_exports_and_practice_is_private(self):
        visit = Visit(BOX, assigned="practice")
        for action, data in (
            ("next", {"visit": ""}),
            ("start", {"schedule": "practice", "consent": 1}),
            ("start", {"schedule": "A", "consent": True}),
            ("start", {"schedule": "practice", "consent": True, "name": "x"}),
        ):
            with self.assertRaises(RequestError):
                visit.dispatch(action, data)
        token = visit.dispatch("start", {"schedule": "practice", "consent": True})
        with self.assertRaises(RequestError):
            visit.dispatch("export", token)
        skip_rest(visit.session)
        with self.assertRaises(RequestError):
            visit.dispatch("export", token)
        visit.dispatch("discard", token)
        self.assertIsNone(visit.session)
        with self.assertRaises(RequestError):
            visit.dispatch("next", token)
        with self.assertRaises(RequestError):
            Visit({"available": False}).dispatch("start", {"schedule": "A", "consent": True})

    def test_server_clock_rejects_early_timeout_and_late_answer(self):
        now = [100.0]
        session = Session("A", "macos", clock=lambda: now[0])
        task = session.begin()
        self.assertNotIn("answer", task)
        with self.assertRaises(RequestError):
            session.begin()
        self.assertEqual(
            session.respond("answer", {"task": task["task"], "choice": "timeout"})["phase"], "wait"
        )
        now[0] += 1000
        answer = {"task": task["task"], "choice": "clarify", "proof": None}
        result = session.respond("answer", answer)
        self.assertTrue(result["timeout"])
        self.assertEqual(session.rows[0]["elapsed_ms"], LIMIT_MS)
        now[0] += 50
        next_task = session.begin()
        self.assertEqual(session.elapsed(), 0)
        self.assertNotEqual(next_task["task"], task["task"])
        with self.assertRaises(RequestError):
            session.respond("answer", answer)

    def test_expired_inference_cannot_add_a_draft_or_change_a_record(self):
        now = [10.0]
        session = Session("B", "macos", clock=lambda: now[0])
        task = session.begin()

        def late(*_, **kwargs):
            now[0] += 91
            return {"route": "literal", "plan": CASES[1].key}

        with patch("workbench.study.session.agent.investigate", side_effect=late):
            result = session.respond("draft", {"task": task["task"]})
        self.assertTrue(result["timeout"])
        self.assertEqual(session.rows[0]["draft"], "pending")
        skip_rest(session)
        scoring.validate(session.export())

    def test_discard_during_suggestion_signals_cancellation(self):
        visit = Visit(BOX)
        token = visit.dispatch("start", {"consent": True, "schedule": "B"})
        task = visit.dispatch("next", token)
        waiting = threading.Event()
        discarded = visit.session.discarded

        def assist(*_, cancel, **kwargs):
            waiting.set()
            discarded.wait(2)
            self.assertTrue(cancel())
            raise Cancelled

        caught = []

        def draft():
            try:
                visit.dispatch("draft", dict(token, task=task["task"]))
            except Exception as exc:
                caught.append(exc)

        with patch("workbench.study.session.agent.investigate", side_effect=assist):
            thread = threading.Thread(target=draft)
            thread.start()
            self.assertTrue(waiting.wait(1))
            visit.dispatch("discard", token)
            thread.join(2)
        self.assertIsNone(visit.session)
        self.assertFalse(thread.is_alive())
        self.assertEqual([type(exc) for exc in caught], [RequestError])

    def test_skip_while_a_run_is_in_flight_records_one_miss(self):
        visit = Visit(BOX)
        token = visit.dispatch("start", {"consent": True, "schedule": "A"})
        task = visit.dispatch("next", token)
        request = dict(token, task=task["task"])
        with self.assertRaises(RequestError):
            visit.dispatch("interrupt", dict(token, task="old"))

        def stop(*_, cancel, **kwargs):
            self.assertFalse(cancel())
            visit.dispatch("interrupt", request)
            self.assertTrue(cancel())
            raise Cancelled

        with patch("workbench.study.session.experiment.run", side_effect=stop):
            result = visit.dispatch("run", dict(request, function="blocks", args=[61, 30], expected=3))
        self.assertEqual(result["phase"], "break")
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(visit.session.rows[0]["runs"], 0)
        self.assertEqual(visit.dispatch("next", token)["number"], 2)

    def test_concrete_decision_requires_current_verified_run_and_no_free_text_saved(self):
        session = Session("A", "macos")
        task = session.begin()
        call = dict(task=task["task"], function="blocks", args=[61, 30], expected=3)
        answer = {"task": task["task"], "choice": "fixed", "proof": None}
        with self.assertRaises(RequestError):
            session.respond("answer", answer)
        with patch("workbench.study.session.experiment.run", return_value=fixture_result(CASES[0])) as run:
            with self.assertRaises(RequestError):
                session.respond("run", dict(call, function="__import__"))
            run.assert_not_called()
            first = session.respond("run", call)
            answer["proof"] = first["proof"]
            for _ in range(MAX_RUNS - 1):
                last = session.respond("run", dict(call, args=["not saved", 30]))
            self.assertEqual(run.call_count, MAX_RUNS)
            with self.assertRaises(RequestError):
                session.respond("run", call)
            with self.assertRaises(RequestError):
                session.respond("answer", answer)
            session.respond("answer", dict(answer, proof=last["proof"]))
        skip_rest(session)
        record = session.export()
        encoded = json.dumps(record)
        for hidden in (
            "not saved",
            task["task"],
            task["title"],
            "voicenotes",
            "blocks",
            "expected",
            "args",
        ):
            self.assertNotIn(hidden, encoded)
        self.assertIsNotNone(record["answers"][0]["confirmed_ms"])
        report = scoring.aggregate([record])
        self.assertEqual(report["paired"]["overclaims"]["manual"], 1)
        self.assertEqual(report["paired"]["correct_pct"]["manual"], 0)
        self.assertEqual(report["paired"]["confirmed_change_pct"]["manual"], 50)


class ProposalTests(unittest.TestCase):
    def test_real_literal_assistant_uses_same_editor_and_no_diagnosis(self):
        session = Session("B", "macos")
        for case, arm in schedule("B"):
            task = session.begin()
            if case == CASES[0] and arm == "assisted":
                result = session.respond("draft", {"task": task["task"]})
                self.assertEqual(result["proposal"], case.key)
                self.assertEqual(set(result), {"phase", "proposal", "unavailable", "remaining_ms"})
                return
            session.respond("answer", dict(task=task["task"], choice="skip", proof=None))
        self.fail("Schedule should include an assisted literal example")

    def test_keyword_arguments_normalized_and_misleading_adoption_scored(self):
        case = CASES[1]
        for kind in ("exact", "partial", "misleading"):
            session = Session("B", "macos", model=object())
            task = session.begin()
            plan = case.key
            args = [1 if kind == "misleading" else 0, 5]
            plan["spec"].update(args=[], kwargs=dict(index=args[0], count=5))
            if kind == "partial":
                plan["expected"] = None
            with patch(
                "workbench.study.session.agent.investigate", return_value={"route": "model", "plan": plan}
            ):
                draft = session.respond("draft", {"task": task["task"]})
            self.assertEqual(draft["proposal"]["spec"]["args"], args)
            with patch("workbench.study.session.experiment.run", return_value=fixture_result(case)):
                result = session.respond(
                    "run", dict(task=task["task"], function=case.function, args=args, expected=4)
                )
            session.respond("answer", dict(task=task["task"], choice="fixed", proof=result["proof"]))
            skip_rest(session)
            summary = scoring.aggregate([session.export()])["assistance"]
            self.assertEqual(summary[kind], 1)
            self.assertEqual(summary["adopted"], 1)
            self.assertEqual(summary["misleading_adopted"], int(kind == "misleading"))


class AggregateTests(unittest.TestCase):
    def test_differences_include_misses_and_correct_only_exclusions_are_explicit(self):
        records = [mocked_record(letter) for letter in LETTERS]
        result = scoring.aggregate(records)
        self.assertTrue(result["balanced"])
        self.assertEqual(len(result["per_session"]), 8)
        paired = result["paired"]
        self.assertEqual(paired["correct_pct"]["assisted_minus_manual"], 100)
        self.assertEqual(result["per_session"][0]["assisted_minus_manual"]["correct_pct"], 100)
        self.assertEqual(paired["confirmed_change_pct"]["assisted_minus_manual"], 100)
        self.assertEqual(paired["capped_ms"]["assisted_minus_manual"], 1500 - LIMIT_MS)
        self.assertEqual(paired["correct_only_median_ms"]["excluded"], 8)
        self.assertIsNone(paired["correct_only_median_ms"]["assisted_minus_manual"])
        self.assertEqual(result["assistance"]["abstained_on_missing_details"], 8)
        self.assertFalse(scoring.aggregate(records[:1])["balanced"])

    def test_one_invalid_or_duplicate_record_aborts_entire_batch(self):
        valid = mocked_record()
        for wrong in (
            valid,
            dict(valid, other="extra"),
            dict(valid, protocol="old"),
            dict(valid, answers=[]),
        ):
            with self.assertRaises(ValueError):
                scoring.aggregate([valid, wrong])
        for changes in (
            {"elapsed_ms": True},
            {"choice": "bad"},
            {"runs": -1},
            {"elapsed_ms": LIMIT_MS},
            {"confirmed_ms": 1501},
            {"arm": "assisted"},
            {"tried_draft": True},
            {"case": "r08"},
            {"choice": "fixed"},
            {"name": "private"},
            {"route": "model"},
            {"last_draft": True},
        ):
            wrong = copy.deepcopy(valid)
            wrong["answers"][0].update(**changes)
            with self.assertRaises(ValueError):
                scoring.aggregate([wrong])
        for key, mode in (("backend", "docker"), ("assistant", "local-model")):
            other = mocked_record("B")
            other[key] = mode
            with self.assertRaises(ValueError):
                scoring.aggregate([valid, other])
        with self.assertRaises(ValueError):
            scoring.aggregate([])

    def test_private_json_import_rejects_duplicate_fields_oversize_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "qa.json"
            valid = mocked_record()
            path.write_text(json.dumps(valid))
            self.assertEqual(scoring.read_record(path), valid)
            link = Path(tmp) / "alias.json"
            link.symlink_to(path)
            with self.assertRaises(OSError):
                scoring.read_record(link)
            for raw in ('{"schema":"secret",' + json.dumps(valid)[1:], " " * 32769):
                path.write_text(raw)
                with self.assertRaises(ValueError):
                    scoring.read_record(path)
