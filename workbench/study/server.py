"""One loopback visit, no persistent store. The client never receives study keys."""

from __future__ import annotations

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import threading
import time

from stillbroken.json_input import read_object

from .cases import CASES, LETTERS, LIMIT_MS, MAX_RUNS
from .session import RequestError, Session, require

STATIC = {
    "/": ("index.html", "text/html"),
    "/study.css": ("study.css", "text/css"),
    "/study.js": ("study.js", "text/javascript"),
}
FIELDS = {
    "setup": set(),
    "start": {"consent", "schedule"},
    "next": {"visit"},
    "draft": {"visit", "task"},
    "run": {"visit", "task", "function", "args", "expected"},
    "answer": {"visit", "task", "choice", "proof"},
    "interrupt": {"visit", "task"},
    "export": {"visit"},
    "discard": {"visit"},
}
MAX_BODY = 8192
IDLE_SECONDS = 600


class Visit:
    def __init__(self, box, model=None, assigned=None):
        self.box = box
        self.model = model
        self.assigned = assigned
        self.session = None
        self.lock = threading.Lock()
        self.operation = threading.Lock()
        self.touched = time.monotonic()

    def _drop(self):
        if self.session is not None:
            self.session.discarded.set()
            self.session = None

    def expire(self, *, force=False):
        with self.lock:
            if force or time.monotonic() - self.touched > IDLE_SECONDS:
                self._drop()

    def dispatch(self, action, data):
        require(action in FIELDS and data.keys() == FIELDS[action], "Invalid request.")
        if action == "setup":
            return {
                "available": self.box["available"],
                "backend": self.box["backend"],
                "assistant": "local-model" if self.model is not None else "local-rules",
                "assigned": self.assigned,
                "letters": LETTERS,
                "total": len(CASES),
                "limit_ms": LIMIT_MS,
                "max_runs": MAX_RUNS,
            }
        if action in ("discard", "interrupt"):
            with self.lock:
                require(self.session and data["visit"] == self.session.visit)
                if action == "interrupt":
                    require(self.session.trial and data["task"] == self.session.nonce)
                    self.session.interrupt.set()
                    return {"stopping": True}
                self._drop()
                return {"discarded": True}
        require(self.operation.acquire(blocking=False), "One check is already in progress.")
        try:
            with self.lock:
                self.touched = time.monotonic()
                if action == "start":
                    require(data["consent"] is True and self.box["available"] and not self.session)
                    require(not self.assigned or data["schedule"] == self.assigned)
                    self.session = Session(data["schedule"], self.box["backend"], self.model)
                    return {"visit": self.session.visit}
                session = self.session
                require(session and data["visit"] == session.visit)
            # Allow discard to cancel inference or execution while work is in flight.
            if action == "next":
                result = session.begin()
            elif action == "export":
                result = session.export()
            else:
                result = session.respond(action, data)
            with self.lock:
                require(session is self.session and not session.discarded.is_set())
                return result
        finally:
            self.operation.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "LocalStudy"
    sys_version = ""

    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5.0)

    def _send(self, code, payload, mime="application/json"):
        if type(payload) is not bytes:
            payload = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def send_error(self, code, *args, **kwargs):
        self._send(code, {"error": "Request declined."})

    def _local(self):
        return self.headers.get_all("Host") == [self.server.host] and not self.headers.get_all(
            "Transfer-Encoding"
        )

    def do_GET(self):
        if not self._local():
            return self.send_error(403)
        if self.path not in STATIC:
            return self.send_error(404)
        filename, mime = STATIC[self.path]
        self._send(200, Path(__file__).with_name(filename).read_bytes(), mime)

    def do_POST(self):
        tokens = self.headers.get_all("X-Study-Key", [])
        if (
            not self._local()
            or self.headers.get_all("Origin") != [self.server.origin]
            or len(tokens) != 1
            or not tokens[0].isascii()
            or not hmac.compare_digest(tokens[0], self.server.key)
        ):
            return self.send_error(403)
        if self.headers.get_all("Content-Type") != ["application/json"] or self.headers.get_all(
            "Content-Encoding"
        ):
            return self.send_error(415)
        sizes = self.headers.get_all("Content-Length", [])
        if len(sizes) != 1 or not re.fullmatch(r"[1-9][0-9]{0,4}", sizes[0]) or int(sizes[0]) > MAX_BODY:
            return self.send_error(413)
        action = self.path.removeprefix("/api/")
        if self.path != "/api/" + action or action not in FIELDS:
            return self.send_error(404)
        try:
            raw = self.rfile.read(int(sizes[0]))
            if len(raw) != int(sizes[0]):
                return self.send_error(400)
            data = read_object(raw.decode())
            result = self.server.visit.dispatch(action, data)
        except RequestError as exc:
            return self._send(400, {"error": str(exc)})
        except (ValueError, TypeError, RecursionError, OverflowError):
            return self.send_error(400)
        except Exception:
            return self._send(500, {"error": "The local check could not finish. Try again or discard."})
        self._send(200, result)


class StudyServer(ThreadingHTTPServer):
    def __init__(self, port, visit):
        self.visit = visit
        self.key = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.url = f"{self.origin}/#{self.key}"

    def service_actions(self):
        self.visit.expire()
        if self.visit.model:
            self.visit.model.release_idle()

    def handle_error(self, *_):
        # A disconnected tab must not put request data into terminal logs.
        pass

    def server_close(self):
        self.visit.expire(force=True)
        super().server_close()
