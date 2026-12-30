"""Paired agent controls. Keep model inference, tool validation and budgets in the parent."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import selectors
import subprocess
import sys
import tempfile
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from workbench.model import LocalModel
    from workbench.tools import Library

VERSIONS = {"aider": "0.86.2", "mini": "3.1.0"}
_BRIDGE = Path(__file__).with_name("bridge.py").resolve()
_FRAME = 256 * 1024
_ROLES = {"system", "assistant", "user"}


class _Failure(Exception):
    """A fixed status string only. No model output or third-party exception messages."""


def _remaining(deadline):
    value = deadline - time.monotonic()
    if value <= 0:
        raise TimeoutError
    return value


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise _Failure("protocol_error")
    return obj


def _environment(folder):
    return {
        "PATH": "/nonexistent",
        "HOME": folder,
        "TMPDIR": folder,
        "XDG_CONFIG_HOME": folder,
        "MSWEA_GLOBAL_CONFIG_DIR": folder,
        "MSWEA_SILENT_STARTUP": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "GIT_PYTHON_GIT_EXECUTABLE": "/nonexistent/git",
        "GIT_PYTHON_REFRESH": "quiet",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
        "LITELLM_TELEMETRY": "False",
        "DO_NOT_TRACK": "1",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "OTEL_SDK_DISABLED": "true",
        "TOKENIZERS_PARALLELISM": "false",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
        "LANG": "en_US.UTF-8",
        "TZ": "UTC",
        "NO_COLOR": "1",
        "TERM": "dumb",
    }


class _Pipe:
    """One bounded JSON line per request, with the same deadline for reads and writes."""

    def __init__(self, process, deadline):
        self.process = process
        self.deadline = deadline
        os.set_blocking(process.stdout.fileno(), False)
        os.set_blocking(process.stdin.fileno(), False)

    def send(self, obj):
        raw = json.dumps(obj, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        if len(raw) > _FRAME:
            raise _Failure("protocol_error")
        remaining = memoryview(raw)
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdin, selectors.EVENT_WRITE)
            while remaining:
                if not selector.select(_remaining(self.deadline)):
                    raise TimeoutError
                try:
                    remaining = remaining[os.write(self.process.stdin.fileno(), remaining) :]
                except BlockingIOError:
                    continue

    def receive(self):
        data = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while len(data) < _FRAME:
                if not selector.select(_remaining(self.deadline)):
                    raise TimeoutError
                try:
                    chunk = os.read(self.process.stdout.fileno(), min(_FRAME - len(data), 65536))
                except BlockingIOError:
                    continue
                if not chunk:
                    raise _Failure("agent_error")
                data.extend(chunk)
                if b"\n" in chunk:
                    if not data.endswith(b"\n") or data.count(b"\n") != 1:
                        break
                    try:
                        packet = json.loads(data, object_pairs_hook=_unique)
                    except (ValueError, RecursionError):
                        break
                    if not isinstance(packet, dict):
                        break
                    if packet.get("kind") == "error":
                        status = "unavailable" if packet.get("status") == "unavailable" else "agent_error"
                        raise _Failure(status)
                    return packet
        raise _Failure("protocol_error")


def _messages(packet, system, user):
    messages = packet.get("messages")
    if (
        set(packet) != {"kind", "messages"}
        or packet["kind"] != "model"
        or not isinstance(messages, list)
        or not 2 <= len(messages) <= 24
    ):
        raise _Failure("protocol_error")
    for position, item in enumerate(messages):
        if (
            not isinstance(item, dict)
            or set(item) != {"role", "content"}
            or not isinstance(item["role"], str)
            or item["role"] not in _ROLES
            or (position and item["role"] == "system")
            or not isinstance(item["content"], str)
        ):
            raise _Failure("protocol_error")
    if (
        messages[0]["role"] != "system"
        or not messages[0]["content"].startswith(system)
        or messages[-1]["role"] != "user"
        or not messages[-1]["content"].startswith(user)
    ):
        raise _Failure("protocol_error")
    return messages


def _drive(pipe, arm, model, library, system, task, steps, tokens, deadline, usage):
    if pipe.receive() != {"kind": "ready", "arm": arm, "version": VERSIONS[arm]}:
        raise _Failure("unavailable")
    pipe.send({"system": system, "task": task, "steps": steps})
    user = task
    status = "step_limit"
    for _ in range(steps):
        messages = _messages(pipe.receive(), system, user)
        try:
            result = model.complete(messages, tokens=tokens, timeout=_remaining(deadline))
            if (
                type(result.text) is not str
                or type(result.input_tokens) is not int
                or type(result.output_tokens) is not int
                or type(result.elapsed_ms) is not int
                or not 0 <= result.input_tokens <= 12288
                or not 0 <= result.output_tokens <= tokens
                or result.elapsed_ms < 0
            ):
                raise _Failure("model_error")
        except TimeoutError:
            raise
        except Exception:
            _remaining(deadline)
            raise _Failure("model_error") from None
        usage["calls"] += 1
        usage["input_tokens"] += result.input_tokens
        usage["output_tokens"] += result.output_tokens
        usage["model_ms"] += result.elapsed_ms
        pipe.send(
            {
                "text": result.text,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            }
        )

        # A bridge can submit only the exact immediately preceding completion.
        # It cannot select a file, create additional turns or invent a tool call.
        if pipe.receive() != {"kind": "step", "raw": result.text}:
            raise _Failure("protocol_error")
        _remaining(deadline)
        try:
            finished, user = library.step(result.text)
        except Exception:
            raise _Failure("agent_error") from None
        if type(finished) is not bool or type(user) is not str:
            raise _Failure("protocol_error")
        pipe.send({"finished": finished, "feedback": user})
        if finished:
            status = "ok"
            break
    if pipe.receive() != {"kind": "done", "status": status}:
        raise _Failure("protocol_error")
    return status


def compare(
    arm: str,
    python: Path,
    model: LocalModel,
    library: Library,
    *,
    system: str,
    task: str,
    steps: int,
    tokens: int,
    timeout: float,
) -> dict:
    """Run one isolated, read-only framework control against the caller's local model and Library."""
    usage = {
        "calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "model_ms": 0,
        "errors": 0,
        "status": "unavailable",
    }
    if (
        type(arm) is not str
        or arm not in VERSIONS
        or type(system) is not str
        or type(task) is not str
        or not system
        or not task
        or type(steps) is not int
        or not 1 <= steps <= 8
        or type(tokens) is not int
        or not 1 <= tokens <= 768
        or type(timeout) not in (int, float)
        or not 0 < timeout <= 600
        or not math.isfinite(timeout)
    ):
        raise ValueError("Check the comparison arm, prompts and model budget.")
    deadline = time.monotonic() + timeout
    try:
        if not isinstance(python, (str, Path)):
            raise _Failure("unavailable")
        executable = Path(python).absolute()
        if (
            sys.platform != "darwin"
            or executable.parent.name != "bin"
            or not (executable.parent.parent / "pyvenv.cfg").is_file()
            or executable.resolve(strict=True) != Path(sys.executable).resolve(strict=True)
        ):
            raise _Failure("unavailable")
        with tempfile.TemporaryDirectory(prefix="stillbroken-comparison-") as folder:
            with subprocess.Popen(
                [str(executable), "-IBS", "-X", "utf8", str(_BRIDGE), arm],
                cwd=folder,
                env=_environment(folder),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
                start_new_session=True,
            ) as process:
                try:
                    pipe = _Pipe(process, deadline)
                    status = _drive(pipe, arm, model, library, system, task, steps, tokens, deadline, usage)
                    if process.wait(timeout=_remaining(deadline)):
                        raise _Failure("agent_error")
                    usage["status"] = status
                    return usage
                finally:
                    if process.poll() is None:
                        process.kill()
    except _Failure as failure:
        usage["status"] = str(failure)
    except (TimeoutError, subprocess.TimeoutExpired):
        usage["status"] = "timeout"
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        usage["status"] = "agent_error" if usage["calls"] else "unavailable"
    usage["errors"] = 1
    return usage
