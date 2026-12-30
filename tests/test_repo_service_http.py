"""HTTP session limits and actual approval flow on an optional loopback-only listener."""

from contextlib import redirect_stdout
import errno
from http.client import HTTPConnection, HTTPResponse
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from workbench import jobs, server, service

HOST = "127.0.0.1:8477"


class MemorySocket:
    def __init__(self, data):
        self.content = data
        self.sent = BytesIO()

    def makefile(self, *_args, **_kwargs):
        return BytesIO(self.content)

    def sendall(self, part):
        self.sent.write(part)


class HandlerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = service.open_project()

    def setUp(self):
        self.enterContext(
            patch.object(server.legacy.service, "bootstrap", return_value={"version": "legacy"})
        )
        self.enterContext(patch.object(service.isolate, "available", return_value={"available": False}))
        self.app = service.Service(self.project, with_model=False)
        self.addCleanup(self.app.close)
        self.httpd = SimpleNamespace(
            hosts={HOST, "localhost:8477"}, repository=self.app, slots=threading.BoundedSemaphore(1)
        )

    def request(self, path=server.API, method="POST", data=None, *, payload=None, headers=None, extra=()):
        fields = {"Host": HOST}
        if method == "POST":
            if payload is None:
                payload = json.dumps({"op": "activity"} if data is None else data).encode()
            fields.update(
                {
                    "Content-Type": "application/json",
                    "Content-Length": str(len(payload)),
                    "Origin": "http://" + HOST,
                    "Sec-Fetch-Site": "same-origin",
                    "X-Workbench": self.app.secret,
                }
            )
        fields.update(headers or {})
        lines = [f"{method} {path} HTTP/1.1"]
        lines.extend(f"{key}: {val}" for key, val in [*fields.items(), *extra] if val is not None)
        client = MemorySocket(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + (payload or b""))
        server.Handler(client, ("127.0.0.1", 12345), self.httpd)
        raw = client.sent.getvalue()
        if method == "HEAD":
            self.assertEqual(raw.partition(b"\r\n\r\n")[2], b"")
        with HTTPResponse(MemorySocket(raw), method=method) as response:
            response.begin()
            return response.status, response.read(), response.headers

    def test_capability_only_in_bootstrap_and_inherited_response_protections(self):
        for path in ("/api/bootstrap", "/api/bootstrap?refresh=1", "/api/health", "/api/health?fresh=1"):
            status, body, headers = self.request(path, "GET")
            self.assertEqual(status, 200)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertNotIn("Access-Control-Allow-Origin", headers)
            self.assertEqual(headers["Referrer-Policy"], "no-referrer")
            self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            parsed = json.loads(body)
            if "bootstrap" in path:
                self.assertEqual(parsed["version"], "legacy")
                self.assertEqual(parsed["repository"]["token"], self.app.secret)
            else:
                self.assertIs(parsed["repository"], True)
                self.assertFalse(parsed["project"])
                self.assertFalse(parsed["defaults"])
                self.assertFalse(parsed["model_ready"])
                self.assertNotIn(self.app.secret.encode(), body)
            status, empty, metadata = self.request(path, "HEAD")
            self.assertEqual((status, empty, int(metadata["Content-Length"])), (200, b"", len(body)))
        self.assertEqual(self.request(method="GET")[0], 404)
        self.assertEqual(self.request(path=server.API + "?action=other")[0], 404)
        self.assertEqual(self.request(path="/api/unknown")[0], 404)

    def test_origin_host_and_forwarding_checks_cover_reads_and_writes(self):
        bad = (
            {"Host": None},
            {"Host": "localhost"},
            {"Host": "example.test:8477"},
            {"Origin": "http://localhost:8477"},
            {"Origin": "https://example.test"},
            {"Origin": ""},
            {"Origin": "null"},
            {"Sec-Fetch-Site": "same-site"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Forwarded": "for=example.test"},
            {"X-Forwarded-Host": HOST},
            {"X-Forwarded-For": "127.0.0.1"},
        )
        with patch.object(self.app, "dispatch") as action:
            for fields in bad:
                for path, method in ((server.API, "POST"), ("/api/bootstrap", "GET")):
                    with self.subTest(headers=fields, method=method):
                        status, body, _ = self.request(path, method, headers=fields)
                        self.assertEqual(status, 403)
                        self.assertNotIn(self.app.secret.encode(), body)
            for key, value in (
                ("Host", HOST),
                ("Origin", "http://" + HOST),
                ("Sec-Fetch-Site", "same-origin"),
            ):
                repeated = ((key, value),)
                self.assertEqual(self.request(extra=repeated)[0], 403)
                self.assertEqual(
                    self.request("/api/bootstrap", "GET", headers={key: value}, extra=repeated)[0], 403
                )
            action.assert_not_called()
        valid = {"Host": "localhost:8477", "Origin": "http://localhost:8477"}
        self.assertEqual(self.request(headers=valid)[0], 200)

    def test_token_and_framing_checks_precede_dispatch(self):
        with patch.object(self.app, "dispatch") as action:
            for value in (None, "", "other-session", "é"):
                self.assertEqual(self.request(headers={"X-Workbench": value})[0], 403)
            self.assertEqual(self.request(extra=(("X-Workbench", self.app.secret),))[0], 403)
            for value in ("text/plain", None, "application/xml"):
                self.assertEqual(self.request(headers={"Content-Type": value})[0], 415)
            self.assertEqual(self.request(headers={"Content-Encoding": "gzip"})[0], 415)
            self.assertEqual(self.request(extra=(("Content-Type", "application/json"),))[0], 415)
            self.assertEqual(self.request(headers={"Transfer-Encoding": "chunked"})[0], 413)
            for value in (None, "", "0", "-1", "+4", "9" * 9, str(server.legacy.MAX_BODY * 2 + 1)):
                self.assertEqual(self.request(headers={"Content-Length": value})[0], 413)
            self.assertEqual(self.request(extra=(("Content-Length", "2"),))[0], 413)
            self.assertEqual(self.request(payload=b"{}", headers={"Content-Length": "10"})[0], 400)
            action.assert_not_called()

    def test_json_grammar_and_errors_are_sanitized(self):
        for wire in (
            b"[]",
            b"null",
            b'{"op":"activity","op":"clear"}',
            b"\xff",
            b'{"op":"item","x":NaN}',
            b'{"x":1e9999}',
            b"{" * 3000,
        ):
            with self.subTest(body=wire[:15]):
                self.assertEqual(self.request(payload=wire)[0], 400)
        for exc, status in (
            (jobs.Full, 429),
            (jobs.Expired, 404),
            (TimeoutError, 408),
            (RuntimeError, 500),
            (TypeError, 400),
        ):
            with (
                self.subTest(exc=exc),
                patch.object(self.app, "dispatch", side_effect=exc("private diagnostic")),
            ):
                code, raw, _ = self.request()
                self.assertEqual(code, status)
                self.assertNotIn(b"private diagnostic", raw)
                self.assertIn("error", json.loads(raw))
        self.assertEqual(self.request(data={"op": "job", "id": "unknown"})[0], 404)
        self.assertEqual(self.request(data={"op": "other"})[0], 400)
        self.assertEqual(self.request()[0], 200)

    def test_admission_control_releases_slots_on_error_and_rejects_overload(self):
        with patch.object(self.httpd, "slots") as capacity:
            capacity.acquire.return_value = False
            self.assertEqual(self.request()[0], 429)
            capacity.release.assert_not_called()
            capacity.acquire.return_value = True
            self.assertEqual(self.request(data={"op": "unknown"})[0], 400)
            capacity.release.assert_called_once_with()
            self.assertEqual(self.request()[0], 200)
            self.assertEqual(capacity.release.call_count, 2)

    def test_legacy_dispatch_stays_separate_from_the_workspace(self):
        payload = {"op": "clear"}
        with patch.dict(server.legacy.ROUTES, {"/api/local-fixture": lambda data: {"legacy": data}}):
            with patch.object(self.app, "dispatch") as repository:
                status, body, _ = self.request(
                    "/api/local-fixture", data=payload, headers={"X-Workbench": None}
                )
                self.assertEqual((status, json.loads(body)), (200, {"legacy": payload}))
                repository.assert_not_called()


class StartupTests(unittest.TestCase):
    def test_reuse_only_identical_default_session_and_model_availability(self):
        state = {
            "app": "still-broken",
            "status": "ok",
            "repository": True,
            "project": False,
            "defaults": True,
            "model_ready": True,
            "ui": "current",
        }
        with (
            patch.object(server.legacy, "_ui_version", return_value="current"),
            patch.object(server.model, "installed", return_value=True),
            patch.object(server.http.client, "HTTPConnection") as http,
        ):
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(state)
            self.assertTrue(server._existing(8477))
            http.assert_called_once_with("127.0.0.1", 8477, timeout=1)
            http.return_value.request.assert_called_once_with("GET", "/api/health")
            for key, value in dict(
                app="other",
                status="starting",
                repository=False,
                project=True,
                defaults=False,
                model_ready=False,
                ui="stale",
            ).items():
                response.read.return_value = json.dumps(dict(state, **{key: value}))
                self.assertFalse(server._existing(8477), key)
            for raw in (b"broken", b"[]", b"{}", b"null"):
                response.read.return_value = raw
                self.assertFalse(server._existing(8477))
            response.read.return_value = json.dumps(state)
            response.status = 503
            self.assertFalse(server._existing(8477))
            http.return_value.getresponse.side_effect = TimeoutError
            self.assertFalse(server._existing(8477))
            self.assertEqual(http.call_count, http.return_value.close.call_count)

    def test_busy_default_port_does_not_open_another_project(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(server.legacy, "STATIC", Path(folder)),
            patch.object(server, "Service") as service_factory,
            patch.object(server, "Workbench") as workbench,
            patch.object(server, "_existing", return_value=True) as existing,
            patch.object(server.threading, "Timer") as timer,
            patch.object(server.webbrowser, "open") as open_browser,
            redirect_stdout(StringIO()),
        ):
            project = Mock(example=True)
            project.base.info.return_value = {"symbols": 4}
            service_factory.return_value.isolation = {"detail": "Test fixture"}
            with self.assertRaises(SystemExit):
                server.serve(project, port=8477, launch=True)
            service_factory.assert_not_called()
            (Path(folder) / "index.html").touch()
            busy = OSError(errno.EADDRINUSE, "Busy")
            workbench.side_effect = busy
            server.serve(project, port=8477, launch=True)
            open_browser.assert_called_once_with("http://127.0.0.1:8477/#/repository")
            service_factory.return_value.close.assert_called_once_with()
            timer.assert_not_called()
            existing.reset_mock()
            workbench.side_effect = [busy, MagicMock(server_port=9922)]
            project.example = False
            server.serve(project, port=8477, launch=True)
            existing.assert_not_called()
            self.assertEqual(timer.call_args.args[-1], ["http://127.0.0.1:9922/#/repository"])
            self.assertEqual(workbench.call_args.args[0], 0)
            workbench.side_effect = busy
            with self.assertRaises(OSError):
                server.serve(project, port=8477, launch=False)


@unittest.skipUnless(
    os.environ.get("STILLBROKEN_TEST_BOX"), "Set STILLBROKEN_TEST_BOX for loopback and real isolation"
)
class LiveServerTests(unittest.TestCase):
    def test_full_browser_contract_and_independent_receipt_recheck(self):
        app = service.Service(
            service.open_project(), with_model=False, backend=os.environ["STILLBROKEN_TEST_BOX"]
        )
        self.addCleanup(app.close)
        self.assertTrue(app.isolation["available"])
        httpd = server.Workbench(0, app)
        self.addCleanup(httpd.server_close)
        self.assertEqual(httpd.server_address[0], "127.0.0.1")
        thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(httpd.shutdown)
        host = f"127.0.0.1:{httpd.server_port}"

        def request(data=None, status=200):
            conn = HTTPConnection("127.0.0.1", httpd.server_port, timeout=5)
            try:
                if data is None:
                    conn.request("GET", "/api/bootstrap")
                else:
                    headers = {
                        "Content-Type": "application/json",
                        "Origin": "http://" + host,
                        "Sec-Fetch-Site": "same-origin",
                        "X-Workbench": token,
                    }
                    conn.request("POST", server.API, body=json.dumps(data), headers=headers)
                response = conn.getresponse()
                result = json.loads(response.read())
                self.assertEqual(response.status, status, result.get("error"))
                return result
            finally:
                conn.close()

        def finish(task):
            deadline = time.monotonic() + 80
            while time.monotonic() < deadline:
                current = request({"op": "job", "id": task["id"]})
                if current["state"] not in jobs.ACTIVE:
                    self.assertEqual(current["state"], "done", current["error"])
                    return current["result"]
                time.sleep(0.025)
            self.fail("Timed out waiting for isolated work")

        with patch.object(server.legacy.service, "bootstrap", return_value={}):
            init = request()["repository"]
        token = init["token"]
        item = init["examples"][0]
        report = {"title": item["title"], "body": item["body"]}
        plan = finish(request({"op": "investigate", "report": report, "use_model": False}))["draft"]
        preview = request({"op": "prepare", **{k: plan[k] for k in ("kind", "call", "literal")}})
        self.assertEqual(request({"op": "activity"})["totals"]["probes"], 0)
        request({"op": "check", "ticket": preview["ticket"]}, status=400)
        approval = {"op": "check", "ticket": preview["ticket"], "approved": True}
        result = finish(request(approval))
        self.assertEqual(result["verdict"], "changed_to_expected")
        self.assertTrue(result["test"]["verified"])
        self.assertEqual(result["test"]["sha256"], preview["test"]["sha256"])
        request(approval, status=400)
        second = request({"op": "prepare", "receipt": result["receipt_text"]})
        repeated = finish(request({"op": "check", "ticket": second["ticket"], "approved": True}))
        self.assertTrue(repeated["replayed"])
        self.assertEqual(request({"op": "activity"})["totals"]["probes"], 12)
        self.assertEqual(request({"op": "clear"})["recent"], [])
