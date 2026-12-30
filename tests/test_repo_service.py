"""Exercise the local workbench API without a browser, network or installed model."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from workbench import examples, index, service, views
from workbench.jobs import ACTIVE, Expired, Full

CALL = "shiftlog.elapsed_minutes('23:45', '00:15')"
REQUEST = {"call": CALL, "kind": "value", "literal": "30"}
RUNNER = {"backend": "macos", "available": True, "detail": "Test double."}


def observation(value=None, exception=None):
    result = (
        {"status": "exception", "exception": exception} if exception else {"status": "ok", "value": value}
    )
    return dict(result, duration_ms=2, backend=RUNNER["backend"])


def changed():
    # The experiment interleaves the two snapshots, then rechecks the two tests.
    return [
        observation(-1410),
        observation(30),
        observation(-1410),
        observation(30),
        observation(exception="AssertionError"),
        observation(None),
    ]


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = service.open_project()

    def setUp(self):
        self.now = 0
        self.enterContext(patch.object(service.isolate, "available", return_value=RUNNER.copy()))
        self.probe = self.enterContext(
            patch.object(service.isolate, "run", side_effect=AssertionError("Unexpected probe"))
        )
        self.app = self.session()

    def session(self, project=None):
        app = service.Service(project or self.project, with_model=False, clock=lambda: self.now)
        self.addCleanup(app.close)
        return app

    def invoke(self, op, **payload):
        return self.app.dispatch(dict(op=op, **payload))

    def finish(self, queued):
        expires = time.monotonic() + 5
        while time.monotonic() < expires:
            row = self.invoke("job", id=queued["id"])
            if row["state"] not in ACTIVE:
                self.assertEqual(row["state"], "done", row["error"])
                return row["result"]
            time.sleep(0.003)
        self.fail("Job did not finish")

    def execute(self, preview):
        return self.finish(self.invoke("check", ticket=preview["ticket"], approved=True))

    def test_changed_line_is_a_new_preview_not_an_approved_test(self):
        before = "🌿\nold\r\nrest"
        after = "🌿\nnew\r\nrest"
        self.probe.side_effect = [observation(before), observation(after)] * 2
        result = self.execute(self.invoke("prepare", call=CALL, kind="observe"))
        self.assertIsNone(result["test"])
        self.assertNotIn("changed_line", result["receipt"])
        hint = result["changed_line"]
        self.assertEqual((hint["number"], hint["start"], hint["end"]), (2, 2, 7))
        preview = self.invoke("prepare", **hint["input"])
        self.assertEqual(preview["call"], CALL + "[2:7]")
        self.assertEqual(preview["expected"], {"status": "ok", "value": "new\r\n"})
        self.assertTrue(preview["test"])
        self.assertEqual(self.probe.call_count, 4)

    def test_no_line_hint_for_missing_ending_whitespace_or_whole_output(self):
        for value in ("one line", "x\n", "a\n \n", "a\nlast", "a\n" + "z" * 513 + "\n"):
            before = "a\nother\n"
            self.probe.side_effect = [observation(before), observation(value)] * 2
            result = self.execute(self.invoke("prepare", call=CALL, kind="observe"))
            self.assertNotIn("changed_line", result)

    def test_example_to_approval_to_receipt_and_replay(self):
        setup = self.app.info()
        self.assertTrue(setup["example"])
        self.assertIsNone(setup["model"])
        self.assertNotEqual(setup["base"]["digest"], setup["target"]["digest"])
        report = {k: setup["examples"][0][k] for k in ("title", "body")}
        queued = self.invoke("investigate", report=report, use_model=False)
        analysis = self.finish(queued)
        self.assertEqual(analysis["report"], report)
        self.assertEqual(analysis["usage"]["calls"], 0)
        suggestion = analysis["draft"]
        self.assertEqual({k: suggestion[k] for k in REQUEST}, REQUEST)
        prepared = self.invoke("prepare", **REQUEST)
        self.assertEqual(prepared["test"], suggestion["test"])
        self.assertIsNone(prepared["replay"])
        self.probe.assert_not_called()
        self.probe.side_effect = changed() * 2
        result = self.execute(prepared)
        self.assertEqual((result["verdict"], result["probes"]), ("changed_to_expected", 6))
        self.assertTrue(result["test"]["verified"])
        self.assertEqual(result["test"]["source"], prepared["test"]["source"])
        self.assertEqual(json.loads(result["receipt_text"]), result["receipt"])
        for name in (
            report["title"],
            report["body"],
            prepared["ticket"],
            setup["token"],
            str(examples.FIXTURES),
        ):
            self.assertNotIn(name, result["receipt_text"])
            self.assertNotIn(name, json.dumps(self.invoke("activity")))
        replay = self.invoke("prepare", receipt=result["receipt_text"])
        self.assertEqual(replay["replay"], result["receipt"]["sha256"])
        self.assertEqual(self.probe.call_count, 6)
        fresh = self.execute(replay)
        self.assertTrue(fresh["replayed"])
        self.assertEqual(result["receipt_text"], fresh["receipt_text"])
        stats = self.invoke("activity")["totals"]
        self.assertEqual(
            (stats["investigate"], stats["check"], stats["verified"], stats["probes"]), (1, 2, 2, 12)
        )

    def test_mismatched_or_inconclusive_replays_are_not_confirmations(self):
        self.probe.side_effect = (
            [observation(1)] * 4
            + [observation(5)] * 4
            + [observation(5), observation(5), observation(1), observation(5)]
        )
        initial = self.execute(self.invoke("prepare", call=CALL, kind="observe", literal=""))
        self.assertIsNone(initial["test"])
        self.assertEqual(initial["verdict"], "unchanged")
        altered = self.execute(self.invoke("prepare", receipt=initial["receipt_text"]))
        self.assertFalse(altered["replayed"])
        ambiguous = self.execute(self.invoke("prepare", receipt=altered["receipt_text"]))
        self.assertFalse(ambiguous["replayed"])
        self.assertEqual(ambiguous["verdict"], "inconclusive")
        self.assertEqual(self.invoke("activity")["totals"]["inconclusive"], 1)

    def test_incomplete_report_is_a_question_not_a_job_failure(self):
        report = {k: examples.REPORTS[2][k] for k in ("title", "body")}
        result = self.finish(self.invoke("investigate", report=report))
        self.assertIsNone(result["plan"])
        self.assertTrue(result["question"])
        self.assertNotIn("draft", result)
        totals = self.invoke("activity")["totals"]
        self.assertEqual((totals["abstentions"], totals["failed"]), (1, 0))
        self.probe.assert_not_called()

    def test_every_preview_pins_a_navigable_definition(self):
        preview = self.invoke(
            "prepare",
            call="shiftlog.Shift('22:30', '02:30').billable(break_minutes=15)",
            kind="value",
            literal="225",
        )
        at = preview["at"]
        self.assertEqual(
            (at["module"], at["owner"], at["name"], at["kind"]),
            ("shiftlog.clock", "Shift", "billable", "method"),
        )
        self.assertTrue(at["signature_known"])
        self.assertIn("break_minutes", at["signature"])
        self.assertTrue(at["doc"])
        hit = self.invoke("source", path=at["path"], line=at["line"])
        self.assertIn("def billable", hit["base"]["source"])
        self.assertNotEqual(hit["target"]["line"], hit["base"]["line"])
        self.assertEqual(hit["target"]["source"], hit["base"]["source"])
        self.assertTrue(all(row[0] == " " for row in hit["diff"]))
        self.probe.assert_not_called()

    def test_preview_distinguishes_literals_and_exception_names(self):
        for literal in ("None", "False", "0", "(1, 'yes')", "b'abc'"):
            with self.subTest(literal=literal):
                reply = self.invoke("prepare", kind="value", literal=literal, call=CALL)
                self.assertEqual((reply["kind"], reply["literal"]), ("value", literal))
                self.assertTrue(reply["test"]["source"])
        exception = self.invoke(
            "prepare", call="shiftlog.format_duration(-1)", kind="exception", literal=" ValueError "
        )
        self.assertEqual(exception["expected"], {"status": "exception", "exception": "ValueError"})
        self.assertEqual(exception["literal"], "ValueError")
        self.probe.assert_not_called()

    def test_single_use_approval_is_bound_to_exact_preview_and_session(self):
        self.probe.side_effect = changed()
        approval = self.invoke("prepare", **REQUEST)["ticket"]
        other = self.session()
        with self.assertRaisesRegex(ValueError, "expired"):
            other.dispatch({"op": "check", "ticket": approval, "approved": True})
        for flag in ("true", 1, False, None):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "approve"):
                self.invoke("check", ticket=approval, approved=flag)
        with self.assertRaises(ValueError):
            self.invoke("check", ticket=approval, approved=True, call="shiftlog.format_duration(-1)")
        self.probe.assert_not_called()

        def approve(_):
            try:
                return self.invoke("check", ticket=approval, approved=True)
            except ValueError as exc:
                self.assertIn("expired", str(exc))

        with ThreadPoolExecutor(max_workers=4) as clients:
            accepted = [job for job in clients.map(approve, range(10)) if job]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(self.finish(accepted[0])["draft"]["call"], CALL)
        self.assertEqual(self.probe.call_count, 6)

    def test_full_queue_does_not_burn_the_reviewed_ticket(self):
        preview = self.invoke("prepare", **REQUEST)
        with patch.object(self.app.jobs, "submit", side_effect=Full):
            with self.assertRaises(Full):
                self.invoke("check", ticket=preview["ticket"], approved=True)
        self.probe.assert_not_called()
        self.probe.side_effect = changed()
        self.assertEqual(self.execute(preview)["verdict"], "changed_to_expected")

    def test_approval_expires_on_timeout_capacity_eviction_and_clear(self):
        old = self.invoke("prepare", **REQUEST)
        self.now += service.PREVIEW_TTL
        self.app.expire()
        with self.assertRaisesRegex(ValueError, "expired"):
            self.execute(old)
        old = self.invoke("prepare", **REQUEST)
        with patch.object(service, "PREVIEW_LIMIT", 2):
            self.invoke("prepare", **REQUEST)
            last = self.invoke("prepare", **REQUEST)
            with self.assertRaisesRegex(ValueError, "expired"):
                self.execute(old)
        job = self.invoke("investigate", report={"body": "More information needed."})
        self.finish(job)
        self.assertEqual(self.invoke("clear")["recent"], [])
        with self.assertRaises(Expired):
            self.invoke("job", id=job["id"])
        with self.assertRaisesRegex(ValueError, "expired"):
            self.execute(last)
        self.probe.assert_not_called()

    def test_repeated_approvals_share_only_an_identical_active_job(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        outcomes = iter(changed())

        def staged(*_args, **_kwargs):
            started.set()
            if not release.wait(5):
                raise TimeoutError
            return next(outcomes)

        self.probe.side_effect = staged
        first, second = [self.invoke("prepare", **REQUEST) for _ in range(2)]
        first_id, second_id = [
            self.invoke("check", ticket=preview["ticket"], approved=True)["id"]
            for preview in (first, second)
        ]
        self.assertTrue(started.wait(5))
        self.assertEqual(first_id, second_id)
        with self.assertRaises(ValueError):
            self.execute(second)
        release.set()
        self.finish({"id": first_id})
        self.assertEqual(self.invoke("activity")["totals"]["deduplicated"], 1)
        self.assertEqual(self.probe.call_count, 6)

    def test_unavailable_backend_allows_review_but_never_starts_execution(self):
        self.app.isolation["available"] = False
        preview = self.invoke("prepare", **REQUEST)
        self.assertTrue(preview["test"])
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.execute(preview)
        self.assertEqual(self.invoke("activity")["totals"]["submitted"], 0)
        self.probe.assert_not_called()

    def test_invalid_reports_and_conflicting_payloads_stop_before_queueing(self):
        invalid = [
            None,
            [],
            {"op": ["read"]},
            {"op": "upload", "project": "/tmp"},
            {"op": "prepare", "receipt": "{}", **REQUEST},
            {"op": "prepare", "call": CALL, "kind": "observe", "literal": "1"},
            {"op": "prepare", "kind": "value", "call": "shiftlog.format_duration(1)", "literal": "f()"},
            {"op": "prepare", "kind": "exception", "call": CALL, "literal": "ValueError()"},
            {"op": "prepare", "kind": "observe", "call": "shiftlog.elapsed_minutes('01:30')"},
            {"op": "prepare", "kind": "observe", "call": "print('decline')"},
            {"op": "prepare", "kind": "observe", "call": "shiftlog.format_duration(1); print(2)"},
            {"op": "prepare", "kind": "observe", "call": "shiftlog.format_duration(x)"},
            {"op": "prepare", "kind": "observe", "call": "shiftlog.clock._minute('09:30')"},
            {"op": "prepare", "receipt": '{"schema":1,"schema":2}'},
            {"op": "investigate", "report": {"title": "A", "body": "B", "other": "one"}},
            {"op": "investigate", "report": {"title": "a" * 513}},
            {"op": "investigate", "report": {"body": "b" * 32001}},
            {"op": "investigate", "report": {"body": "api_key = 'do_not_save_this'"}},
            {"op": "investigate", "report": {"title": "More details"}, "use_model": 1},
            {"op": "investigate", "report": {"title": "More details"}, "use_model": True},
            {"op": "activity", "root": "elsewhere"},
            {"op": "search", "query": "a" + " " * 500},
            {"op": "read", "path": "src/shiftlog/clock.py", "line": True, "end": 3},
            {"op": "source", "path": "src/shiftlog/clock.py", "line": True},
        ]
        for data in invalid:
            with self.subTest(data=data and data.get("op")), self.assertRaises(ValueError):
                self.app.dispatch(data)
        self.assertEqual(self.invoke("activity")["totals"]["submitted"], 0)
        self.probe.assert_not_called()

    def test_changed_receipts_or_another_base_cannot_be_previewed(self):
        self.probe.side_effect = changed()
        result = self.execute(self.invoke("prepare", **REQUEST))
        receipt = result["receipt"]
        edited = dict(receipt, expected={"status": "ok", "value": -1410})
        with self.assertRaisesRegex(ValueError, "Receipt"):
            self.invoke("prepare", receipt=json.dumps(edited))
        other = self.session(service.open_project(examples.FIXTURES / "after"))
        with self.assertRaisesRegex(ValueError, "Receipt"):
            other.dispatch({"op": "prepare", "receipt": result["receipt_text"]})
        self.assertEqual(self.probe.call_count, 6)

    def test_release_idle_and_cleanup_do_not_require_generation(self):
        mock = Mock(name="local")
        self.app.model = mock
        self.app.expire()
        mock.release_idle.assert_called_once_with()
        mock.complete.assert_not_called()
        self.app.close()
        mock.close.assert_called_once_with()
        self.app.model = None


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(service.isolate, "available", return_value=RUNNER.copy()))

    def client(self, *args):
        app = service.Service(service.open_project(*args), with_model=False)
        self.addCleanup(app.close)
        return app

    def test_only_cli_selects_checkouts_and_sources_come_from_the_frozen_index(self):
        source = self.temp / "schedule.py"
        source.write_text("def count(day):\n    return 1\n")
        target = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (target / "schedule.py").write_text("def count(day):\n    return 2\n")
        app = self.client(self.temp, target)
        self.assertFalse(app.info()["example"])
        self.assertEqual(app.info()["examples"], [])
        self.assertNotIn(str(self.temp), json.dumps(app.info()))
        source.write_text("def count(day):\n    return 3\n")
        listing = app.dispatch({"op": "examples"})
        self.assertTrue(listing["symbols"])
        symbol = app.dispatch({"op": "search", "query": "schedule.count"})["symbols"][0]
        request = {"path": symbol["path"], "line": symbol["line"]}
        pair = app.dispatch({"op": "source", **request})
        self.assertIn("return 1", pair["base"]["source"])
        self.assertIn("return 2", pair["target"]["source"])
        self.assertEqual(
            pair["diff"],
            [
                [" ", 1, 1, "def count(day):"],
                ["-", 2, None, "    return 1"],
                ["+", None, 2, "    return 2"],
            ],
        )
        for side in ("base", "target"):
            raw = app.dispatch({"op": "read", "side": side, "end": 2, **request})
            self.assertEqual(raw["source"], pair[side]["source"])
        source.unlink()
        for bad in ("../schedule.py", str(target / "schedule.py"), "unknown.py"):
            self.assertEqual(app.dispatch({"op": "read", "path": bad, "line": 1, "end": 2}), {"source": ""})
            with self.assertRaises(ValueError):
                app.dispatch({"op": "source", "path": bad, "line": 1})

    def test_single_checkout_and_test_pairing(self):
        app = self.client(examples.FIXTURES / "before")
        self.assertIsNone(app.info()["target"])
        row = app.dispatch({"op": "examples"})["tests"][0]
        request = {"path": row["path"], "line": row["line"]}
        single = app.dispatch({"op": "source", **request})
        self.assertIsNone(single["target"])
        self.assertIsNone(single["diff"])
        with self.assertRaises(ValueError):
            app.dispatch({"op": "read", "side": "target", "end": row["end"], **request})
        paired = self.client().dispatch({"op": "source", **request})
        self.assertEqual(paired["base"], paired["target"])
        self.assertEqual(paired["base"]["name"], row["name"])

    def test_moved_implementation_pairs_only_when_public_names_agree(self):
        package = self.temp / "duration"
        package.mkdir()
        exports = package / "__init__.py"
        old = package / "original.py"
        old.write_text("def count(): return 1\n")
        exports.write_text("from .original import count\n")
        before = views.Source(index.scan(self.temp))
        replacement = package / "fixed.py"
        replacement.write_text("def count(): return 2\n")
        exports.write_text("from .fixed import count\n")
        ambiguous = before.inspect("duration/original.py", 1, views.Source(index.scan(self.temp)))
        self.assertIsNone(ambiguous["target"])
        self.assertIsNone(ambiguous["diff"])
        old.unlink()
        moved = before.inspect("duration/original.py", 1, views.Source(index.scan(self.temp)))
        self.assertEqual(moved["target"]["path"], "duration/fixed.py")
        self.assertEqual([row[0] for row in moved["diff"]], ["-", "+"])

    def test_clipping_by_lines_or_split_utf8_is_explicit(self):
        prefix = "def inspect_text(): return '"
        for count, suffix, clipped in (
            (index.MAX_SNIPPET_BYTES - len(prefix) - 1, "'", False),
            (index.MAX_SNIPPET_BYTES - len(prefix) - 1, "😃'", True),
            (12, "'", False),
        ):
            (self.temp / "display.py").write_text(prefix + "q" * count + suffix + "\n", encoding="utf-8")
            snapshot = index.scan(self.temp)
            row = views.Source(snapshot).inspect("display.py", 1, None)["base"]
            self.assertEqual(row["clipped"], clipped)
            self.assertLessEqual(len(row["source"].encode()), index.MAX_SNIPPET_BYTES)
        (self.temp / "display.py").write_text(
            "def inspect_text():\n" + "    x = 1\n" * index.MAX_LINES + "    return x\n"
        )
        row = views.Source(index.scan(self.temp)).inspect("display.py", 1, None)["base"]
        self.assertTrue(row["clipped"])
        self.assertEqual(len(row["source"].splitlines()), index.MAX_LINES)

    def test_project_arguments_are_mutually_exclusive_and_ref_is_frozen(self):
        for args in ((None, self.temp, None), (None, None, "HEAD"), (self.temp, self.temp, "main")):
            with self.assertRaises(ValueError):
                service.open_project(*args)
        (self.temp / "jobs.py").write_text("def next_job(): return 1\n")
        snapshot = index.scan(self.temp)
        with patch("workbench.git_tree.scan_ref", return_value=(snapshot, "1234567890abc")) as scan:
            project = service.open_project(self.temp, base_ref="HEAD")
        scan.assert_called_once_with(self.temp, "HEAD")
        self.assertEqual((project.base_label, project.target_label), ("1234567890", "Working tree"))
        self.assertEqual(project.base.digest, project.target.digest)

    def test_expanded_diff_roundtrips_both_versions_including_blank_lines(self):
        old = {"source": "a\nb\n\nc", "line": 4}
        new = {"source": "alpha\na\n\nc\nd", "line": 8}
        rows = views.compare(old, new)
        for idx, ref in ((1, old), (2, new)):
            self.assertEqual(
                [row[idx] for row in rows if row[idx] is not None],
                list(range(ref["line"], ref["line"] + len(ref["source"].split("\n")))),
            )
            self.assertEqual("\n".join(row[3] for row in rows if row[idx] is not None), ref["source"])
