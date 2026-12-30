"""Run actual HTTP requests through the workbench handler in memory, without ports."""

from __future__ import annotations

from contextlib import redirect_stdout, redirect_stderr
from http.client import HTTPResponse
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from stillbroken import review, server, service
from stillbroken.runner._pins import wheel_dir

HOST = "127.0.0.1:8477"


class MemorySocket:
    """The minimal socket interface used by BaseHTTPRequestHandler and HTTPResponse."""

    def __init__(self, data):
        self.data = data
        self.sent = BytesIO()

    def makefile(self, *_args, **_kwargs):
        return BytesIO(self.data)

    def sendall(self, chunk):
        self.sent.write(chunk)


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.httpd = SimpleNamespace(
            hosts={HOST, "localhost:8477"},
            slots=MagicMock(),
            model_slots=MagicMock(),
        )
        self.enterContext(patch.object(review, "available", return_value=False))

    def request(self, method, path, *, headers=None, payload=b""):
        fields = {"Host": HOST}
        if method == "POST":
            fields.update({"Content-Type": "application/json", "Content-Length": str(len(payload))})
        fields.update(headers or {})
        lines = [f"{method} {path} HTTP/1.1"]
        for key, value in fields.items():
            if value is not None:
                lines.append(f"{key}: {value}")
        request = MemorySocket(("\r\n".join(lines) + "\r\n\r\n").encode() + payload)
        server.Handler(request, ("127.0.0.1", 1234), self.httpd)
        wire = request.sent.getvalue()
        if method == "HEAD":
            # HTTPResponse.read() hides unexpected HEAD bodies, so also inspect the wire.
            self.assertEqual(wire.partition(b"\r\n\r\n")[2], b"")
        with HTTPResponse(MemorySocket(wire), method=method) as response:
            response.begin()
            return response.status, response.headers, response.read()

    def post(self, path, data, headers=None):
        status, _, raw = self.request("POST", path, payload=json.dumps(data).encode(), headers=headers)
        return status, json.loads(raw)

    def test_health_headers_and_bodyless_head(self):
        status, headers, raw = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["status"], "ok")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertIn("connect-src 'self'", headers["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        status, headers, body = self.request("HEAD", "/api/health")
        self.assertEqual((status, body), (200, b""))
        self.assertEqual(int(headers["Content-Length"]), len(raw))

    def test_invalid_host_and_cross_origin_requests_stop_before_dispatch(self):
        invalid = [
            {"Host": None},
            {"Host": "localhost:9000"},
            {"Host": "example.test:8477"},
            {"Origin": "null"},
            {"Origin": "https://example.test"},
            {"Origin": "http://localhost:8477"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Sec-Fetch-Site": "same-site"},
        ]
        with patch.object(server, "fetch_issue") as fetch:
            for headers in invalid:
                with self.subTest(headers=headers):
                    self.assertEqual(self.request("GET", "/api/bootstrap", headers=headers)[0], 403)
                    self.assertEqual(self.post("/api/issue", {}, headers)[0], 403)
            fetch.assert_not_called()
        ok = {"Host": "localhost:8477", "Origin": "http://localhost:8477", "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.request("GET", "/api/bootstrap", headers=ok)[0], 200)

    def test_invalid_lengths_and_non_json_requests(self):
        for fields, status in [
            ({"Content-Type": "text/plain"}, 415),
            ({"Content-Type": None}, 415),
            ({"Content-Length": "0"}, 413),
            ({"Content-Length": "-1"}, 413),
            ({"Content-Length": None}, 413),
            ({"Transfer-Encoding": "chunked"}, 413),
            ({"Content-Length": str(server.MAX_BODY + 1)}, 413),
            ({"content-length": "2"}, 413),
            ({"Content-Length": "4"}, 400),
        ]:
            with self.subTest(fields=fields):
                self.assertEqual(
                    self.request("POST", "/api/plan", headers=fields, payload=b"{}")[0], status
                )
        self.httpd.slots.acquire.assert_not_called()

    def test_rejects_invalid_utf8_ambiguous_consent_and_nonfinite_numbers(self):
        for raw in (
            b"null",
            b"[]",
            b'"one"',
            b"{",
            b"\xff",
            b'{"mode":"llm","provider_consent":false,"provider_consent":true}',
            b'{"params":{"typed":true,"typed":false}}',
            b'{"a":NaN}',
            b'{"a":-Infinity}',
            b'{"a":1e999}',
        ):
            with self.subTest(payload=raw):
                self.assertEqual(self.request("POST", "/api/plan", payload=raw)[0], 400)
        self.httpd.model_slots.acquire.assert_not_called()
        self.httpd.slots.acquire.assert_not_called()

    def test_static_files_are_limited_to_the_built_public_assets(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "dist"
            assets = root / "assets"
            assets.mkdir(parents=True)
            (root / "index.html").write_text("<p>Example</p>")
            (assets / "app.js").write_text("console.log(1)")
            (root / "internal.txt").write_text("unpublished")
            outside = Path(folder) / "private.txt"
            outside.write_text("outside")
            (assets / "external.txt").symlink_to(outside)
            with patch.object(server, "STATIC", root):
                self.assertEqual(self.request("GET", "/")[2], b"<p>Example</p>")
                status, headers, content = self.request("GET", "/assets/app.js?v=2")
                self.assertEqual((status, content), (200, b"console.log(1)"))
                self.assertIn("javascript", headers["Content-Type"])
                for path in ("/internal.txt", "/assets/", "/assets/external.txt", "/missing"):
                    self.assertEqual(self.request("GET", path)[0], 404)

    def test_benchmark_views_are_routed_to_distinct_snapshots(self):
        views = [
            ("", "holdout", False),
            ("/validation", "validation", False),
            ("/regression", "original", False),
            ("/v1", "holdout", True),
            ("/v1-regression", "original", True),
        ]
        with patch.object(service, "benchmark_results", return_value={"example": True}) as load:
            for suffix, dataset, initial in views:
                with self.subTest(suffix=suffix):
                    status, _, raw = self.request("GET", "/api/benchmarks" + suffix)
                    self.assertEqual((status, json.loads(raw)), (200, {"example": True}))
                    load.assert_called_with(dataset, initial=initial)
            load.side_effect = ValueError("sensitive path")
            status, _, raw = self.request("GET", "/api/benchmarks")
            self.assertEqual(status, 404)
            self.assertNotIn(b"sensitive path", raw)

    def test_recorded_studies_are_readable_without_starting_a_worker(self):
        with patch("stillbroken.runner.run_matrix") as start, patch.object(service, "analyze") as analyze:
            for suffix, key, size in (
                ("decisions", "cases", 20),
                ("field", "labels", 50),
                ("consequences", "plans", 28),
                ("mutations", "variants", 6),
            ):
                with self.subTest(study=suffix):
                    status, _, raw = self.request("GET", "/api/benchmarks/" + suffix)
                    self.assertEqual(status, 200)
                    self.assertEqual(len(json.loads(raw)[key]), size)
                    if suffix == "mutations":
                        self.assertIn("UserDict", json.loads(raw)["extended_test"])
            start.assert_not_called()
            analyze.assert_not_called()

    def test_review_packets_hide_answers_and_serve_no_invalid_schedule(self):
        for key in "ABCD":
            status, _, text = self.request("GET", "/api/pilot/" + key)
            data = json.loads(text)
            self.assertEqual((status, len(data["tasks"]), data["schedule"]), (200, 8, key))
            for task in data["tasks"]:
                self.assertEqual(set(task), {"arm", "id", "body"})
        self.assertEqual(self.request("GET", "/api/pilot/unknown")[0], 404)
        self.assertEqual(self.request("GET", "/api/pilot/check")[0], 404)

    @unittest.skipUnless(wheel_dir().exists(), "Verify the pinned releases first.")
    def test_reviewer_sees_evidence_without_advice_and_cannot_change_pins(self):
        inputs = {
            "probe_id": "jsonpath-nonmapping",
            "params": {"operations": "update", "inputs": "list"},
            "reported": "1.8.0",
            "target_python": "3.10",
        }
        status, sample = self.post("/api/pilot/check", inputs)
        self.assertEqual(status, 200)
        self.assertEqual(set(sample), {"matrix", "test", "warnings"})
        self.assertNotIn("candidate", json.dumps(sample))
        self.assertIn("python", [w["kind"] for w in sample["warnings"]])
        for extra in ({"versions": ["1.7.0"]}, {"code": "no"}, {"reported": "main"}):
            self.assertEqual(self.post("/api/pilot/check", inputs | extra)[0], 400)

    def test_study_views_have_no_execution_or_provider_dependency(self):
        with (
            patch.object(service.runner, "run_matrix", side_effect=AssertionError),
            patch.object(review, "device_plan", side_effect=AssertionError),
        ):
            for study, key in (
                ("prospective", "cases"),
                ("strength", "jsonpath-nonmapping"),
                ("location", "audit"),
            ):
                status, _, raw = self.request("GET", "/api/benchmarks/" + study)
                self.assertEqual(status, 200)
                if study == "strength":
                    self.assertEqual(len(json.loads(raw)), 2)
                else:
                    self.assertIn(key, json.loads(raw))

    def test_local_project_is_bound_at_startup_and_never_chosen_by_request_path(self):
        from stillbroken.project import build

        data = {"package": "project", "report": {"body": "purchase invoice total"}}
        self.assertEqual(self.post("/api/related", data)[0], 400)
        self.assertEqual(self.post("/api/related", data | {"project": "."})[0], 400)
        self.httpd.project = build(
            {
                "tests": [
                    {
                        "name": "test_invoice",
                        "line": 3,
                        "end": 5,
                        "path": "tests/test_pay.py",
                        "calls": ["purchase"],
                        "terms": [],
                    }
                ],
                "skipped": 0,
            }
        )
        status, _, raw = self.request("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["project"], {"tests": 1, "files": 1, "skipped": 0})
        self.assertNotIn(b"test_pay.py", raw)
        status, result = self.post("/api/related", data)
        self.assertEqual(status, 200)
        self.assertEqual(result["results"]["keyword"][0]["node"], "tests/test_pay.py::test_invoice")
        self.assertNotIn("invoice total", json.dumps(result))
        self.assertEqual(self.post("/api/related", data | {"project": "."})[0], 400)
        self.assertEqual(self.request("GET", "/tests/test_pay.py")[0], 404)
        self.assertEqual(self.post("/api/run", data)[0], 400)

    def test_issue_import_is_explicit_and_quiet(self):
        url = "https://github.com/pallets/click/issues/3185"
        with (
            patch.object(server, "fetch_issue", return_value={"number": 3185}) as fetch,
            redirect_stderr(StringIO()) as log,
        ):
            self.assertEqual(self.request("GET", "/api/issue")[0], 404)
            self.assertEqual(self.post("/api/issue", {"url": url}), (200, {"number": 3185}))
            fetch.assert_called_once_with(url)
            self.assertNotIn(url, log.getvalue())
        self.assertEqual(self.post("/api/unlisted", {})[0], 404)

    def test_model_and_runner_capacity_is_separate(self):
        self.httpd.model_slots.acquire.return_value = False
        self.assertEqual(self.post("/api/plan", {"mode": "llm"})[0], 429)
        self.assertEqual(self.post("/api/plan", {"mode": "device"})[0], 429)
        self.assertEqual(self.post("/api/review", {})[0], 429)
        self.httpd.model_slots.release.assert_not_called()
        status, result = self.post("/api/preview", {"probe_id": "click-typed-flag", "params": {}})
        self.assertEqual(status, 200)
        self.assertTrue(result["checks"])
        self.httpd.slots.release.assert_called_once()
        self.httpd.slots.acquire.return_value = False
        self.assertEqual(self.post("/api/run", {})[0], 429)
        self.httpd.slots.release.assert_called_once()

    def test_review_reports_an_incomplete_selection_without_running_tests(self):
        report = next(item for item in service.EXAMPLES if item["id"] == "jsonpath-fields")
        selection = {
            "report": report,
            "package": "jsonpath-ng",
            "probe_id": "jsonpath-nonmapping",
            "params": {"operations": "update"},
        }
        with patch.object(service.runner, "run_matrix") as run:
            status, review_result = self.post("/api/review", selection)
            self.assertEqual((status, review_result["verdict"]), (200, "gap"))
            self.assertCountEqual(review_result["missing"], ["Filter a string", "Filter a list"])
            self.httpd.model_slots.release.assert_called_once()
            self.assertEqual(self.post("/api/run", selection)[0], 400)
            run.assert_not_called()

    def test_errors_release_capacity_and_redact_internal_failures(self):
        for exc, expected in (
            (server.ImportFailure("Import failed."), 502),
            (review.ReviewUnavailable("Unavailable."), 502),
            (TimeoutError("internal details"), 408),
            (RuntimeError("internal details"), 500),
        ):
            self.httpd.slots.reset_mock()
            with self.subTest(error=type(exc)), patch.object(server, "fetch_issue", side_effect=exc):
                status, data = self.post("/api/issue", {"url": "placeholder"})
                self.assertEqual(status, expected)
                self.assertNotIn("internal details", data["error"])
                self.httpd.slots.release.assert_called_once()

    @unittest.skipUnless(wheel_dir().exists(), "Fetch pinned wheels for the execution test.")
    def test_local_report_to_live_evidence(self):
        report = next(item for item in service.EXAMPLES if item["id"] == "click-flag")
        status, proposal = self.post("/api/plan", {"report": report, "package": "click", "mode": "local"})
        self.assertEqual((status, proposal["status"]), (200, "ready"))
        plan = {key: proposal[key] for key in ("probe_id", "params")}
        status, preview = self.post("/api/preview", plan)
        self.assertEqual(status, 200)
        plan.update(reported=proposal["reported_version"], versions=["8.2.0", "8.2.1"])
        status, run = self.post("/api/run", plan)
        self.assertEqual(status, 200)
        self.assertEqual(run["decision"]["candidate"], "8.2.1")
        self.assertEqual(run["fingerprint"], service.fingerprint(run["matrix"]))
        for row in run["matrix"]["releases"]:
            self.assertEqual([c["id"] for c in row["checks"]], [c["id"] for c in preview["checks"]])

    def test_replay_rejects_invalid_exports_before_running(self):
        with patch.object(service.runner, "run_matrix") as run:
            for data in ({}, {"schema": True}, {"schema": 2}, {"schema": 1, "matrix": {}}):
                with self.subTest(data=data):
                    status, error = self.post("/api/replay", data)
                    self.assertEqual(status, 400)
                    self.assertTrue(error["error"])
            run.assert_not_called()

    @unittest.skipUnless(wheel_dir().exists(), "Fetch pinned wheels for live API replay.")
    def test_replay_regenerates_attachments_and_distinguishes_drift_from_tampering(self):
        selection = {
            "probe_id": "click-typed-flag",
            "params": {"name": "version"},
            "reported": "8.2.0",
            "versions": ["8.2.0", "8.2.1"],
        }
        status, original = self.post("/api/run", selection)
        self.assertEqual(status, 200)
        saved = dict(original, test="Untrusted source", draft="Untrusted claim")
        status, replay = self.post("/api/replay", saved)
        self.assertEqual(status, 200)
        self.assertIs(replay["matches"], True)
        for field in ("test", "draft", "fingerprint", "decision"):
            self.assertEqual(replay["evidence"][field], original[field])

        saved["decision"] = dict(original["decision"], candidate="8.2.0")
        status, replay = self.post("/api/replay", saved)
        self.assertEqual(status, 200)
        self.assertIs(replay["matches"], False)
        self.assertEqual(replay["evidence"]["decision"], original["decision"])

        saved["fingerprint"] = "0" * 64
        with patch.object(service.runner, "run_matrix") as run:
            self.assertEqual(self.post("/api/replay", saved)[0], 400)
            run.assert_not_called()


class StartupTests(unittest.TestCase):
    def test_loopback_binding_and_hosts_use_the_assigned_port(self):
        with (
            patch.object(server.ThreadingHTTPServer, "__init__", autospec=True, return_value=None) as bind,
            patch.object(server.Workbench, "server_port", 9123, create=True),
        ):
            local = server.Workbench(0)
            bind.assert_called_once_with(local, ("127.0.0.1", 0), server.Handler)
            self.assertEqual(local.hosts, {"127.0.0.1:9123", "localhost:9123"})

    def test_startup_requires_an_index_and_opens_only_the_bound_loopback_port(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(server, "STATIC", Path(folder)),
            patch.object(server, "Workbench") as workbench,
            patch.object(server.threading, "Timer") as timer,
            redirect_stdout(StringIO()),
        ):
            with self.assertRaises(SystemExit):
                server.serve()
            workbench.assert_not_called()
            (Path(folder) / "index.html").touch()
            live = workbench.return_value.__enter__.return_value
            live.server_port = 9123
            live.serve_forever.side_effect = KeyboardInterrupt
            server.serve(0)
            timer.assert_not_called()
            server.serve(0, launch=True)
            self.assertEqual(timer.call_args.args[-1], ["http://127.0.0.1:9123/"])
            timer.return_value.start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
