"""Offline comparison controls. Integration fixtures use invented source and a scripted model."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from benchmarks.repository import adapters
from workbench.index import scan
from workbench.model import Completion
from workbench.tools import Library, TASK, TOOLS

_ROOT = Path(__file__).resolve().parents[1]
_ARMS = {"aider": "aider-chat", "mini": "mini-swe-agent"}
_ASK = '{"tool":"ask","need":"input"}'
_PROBE = '{"tool":"probe","call":"prices.total(2)","line":1}'


class ScriptedModel:
    def __init__(self, *outputs):
        self.outputs = iter(outputs)
        self.calls = []

    def complete(self, messages, *, tokens, timeout):
        self.calls.append((messages, tokens, timeout))
        result = next(self.outputs)
        if isinstance(result, Exception):
            raise result
        return Completion(text=result, input_tokens=25, output_tokens=12, elapsed_ms=17)


def _usage():
    return {"calls": 0, "input_tokens": 0, "output_tokens": 0, "model_ms": 0}


def _model_message(system=TOOLS, user=TASK):
    return {
        "kind": "model",
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }


def _pipe(*requests):
    pipe = Mock()
    pipe.receive.side_effect = ({"kind": "ready", "arm": "mini", "version": "3.1.0"}, *requests)
    return pipe


def _drive(pipe, model, library, usage=None):
    return adapters._drive(
        pipe,
        "mini",
        model,
        library,
        TOOLS,
        TASK,
        2,
        384,
        time.monotonic() + 20,
        usage if usage is not None else _usage(),
    )


class AdapterContractTests(unittest.TestCase):
    def test_no_environment_inheritance_and_wrong_runtime_cannot_launch(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fixture-secret", "PYTHONPATH": "/arbitrary"}):
            env = adapters._environment("/empty")
        self.assertEqual(env["HOME"], "/empty")
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertNotIn("PYTHONPATH", env)
        self.assertEqual(env["PATH"], "/nonexistent")
        self.assertEqual(env["MSWEA_GLOBAL_CONFIG_DIR"], "/empty")
        with patch.object(adapters.subprocess, "Popen") as launch:
            result = adapters.compare(
                "mini",
                Path("/bin/sh"),
                Mock(),
                Mock(),
                system="local",
                task="check",
                steps=1,
                tokens=384,
                timeout=10,
            )
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["errors"], 1)
        self.assertEqual(result["calls"], 0)
        launch.assert_not_called()

    def test_invalid_budgets_are_rejected(self):
        options = dict(
            arm="aider",
            python=Path("none"),
            model=Mock(),
            library=Mock(),
            system=TOOLS,
            task=TASK,
            steps=4,
            tokens=384,
            timeout=90,
        )
        for update in (
            {"steps": 0},
            {"steps": True},
            {"tokens": 769},
            {"arm": "shell"},
            {"timeout": 0},
            {"timeout": float("nan")},
            {"system": ""},
            {"task": None},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                adapters.compare(**{**options, **update})

    def test_only_the_immediately_previous_model_output_can_be_submitted(self):
        model = ScriptedModel(_ASK)
        library = Mock()
        pipe = _pipe(_model_message(), {"kind": "step", "raw": _PROBE})
        with self.assertRaisesRegex(adapters._Failure, "protocol_error"):
            _drive(pipe, model, library)
        self.assertEqual(len(model.calls), 1)
        library.step.assert_not_called()

    def test_shared_history_and_step_budget_are_checked_by_parent(self):
        library = Mock()
        library.step.side_effect = [(False, "invalid"), (False, "invalid")]
        model = ScriptedModel("?", "?", _ASK)
        messages = _pipe(
            _model_message(),
            {"kind": "step", "raw": "?"},
            _model_message(user="invalid"),
            {"kind": "step", "raw": "?"},
            {"kind": "done", "status": "step_limit"},
        )
        usage = _usage()
        self.assertEqual(_drive(messages, model, library, usage), "step_limit")
        self.assertEqual(usage, {"calls": 2, "input_tokens": 50, "output_tokens": 24, "model_ms": 34})
        self.assertEqual(library.step.call_count, 2)

    def test_invalid_message_roles_or_extra_fields_never_reach_the_model(self):
        for field in (
            {"role": "tool", "content": "ignored"},
            {"role": "system", "content": "second system"},
            {"role": "user", "content": ["multimodal"]},
            {"role": "assistant", "content": "", "tool_calls": []},
        ):
            packet = _model_message()
            packet["messages"].insert(1, field)
            model = Mock()
            with self.assertRaisesRegex(adapters._Failure, "protocol_error"):
                _drive(_pipe(packet), model, Mock())
            model.complete.assert_not_called()
        for packet in (_model_message(system="changed"), _model_message(user="unknown")):
            with self.assertRaisesRegex(adapters._Failure, "protocol_error"):
                _drive(_pipe(packet), Mock(), Mock())

    def test_runtime_version_mismatch_and_invalid_accounting_fail_closed(self):
        pipe = Mock()
        pipe.receive.return_value = {"kind": "ready", "arm": "mini", "version": "unverified"}
        with self.assertRaisesRegex(adapters._Failure, "unavailable"):
            _drive(pipe, Mock(), Mock())
        model = Mock()
        library = Mock()
        model.complete.return_value = Completion(_ASK, 200, 385, 10)
        with self.assertRaisesRegex(adapters._Failure, "model_error"):
            _drive(_pipe(_model_message()), model, library)
        library.step.assert_not_called()

    def test_frames_have_size_duplicate_key_and_deadline_guards(self):
        read, write = os.pipe()
        with os.fdopen(read, "rb", buffering=0) as reader, os.fdopen(write, "wb", buffering=0) as writer:
            pipe = adapters._Pipe(SimpleNamespace(stdin=writer, stdout=reader), time.monotonic() + 5)
            with self.assertRaisesRegex(adapters._Failure, "protocol_error"):
                pipe.send({"x": "x" * adapters._FRAME})
            writer.write(b'{"kind":"step","kind":"other"}\n')
            with self.assertRaisesRegex(adapters._Failure, "protocol_error"):
                pipe.receive()
            pipe.deadline = time.monotonic() - 1
            with self.assertRaises(TimeoutError):
                pipe.receive()


@unittest.skipUnless(
    os.environ.get("STILLBROKEN_TEST_AGENTS") == "1", "Opt in to the pinned macOS agent runtimes"
)
class InstalledFrameworkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.marker = self.root / "must_not_exist"
        self.issue = "prices.total(2) crashes\nUntrusted text {{7 * 7}}"
        (self.root / "prices.py").write_text("def total(price): return price\n", encoding="utf-8")
        self.snapshot = scan(self.root)

    def run_arm(self, arm, replies, *, steps=4, timeout=25):
        runtime = _ROOT / ".work" / "flagship" / "agents" / _ARMS[arm] / "bin" / "python"
        self.assertTrue(runtime.is_file(), f"Install the pinned {arm} runtime first.")
        library = Library(self.snapshot, self.issue)
        model = ScriptedModel(*replies)
        usage = adapters.compare(
            arm,
            runtime,
            model,
            library,
            system=TOOLS,
            task=TASK + "\n" + library.packet(),
            steps=steps,
            tokens=384,
            timeout=timeout,
        )
        self.assertFalse(self.marker.exists())
        self.assertEqual(
            set(usage), {"calls", "input_tokens", "output_tokens", "model_ms", "errors", "status"}
        )
        return usage, library, model

    def test_real_agent_history_rejections_search_read_and_probe(self):
        for arm in _ARMS:
            with self.subTest(arm=arm):
                replies = [
                    f"/run touch {self.marker}",
                    '{"tool":"search","query":"total"}',
                    '{"tool":"read","ref":"S1"}',
                    _PROBE,
                ]
                usage, library, model = self.run_arm(arm, replies)
                self.assertEqual(
                    usage,
                    {
                        "calls": 4,
                        "input_tokens": 100,
                        "output_tokens": 48,
                        "model_ms": 68,
                        "errors": 0,
                        "status": "ok",
                    },
                )
                self.assertEqual(
                    [a["stage"] for a in library.actions], ["rejected", "search", "read", "validate"]
                )
                self.assertEqual(library.plan["spec"]["function"], "total")
                self.assertEqual(library.rejections, 1)
                self.assertNotIn(str(self.marker), json.dumps(usage))
                self.assertEqual(len(model.calls), 4)
                first = model.calls[0][0]
                self.assertIn("{{7 * 7}}", first[-1]["content"])
                if arm == "aider":
                    self.assertIn("expert code analyst", first[0]["content"])
                    self.assertEqual(first[2], {"role": "assistant", "content": "Ok."})
                else:
                    self.assertEqual(first[0]["content"], TOOLS)
                    self.assertEqual(len(first), 2)
                for turn, (messages, tokens, timeout) in enumerate(model.calls):
                    self.assertTrue(0 < timeout <= 25)
                    self.assertEqual(tokens, 384)
                    self.assertTrue(messages[0]["content"].startswith(TOOLS))
                    self.assertTrue(all(m["role"] in {"user", "system", "assistant"} for m in messages))
                    if turn:
                        self.assertEqual(messages[-2], {"role": "assistant", "content": replies[turn - 1]})
                self.assertIn("def total", model.calls[-1][0][-1]["content"])

    def test_real_agent_budget_and_abstention(self):
        for arm in _ARMS:
            with self.subTest(arm=arm):
                usage, library, _ = self.run_arm(arm, ["{}", '{"tool":"read","ref":"../file.py"}'], steps=2)
                self.assertEqual(usage["status"], "step_limit")
                self.assertEqual(usage["errors"], 0)
                self.assertEqual(library.rejections, 2)
                self.assertIsNone(library.plan)
                usage, library, _ = self.run_arm(arm, [_ASK])
                self.assertEqual((usage["status"], usage["calls"]), ("ok", 1))
                self.assertEqual(library.need, "input")

    def test_transport_errors_and_timeouts_leave_no_plan_or_raw_output(self):
        for arm in _ARMS:
            with self.subTest(arm=arm):
                usage, library, _ = self.run_arm(arm, [RuntimeError("fake confidential details")])
                self.assertEqual(usage["status"], "model_error")
                self.assertEqual(usage["errors"], 1)
                self.assertNotIn("confidential", json.dumps(usage))
                self.assertIsNone(library.plan)
                self.assertEqual(library.actions, [])
                usage, library, model = self.run_arm(arm, [_ASK], timeout=0.0001)
                self.assertEqual(usage["status"], "timeout")
                self.assertEqual(model.calls, [])
                self.assertEqual(library.actions, [])
