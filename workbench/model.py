"""Budgeted, restartable on-device inference. No endpoint, network key or chat history."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import selectors
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

from stillbroken.json_input import read_object

HOME = Path(__file__).resolve().parents[1] / ".work" / "agent"
WORKER = Path(__file__).with_name("mlx_worker.py")
LOCK = json.loads(WORKER.with_name("model.lock.json").read_bytes())


@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    elapsed_ms: int


class ModelError(RuntimeError):
    """An unavailable or over-budget model should leave manual planning usable."""


class Cancelled(RuntimeError):
    pass


def installed():
    try:
        return (
            not HOME.is_symlink()
            and (HOME / "installed").read_text(encoding="ascii").strip() == LOCK["revision"]
            and (HOME / "runtime/bin/python").is_file()
            and (HOME / "weights").is_dir()
        )
    except (OSError, UnicodeError):
        return False


def _check(deadline, cancel):
    if cancel and cancel():
        raise Cancelled
    if time.monotonic() >= deadline:
        raise ModelError("Local model timed out.")


def _transfer(proc, data: bytes, deadline, cancel):
    # Never block on a busy child, even on a large prompt or cancellation.
    reply = bytearray()
    with selectors.DefaultSelector() as events:
        events.register(proc.stdin, selectors.EVENT_WRITE)
        events.register(proc.stdout, selectors.EVENT_READ)
        while True:
            _check(deadline, cancel)
            for key, mask in events.select(timeout=0.08):
                if mask & selectors.EVENT_WRITE:
                    try:
                        sent = os.write(key.fd, data[:8192])
                    except BlockingIOError:
                        continue
                    data = data[sent:]
                    if not data:
                        events.unregister(proc.stdin)
                if mask & selectors.EVENT_READ:
                    try:
                        part = os.read(key.fd, 32768)
                    except BlockingIOError:
                        continue
                    reply.extend(part)
                    if not part or len(reply) > 96 * 1024:
                        raise ModelError("Could not read the local model response.")
                    if b"\n" in reply:
                        if data or reply.count(b"\n") != 1 or not reply.endswith(b"\n"):
                            raise ModelError("Unexpected model response.")
                        return read_object(reply.decode("utf-8"))


class LocalModel:
    """One serial GPU worker. Kill it on a timeout, a protocol error or cancellation."""

    name = LOCK["model"]
    revision = LOCK["revision"]

    def __init__(self):
        self._mutex = threading.Lock()
        self._worker = None
        self._temp = None
        self._last = 0.0
        self._closed = False

    def _start(self):
        if self._closed or not installed():
            raise ModelError("Local model is unavailable.")
        if self._worker and self._worker.poll() is None:
            return
        self._stop()
        self._temp = TemporaryDirectory(prefix="sb-model-")
        temp = self._temp.name
        self._worker = subprocess.Popen(
            [str(HOME / "runtime/bin/python"), "-IB", "-u", str(WORKER), str(HOME / "weights")],
            env={
                "HOME": temp,
                "TMPDIR": temp,
                "PATH": "/usr/bin:/bin",
                "HF_HOME": temp,
                "LANG": "en_US.UTF-8",
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=temp,
            start_new_session=True,
            bufsize=0,
        )
        os.set_blocking(self._worker.stdin.fileno(), False)
        os.set_blocking(self._worker.stdout.fileno(), False)

    def _stop(self):
        if self._worker:
            proc = self._worker
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdin.close()
            proc.stdout.close()
            self._worker = None
        if self._temp:
            self._temp.cleanup()
            self._temp = None

    def release_idle(self, seconds=300):
        if self._mutex.acquire(blocking=False):
            try:
                if time.monotonic() - self._last >= seconds:
                    self._stop()
            finally:
                self._mutex.release()

    def close(self):
        with self._mutex:
            self._closed = True
            self._stop()

    def complete(self, messages: list[dict], *, tokens=320, timeout=45, cancel=None) -> Completion:
        start = time.monotonic()
        deadline = start + timeout
        request = (
            json.dumps(
                {"messages": messages, "tokens": tokens}, ensure_ascii=False, allow_nan=False
            ).encode()
            + b"\n"
        )
        if len(request) > 256 * 1024 or not 1 <= tokens <= 768:
            raise ModelError("The model input is too large.")
        while not self._mutex.acquire(timeout=0.08):
            _check(deadline, cancel)
        try:
            _check(deadline, cancel)
            self._start()
            result = _transfer(self._worker, request, deadline, cancel)
            if result.get("error") == "context":
                raise ModelError("The context exceeds the model budget.")
            if set(result) != {"text", "input_tokens", "output_tokens"} or type(result["text"]) is not str:
                raise ModelError("Invalid model response.")
            if not all(
                type(result[key]) is int and 0 <= result[key] <= limit
                for key, limit in (("input_tokens", 12288), ("output_tokens", tokens))
            ):
                raise ModelError("Invalid token counts.")
            self._last = time.monotonic()
            return Completion(**result, elapsed_ms=round((self._last - start) * 1000))
        except (Cancelled, ModelError):
            self._stop()
            raise
        except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
            self._stop()
            raise ModelError("Local model unavailable.") from None
        finally:
            self._mutex.release()
