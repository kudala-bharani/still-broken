"""Worker lifecycle, retention and accounting with a controllable monotonic clock."""

from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

from workbench.jobs import ACTIVE, Expired, Full, Queue
from workbench.model import Cancelled


class QueueTests(unittest.TestCase):
    def queue(self, **limits):
        self.now = 0.0
        queue = Queue(clock=lambda: self.now, **limits)
        self.addCleanup(queue.close)
        return queue

    def blocked(self, queue, key="input", kind="investigate"):
        ready, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def handler(cancelled, emit):
            emit("Retrieving", 2, 5)
            ready.set()
            if not release.wait(5):
                raise TimeoutError
            # Even a handler that misses its last cancellation check must
            # never publish a late result.
            return {"secret": key, "usage": {"calls": 1}}

        task = queue.submit(kind, key, handler)
        self.assertTrue(ready.wait(5))
        return task["id"], release

    def finished(self, queue, ticket):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            row = queue.get(ticket)
            if row["state"] not in ACTIVE:
                return row
            time.sleep(0.002)
        self.fail("Worker did not finish")

    def test_limits_and_invalid_operations(self):
        for options in ({"workers": 0}, {"workers": 3, "capacity": 2}, {"ttl": 0}, {"history": -1}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                Queue(**options)
        q = self.queue()
        with self.assertRaises(ValueError):
            q.submit("unknown", "ignored", None)
        for ticket in (None, "", ["ticket"], "expired"):
            with self.subTest(ticket=ticket), self.assertRaises(Expired):
                q.cancel(ticket)
        self.assertEqual(q.status()["totals"]["submitted"], 0)
        self.assertEqual(q.status()["latency_ms"], {"p50": None, "p95": None, "n": 0})

    def test_concurrent_duplicates_share_active_job_even_when_full(self):
        q = self.queue(workers=1, capacity=1)
        ticket, release = self.blocked(q)
        duplicate = Mock()
        with ThreadPoolExecutor(max_workers=6) as pool:
            issued = list(pool.map(lambda _: q.submit("investigate", "input", duplicate), range(20)))
        self.assertEqual({row["id"] for row in issued}, {ticket})
        self.assertTrue(all(row["state"] == "running" and "result" not in row for row in issued))
        with self.assertRaises(Full):
            q.submit("check", "input", duplicate)
        self.now = 1.25
        current = q.get(ticket)
        self.assertEqual((current["completed"], current["total"], current["run_ms"]), (2, 5, 1250))
        release.set()
        record = self.finished(q, ticket)
        self.assertEqual(record["state"], "done")
        duplicate.assert_not_called()
        self.assertEqual(q.cancel(ticket)["state"], "done")
        again = q.submit("investigate", "input", lambda *_: {})
        self.assertNotEqual(ticket, again["id"])
        self.finished(q, again["id"])
        totals = q.status()["totals"]
        self.assertEqual((totals["submitted"], totals["deduplicated"], totals["over_capacity"]), (2, 20, 1))

    def test_stopping_keeps_capacity_but_does_not_swallow_a_retry(self):
        q = self.queue(workers=1, capacity=2)
        ticket, release = self.blocked(q)
        self.assertEqual(q.cancel(ticket)["state"], "stopping")
        retry = q.submit("investigate", "input", lambda *_: {"plan": {"value": 1}})
        self.assertNotEqual(ticket, retry["id"])
        self.assertEqual(q.status()["queued"], 1)
        with self.assertRaises(Full):
            q.submit("check", "different", lambda *_: {})
        q.clear()
        self.assertEqual(q.status()["active"], 2)
        release.set()
        cancelled = self.finished(q, ticket)
        self.assertEqual(
            (cancelled["state"], cancelled["result"], cancelled["error"]), ("cancelled", None, None)
        )
        self.assertEqual(self.finished(q, retry["id"])["state"], "done")
        totals = q.status()["totals"]
        self.assertEqual((totals["cancelled"], totals["done"], totals["calls"]), (1, 1, 0))

    def test_cancelled_queued_work_never_runs_or_reopens_capacity_prematurely(self):
        q = self.queue(workers=1, capacity=2)
        ticket, release = self.blocked(q)
        handler = Mock()
        next_id = q.submit("check", "second", handler)["id"]
        self.now = 2
        self.assertEqual(q.cancel(next_id)["state"], "stopping")
        q.cancel(next_id)
        self.assertEqual(q.get(next_id)["queued_ms"], 2000)
        with self.assertRaises(Full):
            q.submit("check", "second", handler)
        release.set()
        self.finished(q, ticket)
        row = self.finished(q, next_id)
        self.assertEqual((row["state"], row["run_ms"]), ("cancelled", 0))
        handler.assert_not_called()
        self.assertEqual(q.status()["totals"]["cancelled"], 1)
        self.assertEqual(q.status()["active"], 0)

    def test_expiry_begins_at_completion_and_respects_history_order_on_clock_ties(self):
        q = self.queue(workers=1, history=1, ttl=5)
        # Force IDs that would sort in reverse completion order.
        with patch("workbench.jobs.secrets.token_hex", side_effect=["z", "a", "b"]):
            first, release = self.blocked(q)
            self.now = 120
            q.expire()
            self.assertEqual(q.get(first)["state"], "running")
            release.set()
            self.finished(q, first)
            last = q.submit("check", "new", lambda *_: {})["id"]
            self.finished(q, last)
            with self.assertRaises(Expired):
                q.get(first)
            self.now = 124.999
            self.assertEqual(q.get(last)["state"], "done")
            self.now = 125
            with self.assertRaises(Expired):
                q.get(last)
        self.assertEqual(q.status()["recent"], [])
        self.assertEqual(q.status()["totals"]["submitted"], 2)

    def test_usage_timing_and_privacy_survive_clear(self):
        q = self.queue()
        usage = {
            "input_tokens": 521,
            "output_tokens": 12,
            "model_ms": 301,
            "calls": 2,
            "errors": 1,
            "rejections": 3,
            "dropped_expectations": 1,
        }

        def submit(kind, delay, output):
            def action(*_):
                self.now += delay
                return output

            task = q.submit(kind, "sensitive-key", action)
            return self.finished(q, task["id"])

        row = submit("investigate", 1, {"report": "sensitive-input", "plan": None, "usage": usage})
        self.assertEqual(row["result"]["report"], "sensitive-input")
        submit("check", 2, {"probes": 6, "test": {"verified": True}, "verdict": "matched"})
        submit("check", 4, {"probes": 2, "verdict": "inconclusive", "usage": None})
        state = q.status()
        self.assertNotIn("sensitive", json.dumps(state))
        self.assertEqual(state["api_fee_usd"], 0)
        self.assertEqual(state["latency_ms"], {"p50": 2000, "p95": 4000, "n": 3})
        for name, expected in dict(
            usage,
            submitted=3,
            done=3,
            check=2,
            investigate=1,
            probes=8,
            verified=1,
            abstentions=1,
            inconclusive=1,
        ).items():
            self.assertEqual(state["totals"][name], expected, name)
        q.clear()
        self.assertEqual(q.status()["recent"], [])
        self.assertEqual(state["totals"], q.status()["totals"])
        with self.assertRaises(Expired):
            q.get(row["id"])

    def test_failures_never_include_worker_exception_text_or_results(self):
        q = self.queue()
        for exc in (ValueError, RuntimeError, Cancelled):

            def fail(*_):
                raise exc("sensitive-local-source.py")

            ticket = q.submit("check", "secret", fail)["id"]
            row = self.finished(q, ticket)
            self.assertEqual(row["state"], "cancelled" if exc is Cancelled else "failed")
            self.assertNotIn("sensitive", json.dumps(row))
            self.assertIsNone(row["result"])
        ticket = q.submit("check", "secret", lambda *_: "unstructured")["id"]
        self.assertEqual(self.finished(q, ticket)["state"], "failed")
        state = q.status()
        self.assertNotIn("sensitive", json.dumps(state))
        self.assertEqual((state["active"], state["totals"]["failed"], state["totals"]["done"]), (0, 3, 0))
        self.assertEqual(state["latency_ms"]["n"], 0)

    def test_close_cooperatively_cancels_pending_work_and_refuses_new_tasks(self):
        q = self.queue(workers=1)
        started = threading.Event()
        stopped = threading.Event()

        def wait(cancel, progress):
            started.set()
            until = time.monotonic() + 5
            while not cancel() and time.monotonic() < until:
                time.sleep(0.002)
            if cancel():
                stopped.set()
            progress("Leaving", 1, 1)
            return {}

        q.submit("check", "running", wait)
        self.assertTrue(started.wait(5))
        queued = Mock()
        q.submit("check", "queued", queued)
        q.close()
        self.assertTrue(stopped.is_set())
        queued.assert_not_called()
        self.assertEqual(q.status()["totals"]["cancelled"], 2)
        self.assertEqual(q.status()["recent"], [])
        with self.assertRaises(Full):
            q.submit("check", "new", lambda *_: {})
