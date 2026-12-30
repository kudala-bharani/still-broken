"""Serve repository workflows and the original release tools on the same loopback origin."""

from __future__ import annotations

import errno
import hmac
import http.client
import json
import threading
from urllib.parse import unquote, urlsplit
import webbrowser

from stillbroken import server as legacy
from stillbroken.json_input import read_object
from stillbroken.project import load_project

from . import model
from .jobs import Expired, Full
from .service import Service

API = "/api/repository"


class Handler(legacy.Handler):
    def _allowed(self):
        # Bootstrap carries the session capability. Apply the same origin
        # and header consistency checks to reads as to repository actions.
        if (
            len(self.headers.get_all("Host", [])) != 1
            or len(self.headers.get_all("Origin", [])) > 1
            or self.headers.get("Origin") == ""
            or len(self.headers.get_all("Sec-Fetch-Site", [])) > 1
            or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
            or any(
                key.lower() == "forwarded" or key.lower().startswith("x-forwarded-") for key in self.headers
            )
        ):
            self._json({"error": "Open this workbench from its local address."}, 403)
            return False
        return super()._allowed()

    def _json(self, data, status=200):
        route = (
            unquote(urlsplit(self.path).path) if status == 200 and self.command in {"GET", "HEAD"} else ""
        )
        if route == "/api/bootstrap":
            data = {**data, "repository": self.server.repository.info()}
        if route == "/api/health":
            service = self.server.repository
            data = {
                **data,
                "repository": True,
                "project": data["project"] or not service.project.example,
                "defaults": service.default_start,
                "model_ready": service.model is not None,
            }
        super()._json(data, status)

    def do_POST(self):
        if self.path != API:
            return super().do_POST()
        if not self._allowed():
            return
        expected = self.server.repository.secret
        token = self.headers.get("X-Workbench", "")
        if (
            len(self.headers.get_all("X-Workbench", [])) != 1
            or not token.isascii()
            or not hmac.compare_digest(token, expected)
        ):
            return self._json({"error": "This session changed. Reload the workbench."}, 403)
        if (
            len(self.headers.get_all("Content-Type", [])) != 1
            or self.headers.get_content_type() != "application/json"
            or self.headers.get("Content-Encoding") is not None
        ):
            return self._json({"error": "Use a JSON request."}, 415)
        try:
            length = self.headers.get("Content-Length", "")
            if (
                not length.isascii()
                or not length.isdigit()
                or len(length) > 7
                or not 0 < int(length) <= 2 * legacy.MAX_BODY
                or len(self.headers.get_all("Content-Length", [])) != 1
                or self.headers.get("Transfer-Encoding") is not None
            ):
                return self._json({"error": "Invalid request size."}, 413)
            data = self.rfile.read(int(length))
            if len(data) != int(length):
                raise ValueError("Incomplete request.")
            payload = read_object(data.decode("utf-8"))
            if not self.server.slots.acquire(timeout=0.4):
                raise Full
            try:
                result = self.server.repository.dispatch(payload)
            finally:
                self.server.slots.release()
            self._json(result)
        except Expired:
            self._json({"error": "This result has expired. Start a fresh check."}, 404)
        except Full:
            self._json({"error": "The local queue is full. Wait for a task to finish or stop one."}, 429)
        except (json.JSONDecodeError, UnicodeError, OverflowError, RecursionError, TypeError):
            self._json({"error": "The request contains an invalid value."}, 400)
        except ValueError as exc:
            self._json({"error": str(exc)[:220]}, 400)
        except TimeoutError:
            self._json({"error": "The request timed out."}, 408)
        except Exception:
            self._json({"error": "The local request failed. Check the inputs or reload."}, 500)


class Workbench(legacy.Workbench):
    def __init__(self, port: int, repository: Service):
        super().__init__(port)
        self.RequestHandlerClass = Handler
        self.repository = repository

    def service_actions(self):
        self.repository.expire()

    def server_close(self):
        super().server_close()
        if getattr(self, "repository", None):
            self.repository.close()


def _existing(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        data = json.loads(response.read(512))
        return (
            response.status == 200
            and data.get("app") == "still-broken"
            and data.get("status") == "ok"
            and data.get("repository") is True
            and data.get("project") is False
            and data.get("defaults") is True
            and data.get("model_ready") is model.installed()
            and data.get("ui") == legacy._ui_version()
        )
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def require_ui():
    if not (legacy.STATIC / "index.html").is_file():
        raise SystemExit("Build the web interface first or use the extracted offline ZIP. See README.md.")


def serve(project, *, port, launch, folder=None, with_model=True, backend="auto"):
    require_ui()
    repository = Service(project, with_model=with_model, backend=backend)
    server = None
    try:
        try:
            server = Workbench(port, repository)
        except OSError as exc:
            if not launch or exc.errno != errno.EADDRINUSE:
                raise
            if project.example and not folder and with_model and backend == "auto" and _existing(port):
                url = f"http://127.0.0.1:{port}/#/repository"
                print(f"Opening the running workbench at {url}", flush=True)
                webbrowser.open(url)
                return
            server = Workbench(0, repository)
        with server:
            if folder:
                try:
                    server.project = load_project(folder)
                except ValueError:
                    print("The release test library will use the included index.", flush=True)
            url = f"http://127.0.0.1:{server.server_port}/#/repository"
            total = project.base.info()["symbols"]
            print(f"Found {total} API definitions. {repository.isolation['detail']}", flush=True)
            print(f"Still Broken?  {url}    Press Ctrl+C to stop.", flush=True)
            if launch:
                threading.Timer(0.4, webbrowser.open, [url]).start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nWorkbench stopped.")
    finally:
        if server is None:
            repository.close()
