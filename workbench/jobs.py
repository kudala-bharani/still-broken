"""A bounded, cancellable in-memory queue for a single local workbench."""

from __future__ import annotations

from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import math
import secrets
import threading
import time

from .model import Cancelled

ACTIVE = ("queued", "running", "stopping")


class Full(RuntimeError):
    pass


class Expired(KeyError):
    pass


@dataclass
class Job:
    id: str
    key: str
    kind: str
    submitted: float
    state: str = "queued"
    label: str = "In queue"
    started: float | None = None
    ended: float | None = None
    completed: int = 0
    total: int = 0
    result: dict | None = None
    error: str | None = None
    stop: threading.Event = field(default_factory=threading.Event)

    def summary(self, now):
        end = now if self.ended is None else self.ended
        start = end if self.started is None else self.started
        return {
            "id": self.id,
            "kind": self.kind,
            "state": self.state,
            "label": self.label,
            "completed": self.completed,
            "total": self.total,
            "error": self.error,
            "queued_ms": round(1000 * (start - self.submitted)),
            "run_ms": round(1000 * (end - start)),
            "age_ms": round(1000 * (now - self.submitted)),
        }


class Queue:
    """Only done jobs contain results. Metrics have no inputs, output values or paths."""

    def __init__(self, *, workers=2, capacity=8, history=24, ttl=900, clock=time.monotonic):
        if not 1 <= workers <= capacity or history < 1 or ttl <= 0:
            raise ValueError
        self.workers = workers
        self.capacity = capacity
        self.history = history
        self.ttl = ttl
        self.clock = clock
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="workbench")
        self._jobs = {}
        self._finished = deque()
        self._closed = False
        self._counts = Counter()
        self._latencies = deque(maxlen=256)

    def expire(self):
        with self._lock:
            now = self.clock()
            # Record completion order explicitly. Successive jobs can finish
            # on the same clock tick, and their IDs are deliberately random.
            while self._finished:
                first = self._jobs[self._finished[0]]
                if len(self._finished) <= self.history and now - first.ended < self.ttl:
                    break
                del self._jobs[self._finished.popleft()]

    def _find(self, ticket):
        self.expire()
        if not isinstance(ticket, str) or ticket not in self._jobs:
            raise Expired
        return self._jobs[ticket]

    def submit(self, kind, key, handler):
        if kind not in ("investigate", "check"):
            raise ValueError("Unknown task.")
        with self._lock:
            self.expire()
            if self._closed:
                raise Full
            # Stopping work still takes a slot but cannot serve a new
            # request. A retry should never inherit the previous cancellation.
            for job in self._jobs.values():
                if job.state in ("queued", "running") and job.kind == kind and job.key == key:
                    self._counts["deduplicated"] += 1
                    return job.summary(self.clock())
            if self._active() >= self.capacity:
                self._counts["over_capacity"] += 1
                raise Full
            task = Job(secrets.token_hex(16), key, kind, self.clock())
            self._jobs[task.id] = task
            self._counts["submitted"] += 1
            self._pool.submit(self._execute, task, handler)
            return task.summary(self.clock())

    def _active(self):
        return len(self._jobs) - len(self._finished)

    def _execute(self, task, handler):
        def progress(label, completed, total):
            with self._lock:
                if task.stop.is_set():
                    raise Cancelled
                task.label = label
                task.completed = completed
                task.total = total

        try:
            with self._lock:
                if task.stop.is_set():
                    raise Cancelled
                task.state = "running"
                task.started = self.clock()
                task.label = "Starting"
            value = handler(task.stop.is_set, progress)
            if type(value) is not dict:
                raise RuntimeError
        except Cancelled:
            self._finish(task, "cancelled")
        except ValueError:
            # Input validation runs before submission. An unexpected error
            # raised later may contain private source or report fragments.
            self._finish(task, "failed", error="Check the inputs and try again.")
        except Exception:
            self._finish(task, "failed", error="The worker could not complete this request. Try again.")
        else:
            self._finish(task, "done", result=value)

    def _finish(self, task, state, *, result=None, error=None):
        with self._lock:
            if task.stop.is_set():
                state, result, error = "cancelled", None, None
            task.state = state
            task.label = {"done": "Complete", "cancelled": "Stopped", "failed": "Failed"}[state]
            task.ended = self.clock()
            task.error = error
            task.result = result
            self._finished.append(task.id)
            self._counts[state] += 1
            if state == "done":
                self._latencies.append(round((task.ended - task.submitted) * 1000))
                stats = result.get("usage")
                for metric in (
                    "input_tokens",
                    "output_tokens",
                    "model_ms",
                    "calls",
                    "errors",
                    "rejections",
                    "dropped_expectations",
                ):
                    count = stats.get(metric) if type(stats) is dict else None
                    if type(count) is int and count >= 0:
                        self._counts[metric] += count
                if type(result.get("probes")) is int and result["probes"] >= 0:
                    self._counts["probes"] += result["probes"]
                self._counts[task.kind] += 1
                if task.kind == "investigate" and not result.get("plan"):
                    self._counts["abstentions"] += 1
                if task.kind == "check":
                    test = result.get("test")
                    self._counts["verified"] += int(type(test) is dict and test.get("verified") is True)
                    if result.get("verdict") == "inconclusive":
                        self._counts["inconclusive"] += 1
            self.expire()

    def get(self, ticket):
        with self._lock:
            task = self._find(ticket)
            return {**task.summary(self.clock()), "result": task.result}

    def cancel(self, ticket):
        with self._lock:
            task = self._find(ticket)
            if task.state in ACTIVE:
                task.stop.set()
                task.state = "stopping"
                task.label = "Stopping"
                # The executor reaps queued cancellations. They still occupy
                # capacity until then, bounding even rapid submit/cancel loops.
            return task.summary(self.clock())

    def clear(self):
        with self._lock:
            while self._finished:
                del self._jobs[self._finished.popleft()]

    def status(self):
        with self._lock:
            self.expire()
            now = self.clock()
            rows = [job.summary(now) for job in reversed(list(self._jobs.values()))]
            ordered = sorted(self._latencies)

            def percentile(p):
                return ordered[math.ceil(p * len(ordered)) - 1] if ordered else None

            fields = (
                "submitted",
                "done",
                "cancelled",
                "failed",
                "deduplicated",
                "over_capacity",
                "investigate",
                "check",
                "input_tokens",
                "output_tokens",
                "model_ms",
                "calls",
                "errors",
                "rejections",
                "dropped_expectations",
                "verified",
                "abstentions",
                "probes",
                "inconclusive",
            )
            return {
                "workers": self.workers,
                "capacity": self.capacity,
                "active": self._active(),
                "queued": sum(j["state"] == "queued" for j in rows),
                "recent": rows,
                "ttl": self.ttl,
                "totals": {name: self._counts[name] for name in fields},
                "api_fee_usd": 0,
                "latency_ms": {"p50": percentile(0.5), "p95": percentile(0.95), "n": len(ordered)},
            }

    def close(self):
        with self._lock:
            self._closed = True
            for job in list(self._jobs.values()):
                if job.state in ACTIVE:
                    self.cancel(job.id)
        self._pool.shutdown(wait=True, cancel_futures=False)
        self.clear()
