"""Loopback-only development and personal workbench server.

The same API dispatcher is testable without a socket. No database or accounts.
"""

from __future__ import annotations

import errno
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import threading
from typing import Callable, TYPE_CHECKING
from urllib.parse import unquote, urlsplit
import webbrowser

from .related import related
from . import service
from .lab import service as examples
from .json_input import read_object
from .intake import ImportFailure, fetch_issue
from .review import ReviewUnavailable

if TYPE_CHECKING:
    from .project import Project

STATIC = service.ROOT / "web" / "dist"
MAX_BODY = 256 * 1024
BENCHMARKS = {
    "/api/benchmarks": ("holdout", False),
    "/api/benchmarks/validation": ("validation", False),
    "/api/benchmarks/regression": ("original", False),
    "/api/benchmarks/v1": ("holdout", True),
    "/api/benchmarks/v1-regression": ("original", True),
}
ROUTES: dict[str, Callable[[dict], dict]] = {
    "/api/issue": lambda data: fetch_issue(data.get("url")),
    "/api/plan": service.analyze,
    "/api/examples/plan": examples.plan,
    "/api/examples/run": examples.investigate,
    "/api/examples/inspect": examples.preview_receipt,
    "/api/examples/replay": examples.verify,
    "/api/related": related,
    "/api/preview": service.preview,
    "/api/review": service.cross_check,
    "/api/run": service.investigate,
    "/api/pilot/check": service.pilot_check,
    "/api/replay": service.verify_export,
}
CSP = (
    "default-src 'self'; base-uri 'none'; form-action 'none'; "
    "object-src 'none'; frame-ancestors 'none'; img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; connect-src 'self'"
)


def _ui_version() -> str:
    index = STATIC / "index.html"
    return hashlib.sha256(index.read_bytes()).hexdigest() if index.is_file() else "unbuilt"


def _existing(port: int) -> bool:
    """Only reuse the local workbench when it serves the same frontend build."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", "/api/health")
        response = conn.getresponse()
        if response.status != 200:
            return False
        state = json.loads(response.read(512))
        return (
            isinstance(state, dict)
            and state.get("app") == "still-broken"
            and state.get("status") == "ok"
            and state.get("ui") == _ui_version()
            and not state.get("project")
        )
    except (ValueError, http.client.HTTPException, OSError):
        return False
    finally:
        conn.close()


class Workbench(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port: int = 8477) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.hosts = {f"{name}:{self.server_port}" for name in ("127.0.0.1", "localhost")}
        self.project: Project | None = None
        self.slots = threading.BoundedSemaphore(6)
        self.model_slots = threading.BoundedSemaphore(2)

    def get_request(self):
        socket, address = super().get_request()
        socket.settimeout(30)
        return socket, address


class Handler(BaseHTTPRequestHandler):
    server_version = "StillBroken"
    sys_version = ""
    server: Workbench

    def log_message(self, *args):
        # Neither pasted content nor issue URLs belong in server logs.
        pass

    def _send(self, body: bytes, mime: str, status: int = 200) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def _json(self, data: dict, status: int = 200) -> None:
        self._send(
            json.dumps(data, allow_nan=False, separators=(",", ":")).encode(),
            "application/json; charset=utf-8",
            status,
        )

    def _allowed(self) -> bool:
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        if (
            host not in self.server.hosts
            or origin
            and origin != f"http://{host}"
            or self.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}
        ):
            self._json({"error": "Open this workbench from its local address."}, 403)
            return False
        return True

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        if not self._allowed():
            return
        try:
            route = unquote(urlsplit(self.path).path)
            if route == "/api/bootstrap":
                boot = service.bootstrap()
                if local := getattr(self.server, "project", None):
                    boot["project"] = local.info()
                return self._json(boot)
            if route in {f"/api/pilot/{schedule}" for schedule in "ABCD"}:
                from benchmarks.pilot import packet

                return self._json(packet(route[-1]))
            if route == "/api/benchmarks/field":
                snapshot = service.ROOT / "benchmarks" / "field-results.json"
                return self._json(json.loads(snapshot.read_text(encoding="utf-8")))
            if route == "/api/benchmarks/transfer":
                from benchmarks.transfer import load_results

                return self._json(load_results())
            if route == "/api/benchmarks/location":
                from benchmarks import context_audit, location, location_audit

                return self._json(
                    {
                        **location.load_results(),
                        "audit": location_audit.load_results(),
                        "context": context_audit.load_results(),
                    }
                )
            if route == "/api/benchmarks/prospective":
                from benchmarks.prospective import load_results

                return self._json(load_results())
            if route == "/api/benchmarks/strength":
                from benchmarks.strength import load_results, strengthened_test

                studies = load_results()["studies"]
                return self._json(
                    {key: {**s, "test": strengthened_test(key)} for key, s in studies.items()}
                )
            if route == "/api/benchmarks/mutations":
                from benchmarks.mutations import extended_test, load_results

                return self._json({**load_results(), "extended_test": extended_test()})
            if route == "/api/benchmarks/consequences":
                from benchmarks.consequences import load_results

                return self._json(load_results())
            if route == "/api/benchmarks/decisions":
                from benchmarks.decision_study import load_results

                return self._json(load_results())
            if route in BENCHMARKS:
                dataset, initial = BENCHMARKS[route]
                return self._json(service.benchmark_results(dataset, initial=initial))
            if route == "/api/health":
                return self._json(
                    {
                        "status": "ok",
                        "app": "still-broken",
                        "ui": _ui_version(),
                        "project": bool(getattr(self.server, "project", None)),
                    }
                )
            # No arbitrary file serving, directory listings or SPA path fallback.
            public = {"", "/", "/index.html", "/favicon.svg"}
            if route in public or route.startswith("/assets/"):
                root = STATIC.resolve()
                path = (root / (route.lstrip("/") or "index.html")).resolve()
                if path.is_relative_to(root) and path.is_file():
                    mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
                    return self._send(path.read_bytes(), mime)
            self._json({"error": "Not found."}, 404)
        except (OSError, ValueError):
            self._json({"error": "This resource is unavailable."}, 404)

    def do_POST(self) -> None:
        if not self._allowed():
            return
        if self.path not in ROUTES:
            return self._json({"error": "Not found."}, 404)
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "Expected a JSON request."}, 415)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if (
                not 0 < n <= MAX_BODY
                or self.headers.get("Transfer-Encoding") is not None
                or len(self.headers.get_all("Content-Length", [])) != 1
            ):
                return self._json({"error": "Invalid request length. Shorten the report."}, 413)
            raw = self.rfile.read(n)
            if len(raw) != n:
                raise ValueError("Incomplete request.")
            data = read_object(raw.decode("utf-8"))
            slot = (
                self.server.model_slots
                if self.path == "/api/review"
                or self.path == "/api/plan"
                and data.get("mode") in ("device", "llm")
                else self.server.slots
            )
            if not slot.acquire(timeout=0.5):
                return self._json({"error": "The runner is busy. Try again in a moment."}, 429)
            try:
                if self.path == "/api/related":
                    result = related(data, project=getattr(self.server, "project", None))
                else:
                    result = ROUTES[self.path](data)
            finally:
                slot.release()
            self._json(result)
        except (json.JSONDecodeError, UnicodeError, RecursionError, TypeError, OverflowError):
            self._json({"error": "Check the report format and try again."}, 400)
        except ValueError as err:
            self._json({"error": str(err)[:240]}, 400)
        except (ImportFailure, ReviewUnavailable) as err:
            self._json({"error": str(err)}, 502)
        except TimeoutError:
            self._json({"error": "Request timed out."}, 408)
        except Exception:
            self._json({"error": "This request could not be completed. Try a smaller report."}, 500)


def serve(port: int = 8477, *, launch: bool = False, project: Project | None = None) -> None:
    if not (STATIC / "index.html").is_file():
        raise SystemExit("Build the frontend first. See README.md for setup instructions.")
    try:
        instance = Workbench(port)
    except OSError as exc:
        if not launch or exc.errno != errno.EADDRINUSE:
            raise
        if project is None and _existing(port):
            url = f"http://127.0.0.1:{port}/"
            print(f"Opening running workbench at {url}")
            webbrowser.open(url)
            return
        instance = Workbench(0)
    with instance as httpd:
        httpd.project = project
        url = f"http://127.0.0.1:{httpd.server_port}/"
        if project:
            info = project.info()
            print(
                f"Indexed {info['tests']} tests in {info['files']} files, {info['skipped']} files skipped."
            )
            url += "#/library/search"
        print(f"Still Broken?  {url}    Press Ctrl+C to stop.", flush=True)
        if launch:
            threading.Timer(0.4, webbrowser.open, [url]).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nWorkbench stopped.")
