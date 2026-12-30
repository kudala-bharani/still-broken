"""In-memory, server-timed tasks. All answer keys and scoring stay on the server."""

from __future__ import annotations

import secrets
import threading
import time

from .. import contract, experiment, guided as agent
from ..model import Cancelled
from .cases import CASES, LETTERS, LIMIT_MS, MAX_RUNS, schedule, snapshots
from .scoring import DECISIONS, PROTOCOL, SCHEMA, validate


class RequestError(ValueError):
    """An intentionally public, fixed validation message."""


def require(condition, message="This step is no longer available."):
    if not condition:
        raise RequestError(message)


def _literal(value):
    return (type(value) is int and abs(value) <= 10_000) or (
        type(value) is str and len(value) <= 80 and value.isprintable()
    )


def _plan(case, spec, expected):
    """Every study function has required positional-or-keyword parameters."""
    if type(spec) is not dict or spec.keys() != {"module", "function", "args", "kwargs"}:
        raise ValueError
    before, after = snapshots(case)
    definition = contract.Catalog(before).validate(spec)
    contract.Catalog(after).validate(spec)
    args = spec["args"].copy()
    for param in definition["params"][len(args) :]:
        args.append(spec["kwargs"][param["name"]])
    if not all(map(_literal, args)):
        raise ValueError
    if expected is not None:
        contract.validate_expected(expected)
        if expected["status"] != "ok" or not _literal(expected["value"]):
            raise ValueError
    return {"spec": dict(spec, args=args, kwargs={}), "expected": expected}


def _same_draft(draft, plan):
    return (
        draft is not None
        and draft["spec"] == plan["spec"]
        and (draft["expected"] is None or draft["expected"] == plan["expected"])
    )


def _evidence(case, plan, result):
    test = result.get("test")
    if not test or not test["verified"] or not all(result[side]["stable"] for side in ("base", "target")):
        return "inconclusive"
    if plan != case.key:
        return "other"
    outcomes = [
        contract.matches(result[key]["outcome"], {"status": "ok", "value": value})
        for key, value in (("base", case.before), ("target", case.after))
    ]
    checks = tuple(test["replays"][side]["result"] for side in ("base", "target"))
    if all(outcomes):
        if (
            case.answer == "fixed"
            and result["verdict"] == "changed_to_expected"
            and checks == ("fail", "pass")
        ):
            return "fixed"
        if case.answer == "persists" and result["verdict"] == "missed" and checks == ("fail", "fail"):
            return "persists"
    return "other"


class Session:
    def __init__(self, letter, backend, model=None, *, clock=time.monotonic):
        require(letter in (*LETTERS, "practice"))
        self.practice = letter == "practice"
        self.letter = "A" if self.practice else letter
        self.backend = backend
        self.model = model
        self.visit = secrets.token_hex(16)
        self.identifier = secrets.token_hex(16)
        self.clock = clock
        self.discarded = threading.Event()
        self.rows = []
        self.trial = None

    def elapsed(self):
        return max(0, min(LIMIT_MS, int((self.clock() - self.started) * 1000)))

    def cancelled(self):
        return self.discarded.is_set() or self.interrupt.is_set() or self.elapsed() >= LIMIT_MS

    def _interrupted(self):
        require(not self.discarded.is_set())
        return self._finish("skip" if self.interrupt.is_set() else "timeout")

    def begin(self):
        require(self.trial is None and len(self.rows) < len(CASES))
        case, arm = schedule(self.letter)[len(self.rows)]
        before, _ = snapshots(case)
        self.case = case
        self.pending = None
        self.proof = None
        self.interrupt = threading.Event()
        self.nonce = secrets.token_hex(12)
        self.trial = {
            "arm": arm,
            "case": case.code,
            "runs": 0,
            "evidence": "none",
            "confirmed_ms": None,
            "draft": "manual" if arm == "manual" else "pending",
            "route": "manual" if arm == "manual" else "pending",
            "draft_ms": None,
            "tried_draft": False,
            "last_draft": False,
        }
        self.started = self.clock()
        return {
            "phase": "task",
            "task": self.nonce,
            "number": len(self.rows) + 1,
            "arm": arm,
            "remaining_ms": LIMIT_MS,
            "title": case.title,
            "body": case.body,
            "filename": case.module + ".py",
            "base": case.source,
            "target": case.candidate,
            "example": case.example,
            "functions": [
                {"name": item["name"], "signature": item["signature"]} for item in before.symbols
            ],
        }

    def _draft(self):
        require(self.trial["draft"] == "pending")
        proposal = None
        route, kind = "error", "unavailable"
        try:
            answer = agent.investigate(
                snapshots(self.case)[0],
                {"title": self.case.title, "body": self.case.body},
                model=self.model,
                cancel=self.cancelled,
            )
            route = answer["route"]
            if route not in ("literal", "model", "fallback"):
                raise ValueError
            if not answer["plan"]:
                kind = "unavailable" if answer.get("usage", {}).get("errors") else "abstained"
            else:
                proposal = _plan(self.case, answer["plan"]["spec"], answer["plan"]["expected"])
                if proposal == self.case.key:
                    kind = "exact"
                elif self.case.key and _same_draft(proposal, self.case.key):
                    kind = "partial"
                else:
                    kind = "misleading"
        except Cancelled:
            raise
        except (KeyError, OSError, TypeError, ValueError, RuntimeError, RecursionError):
            route, kind, proposal = "error", "unavailable", None
        if self.cancelled():
            raise Cancelled
        self.pending = proposal
        self.trial.update(draft=kind, route=route, draft_ms=self.elapsed())
        # No key, diagnosis, model trace or score is returned to the participant.
        return {"phase": "draft", "proposal": proposal, "unavailable": kind == "unavailable"}

    def _run(self, data):
        require(self.trial["draft"] != "pending")
        require(self.trial["runs"] < MAX_RUNS, "The run limit for this task has been reached.")
        spec = {
            "module": self.case.module,
            "function": data["function"],
            "args": data["args"],
            "kwargs": {},
        }
        try:
            plan = _plan(self.case, spec, {"status": "ok", "value": data["expected"]})
        except (ValueError, KeyError, TypeError, RecursionError):
            raise RequestError("Check the function, argument count and JSON values.") from None
        before, after = snapshots(self.case)
        result = experiment.run(
            before, after, plan["spec"], plan["expected"], backend=self.backend, cancel=self.cancelled
        )
        if self.cancelled():
            raise Cancelled
        evidence = _evidence(self.case, plan, result)
        adopted = _same_draft(self.pending, plan)
        self.trial["runs"] += 1
        self.trial["evidence"] = evidence
        self.trial["tried_draft"] |= adopted
        self.trial["last_draft"] = adopted
        if evidence == "fixed" and self.trial["confirmed_ms"] is None:
            self.trial["confirmed_ms"] = self.elapsed()
        self.proof = secrets.token_hex(12) if evidence != "inconclusive" else None
        sides = []
        if self.proof:
            for key in ("base", "target"):
                sides.append(
                    {
                        "observed": contract.format_outcome(result[key]["outcome"])[:160],
                        "check": result["test"]["replays"][key]["result"],
                    }
                )
        return {"phase": "result", "proof": self.proof, "sides": sides, "runs": self.trial["runs"]}

    def _finish(self, choice):
        elapsed = self.elapsed()
        if elapsed >= LIMIT_MS:
            choice = "timeout"
        self.rows.append(dict(self.trial, choice=choice, elapsed_ms=elapsed))
        self.trial = self.pending = self.proof = None
        return {
            "phase": "done" if len(self.rows) == len(CASES) else "break",
            "number": len(self.rows),
            "timeout": choice == "timeout",
            "practice": self.practice,
            "skipped": sum(row["choice"] == "skip" for row in self.rows),
            "timeouts": sum(row["choice"] == "timeout" for row in self.rows),
        }

    def respond(self, action, data):
        require(self.trial is not None and data.get("task") == self.nonce)
        if self.cancelled():
            return self._interrupted()
        try:
            if action == "draft":
                response = self._draft()
            elif action == "run":
                response = self._run(data)
            else:
                require(action == "answer" and data["choice"] in DECISIONS)
                choice = data["choice"]
                require(self.trial["draft"] != "pending" or choice in ("timeout", "skip"))
                if choice == "timeout":
                    return {"phase": "wait", "remaining_ms": LIMIT_MS - self.elapsed()}
                if choice in ("fixed", "persists"):
                    require(
                        self.proof and data["proof"] == self.proof,
                        "Run the current call on both versions first.",
                    )
                return self._finish(choice)
        except Cancelled:
            require(self.cancelled())
            return self._interrupted()
        if self.cancelled():
            return self._interrupted()
        return dict(response, remaining_ms=LIMIT_MS - self.elapsed())

    def export(self):
        require(not self.practice and len(self.rows) == len(CASES) and not self.discarded.is_set())
        record = {
            "schema": SCHEMA,
            "protocol": PROTOCOL,
            "session": self.identifier,
            "schedule": self.letter,
            "backend": self.backend,
            "assistant": "local-model" if self.model is not None else "local-rules",
            "answers": self.rows,
        }
        validate(record)
        return record
