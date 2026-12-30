"""The study API accepts a narrow loopback visit. No browser or remote network required."""

from http.client import HTTPConnection
import json
import threading
import unittest

from workbench.study.server import IDLE_SECONDS, MAX_BODY, StudyServer, Visit


class LocalStudyTests(unittest.TestCase):
    def setUp(self):
        visit = Visit({"backend": "macos", "available": True})
        try:
            self.server = StudyServer(0, visit)
        except PermissionError:
            self.skipTest("This host prevents loopback listeners")
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, path="/api/setup", *, method="POST", data=None, body=None, headers=None, extra=()):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.putrequest(method, path, skip_host=True)
            fields = {"Host": self.server.host}
            if method == "POST":
                if body is None:
                    body = json.dumps(data if data is not None else {}).encode()
                fields.update(
                    {
                        "X-Study-Key": self.server.key,
                        "Origin": self.server.origin,
                        "Content-Length": str(len(body)),
                        "Content-Type": "application/json",
                    }
                )
            fields.update(headers or {})
            for key, value in [*fields.items(), *extra]:
                if value is not None:
                    conn.putheader(key, value)
            conn.endheaders(body)
            result = conn.getresponse()
            return result.status, result.read(), result.headers
        finally:
            conn.close()

    def test_no_answer_key_or_session_capability_in_static_files(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        for path in ("/", "/study.js", "/study.css"):
            status, body, headers = self.request(path, method="GET")
            self.assertEqual(status, 200)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["X-Frame-Options"], "DENY")
            self.assertIn("connect-src 'self'", headers["Content-Security-Policy"])
            self.assertNotIn(self.server.key.encode(), body)
            for marker in (b"voicenotes", b"claimtags", b"pickup_code", b"r01", b"localStorage"):
                self.assertNotIn(marker, body)
        for path in ("/cases.py", "/../cases.py", "/index.html", "/api/export", "/?token=unsafe"):
            self.assertEqual(self.request(path, method="GET")[0], 404)
        self.assertEqual(self.request("/", method="GET", headers={"Host": "foreign.invalid"})[0], 403)

    def test_strict_host_origin_capability_and_body_framing(self):
        self.assertEqual(self.request()[0], 200)
        for key, value in (
            ("Origin", "null"),
            ("Origin", "https://foreign.invalid"),
            ("Origin", None),
            ("Host", "localhost"),
            ("Host", "127.0.0.1"),
            ("X-Study-Key", "wrong"),
            ("X-Study-Key", None),
            ("Transfer-Encoding", "chunked"),
        ):
            with self.subTest(header=key):
                self.assertEqual(self.request(headers={key: value})[0], 403)
        for key, value in (
            ("Host", self.server.host),
            ("X-Study-Key", self.server.key),
            ("Origin", self.server.origin),
            ("Content-Length", "2"),
            ("Content-Type", "application/json"),
        ):
            self.assertGreaterEqual(self.request(extra=((key, value),))[0], 400)
        for headers in ({"Content-Type": "text/plain"}, {"Content-Encoding": "gzip"}):
            self.assertEqual(self.request(headers=headers)[0], 415)
        for value in ("-2", "0", None, str(MAX_BODY + 1)):
            self.assertEqual(self.request(headers={"Content-Length": value})[0], 413)
        for body in (b"[]", b'{"visit":"private","visit":true}', b'{"name":"private"}', b"\xff"):
            status, raw, _ = self.request(body=body)
            self.assertEqual(status, 400)
            self.assertNotIn(b"private", raw)

    def test_private_visit_checks_task_and_session_tokens(self):
        data = dict(schedule="A", consent=True)
        status, body, _ = self.request("/api/start", data=data)
        self.assertEqual(status, 200)
        token = json.loads(body)
        self.assertEqual(self.request("/api/start", data=data)[0], 400)
        self.assertEqual(self.request("/api/next", data={"visit": "other"})[0], 400)
        status, task, _ = self.request("/api/next", data=token)
        self.assertEqual(status, 200)
        task = json.loads(task)
        self.assertNotIn("answer", task)
        self.assertNotIn("expected", task)
        payload = dict(token, task="old", choice="skip", proof=None)
        self.assertEqual(self.request("/api/answer", data=payload)[0], 400)
        payload["task"] = task["task"]
        self.assertEqual(self.request("/api/answer", data=payload)[0], 200)
        self.assertEqual(self.request("/api/answer", data=payload)[0], 400)
        self.assertEqual(self.request("/api/export", data=token)[0], 400)
        self.assertEqual(self.request("/api/discard", data=token)[0], 200)
        self.assertEqual(self.request("/api/next", data=token)[0], 400)

    def test_idle_forgetting_is_independent_of_browser_close(self):
        _, raw, _ = self.request("/api/start", data={"consent": True, "schedule": "A"})
        visit = self.server.visit
        event = visit.session.discarded
        visit.touched -= IDLE_SECONDS + 1
        visit.expire()
        self.assertTrue(event.is_set())
        self.assertIsNone(visit.session)
        self.assertEqual(self.request("/api/next", data=json.loads(raw))[0], 400)
