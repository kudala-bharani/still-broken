"""Local case picker and project boundaries. No downloaded cache or live worker required."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
from http.client import HTTPMessage
from io import BytesIO
import json
from pathlib import Path
from pprint import pformat
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from scripts import replay_issue
from workbench import jobs, server, service, showcase


def pins(entries):
    return {key: (row["repo"], row["number"], tuple(row["revisions"])) for key, row in entries.items()}


def print_pins(manifest=None, entries=None):
    """Print candidate pins after reviewing a new trusted catalog. Never rewrite the runtime."""
    manifest = manifest or replay_issue.EXAMPLES
    if entries is None:
        _, entries = replay_issue.catalog()
    print(f'MANIFEST_SHA256 = "{hashlib.sha256(manifest.read_bytes()).hexdigest()}"')
    print("PINS = " + pformat(pins(entries), width=105, sort_dicts=False))


class CatalogTests(unittest.TestCase):
    def test_bound_menu_matches_the_verified_evaluation_catalog(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("Unexpected network request")):
            default, entries = replay_issue.catalog()
        self.assertEqual(showcase.PINS, pins(entries))
        self.assertEqual(showcase.entries(), entries)
        self.assertEqual(default, "E11")
        self.assertEqual(next(iter(entries)), default)
        example = entries[default]
        self.assertEqual(example["source"], "proposal")
        self.assertEqual(example["receipt"]["expected"], {"status": "ok", "value": []})
        self.assertEqual([r["test"] for r in example["receipt"]["snapshots"]], ["fail", "pass"])

    def test_exercise_is_distinct_from_the_original_measurement(self):
        catalog = showcase.entries()
        self.assertTrue(catalog["E11"]["exercise"]["body"])
        turkish = catalog["G02"]
        self.assertEqual(turkish["source"], "characterization")
        self.assertIn("sıfır", turkish["exercise"]["body"])
        self.assertEqual(turkish["receipt"]["expected"], {"status": "ok", "value": "sıfır"})
        item = catalog["F02"]
        self.assertEqual(item["source"], "characterization")
        self.assertIn("round trip", item["exercise"]["body"])
        self.assertEqual([s["test"] for s in item["receipt"]["snapshots"]], ["fail", "pass"])
        self.assertEqual(set(item["exercise"]), {"title", "body"})

    def test_changed_paired_ledger_is_rejected(self):
        read = replay_issue.trial.get

        def altered(path):
            obj = read(path)
            if path == replay_issue.PAIRED / "records.json":
                obj["rows"].pop()
            return obj

        with (
            patch.object(replay_issue.score, "verify", return_value={"cases": []}),
            patch.object(replay_issue.trial, "get", side_effect=altered),
            self.assertRaisesRegex(ValueError, "ledger differs"),
        ):
            replay_issue.catalog()

    def test_edited_receipt_cannot_retain_the_original_hash(self):
        read = replay_issue.trial.get

        def altered(path):
            obj = read(path)
            if path == replay_issue.EXAMPLES:
                obj["items"][0]["receipt"]["expected"]["value"] = ["unexpected"]
            return obj

        with (
            patch.object(replay_issue.score, "verify", return_value={"cases": []}),
            patch.object(replay_issue.trial, "get", side_effect=altered),
            self.assertRaisesRegex(ValueError, "receipt differs"),
        ):
            replay_issue.catalog()

    def test_missing_ui_stops_browser_modes_before_fetching_any_sources(self):
        entries = showcase.entries()
        with (
            tempfile.TemporaryDirectory() as missing,
            patch.object(server.legacy, "STATIC", Path(missing)),
            patch.object(replay_issue, "catalog", return_value=("E11", entries)),
            patch.object(replay_issue, "load") as load,
            patch.object(server, "serve") as serve,
        ):
            for mode in ("--open", "--serve"):
                with (
                    self.subTest(mode=mode),
                    patch.object(sys, "argv", ["replay_issue.py", "E11", "--fetch", mode]),
                    self.assertRaisesRegex(SystemExit, "Build the web interface first"),
                ):
                    replay_issue.main()
            load.assert_not_called()
            serve.assert_not_called()

            # A headless preview has no frontend prerequisite.
            load.return_value.replay = {"id": "E11"}
            with patch.object(sys, "argv", ["replay_issue.py", "E11", "--fetch"]), patch("builtins.print"):
                self.assertEqual(replay_issue.main(), 0)
            load.assert_called_once_with(entries["E11"], fetch=True)
            serve.assert_not_called()

    def test_fetch_only_authorizes_the_bound_first_parent_and_merge(self):
        entry = showcase.entries()["E11"]
        base, merge = entry["revisions"]
        repo = entry["repo"]
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(replay_issue.archives, "download") as fetch,
            patch.object(replay_issue.index, "scan") as scan,
            patch.object(
                replay_issue.checks, "inspect_receipt", side_effect=ValueError("Reached inspection")
            ),
            patch("builtins.print"),
        ):
            cache = Path(temp) / ".work/replays"
            scan.side_effect = [SimpleNamespace(digest=s["digest"]) for s in entry["receipt"]["snapshots"]]
            with self.assertRaisesRegex(ValueError, "Unexpected replay download"):
                replay_issue.load(dict(entry, revisions=[base, "1" * 40]), cache, fetch=True)
            fetch.assert_not_called()
            with self.assertRaisesRegex(ValueError, "Reached inspection"):
                replay_issue.load(entry, cache, fetch=True)
            self.assertEqual(
                fetch.call_args_list,
                [
                    call(replay_issue.paired_sources, cache, repo, base, merge_pin=None),
                    call(replay_issue.paired_sources, cache, repo, merge, merge_pin=(repo, merge)),
                ],
            )


class ShowcaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = service.open_project()

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.root / ".work" / "replays"
        self.enterContext(patch.object(showcase, "CACHE", self.cache))
        self.enterContext(
            patch.object(replay_issue.score, "verify", side_effect=AssertionError("Rescored"))
        )
        self.enterContext(
            patch.object(replay_issue.snapshots, "download", side_effect=AssertionError("Download"))
        )
        self.enterContext(
            patch.object(replay_issue.archives, "download", side_effect=AssertionError("Download"))
        )
        self.enterContext(patch.object(service.isolate, "run", side_effect=AssertionError("Ran a check")))
        self.runner = self.enterContext(
            patch.object(service.isolate, "available", return_value={"available": True, "backend": "stub"})
        )
        self.now = 0
        self.app = service.Service(self.sample, with_model=False, clock=lambda: self.now)
        self.addCleanup(self.app.close)

    def send(self, op, scope=None, **data):
        if scope is not None:
            data["scope"] = scope
        return self.app.dispatch({"op": op, **data})

    def folders(self, key):
        repo, _, revisions = showcase.PINS[key]
        parent = self.cache / "trees" if key in ("E11", "F02", "G02") else self.cache
        return [parent / commit / repo.split("/")[1] for commit in revisions]

    def available(self):
        return {row["id"] for row in self.app.info()["cases"] if row["available"]}

    def cache_fixtures(self):
        for key in showcase.PINS:
            for target in self.folders(key):
                target.mkdir(parents=True, exist_ok=True)
                (target / "demo.py").write_text("def step(): return 1\n")

    def simulate(self):
        self.cache_fixtures()

        def load(entry, *, cache, fetch):
            self.assertIs(fetch, False)
            self.assertEqual(cache, self.cache)
            key = entry["case"]
            # Identical inputs and snapshots deliberately exercise isolation
            # independently of differences in candidate or snapshot digests.
            return replace(self.sample, example=False, name=key, replay={"id": key})

        return self.enterContext(patch.object(replay_issue, "load", side_effect=load))

    def wait(self, task, scope=None):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            row = self.send("job", scope, id=task["id"])
            if row["state"] not in jobs.ACTIVE:
                self.assertEqual(row["state"], "done", row["error"])
                return row["result"]
            time.sleep(0.003)
        self.fail("Timed out waiting for job")

    def test_menu_reports_required_directories_without_scanning_on_bootstrap(self):
        with patch.object(replay_issue, "load", side_effect=AssertionError("Scanned")):
            info = self.app.info()
            self.assertNotIn("scope", info)
            self.assertEqual([row["id"] for row in info["cases"]], list(showcase.PINS))
            for row in info["cases"]:
                self.assertEqual(
                    set(row), {"id", "repo", "number", "source", "summary", "available", "paired"}
                )
                self.assertEqual(row["paired"], len(showcase.PINS[row["id"]][2]) == 2)
            self.assertEqual(self.available(), set())
            one, two = self.folders("C12")
            one.mkdir(parents=True)
            self.assertEqual(self.available(), set())
            two.mkdir(parents=True)
            self.folders("A55")[0].mkdir(parents=True)
            self.assertEqual(self.available(), set())
            for folder in (one, two, self.folders("A55")[0]):
                (folder / "demo.py").touch()
            self.assertEqual(self.available(), {"C12", "A55"})
            (two / "demo.py").unlink()
            two.rmdir()
            two.symlink_to(one, target_is_directory=True)
            self.assertEqual(self.available(), {"A55"})
            with self.assertRaisesRegex(ValueError, showcase.UNAVAILABLE):
                self.send("open_case", case="C12")

    def test_paired_staging_root_cannot_be_a_symlink(self):
        self.cache_fixtures()
        self.assertIn("E11", self.available())
        folder = self.cache / "trees"
        other = self.root / "other"
        folder.rename(other)
        folder.symlink_to(other, target_is_directory=True)
        self.assertNotIn("E11", self.available())
        self.assertIn("C12", self.available())
        with self.assertRaisesRegex(ValueError, showcase.UNAVAILABLE):
            self.send("open_case", case="E11")
        with self.assertRaisesRegex(ValueError, "Unexpected link"):
            replay_issue.load(showcase.entries()["E11"], cache=self.cache, fetch=True)

    def test_changed_manifest_or_invalid_source_fails_closed_without_path_disclosure(self):
        altered = self.root / "changed.json"
        altered.write_bytes(showcase.MANIFEST.read_bytes() + b"\n")
        with patch.object(showcase, "MANIFEST", altered):
            self.assertEqual(self.app.info()["cases"], [])
            with self.assertRaisesRegex(ValueError, showcase.UNAVAILABLE):
                self.send("open_case", case="A55")
        self.cache_fixtures()
        # The real loader must reject the harmless but different synthetic tree.
        with self.assertRaises(ValueError) as failure:
            self.send("open_case", case="A55")
        self.assertEqual(str(failure.exception), showcase.UNAVAILABLE)
        with self.assertRaises(ValueError):
            self.send("examples", "A55")
        with patch.object(replay_issue, "load", side_effect=OSError(str(self.root))):
            with self.assertRaises(ValueError) as hidden:
                self.send("open_case", case="C12")
            self.assertNotIn(str(self.root), str(hidden.exception))

    def test_reject_unknown_scopes_and_prevent_non_sample_opening(self):
        loader = self.simulate()
        for key in (None, {}, 1, "c12", "C12 ", "C12/../B01", "C11"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.send("open_case", case=key)
        for scope in (None, "", "C12", "unknown", []):
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                self.app.dispatch({"op": "activity", "scope": scope})
        for extra in ({"scope": "C12"}, {"fetch": True}, {"path": "other"}, {"source": "proposal"}):
            with self.assertRaises(ValueError):
                self.send("open_case", case="C12", **extra)
        for only in (
            replace(self.sample, example=False),
            replace(self.sample, example=False, replay={"id": "A55"}),
        ):
            app = service.Service(only, with_model=False)
            self.addCleanup(app.close)
            self.assertNotIn("cases", app.info())
            self.assertNotIn("scope", app.info())
            with self.assertRaises(ValueError):
                app.dispatch({"op": "open_case", "case": "B01"})
            with self.assertRaises(ValueError):
                app.dispatch({"op": "examples", "scope": "C12"})
        loader.assert_not_called()

    def test_refresh_preserves_pending_approvals_without_mutating_the_sample(self):
        loader = self.simulate()
        initial = self.app.info()
        with ThreadPoolExecutor(max_workers=3) as clients:
            opened = list(clients.map(lambda key: self.send("open_case", case=key), ("C12", "A55", "C12")))
        for info in opened:
            self.assertEqual(info["scope"], info["replay"]["id"])
            self.assertEqual(info["token"], initial["token"])
            self.assertFalse(info["example"])
            self.assertNotIn("cases", info)
        preview = self.send("prepare", "C12", call="shiftlog.format_duration(12)", kind="observe")
        self.assertEqual(self.send("open_case", case="C12"), opened[0])
        self.assertEqual(self.app.info(), initial)
        for scope in (None, "A55"):
            with self.assertRaisesRegex(ValueError, "expired"):
                self.send("check", scope, ticket=preview["ticket"], approved=True)
        self.send("clear", "A55")
        self.send("clear")
        self.runner.assert_called_once()
        with patch.object(
            service, "execute", return_value={"receipt": {"sha256": "stub"}, "verdict": "observed"}
        ) as execute:
            job = self.send("check", "C12", ticket=preview["ticket"], approved=True)
            self.wait(job, "C12")
            self.assertEqual(execute.call_args.args[0].replay["id"], "C12")
        self.assertGreaterEqual(loader.call_count, 1)
        self.assertEqual(self.send("activity")["recent"], [])
        self.assertEqual(self.send("activity", "C12")["totals"]["check"], 1)

    def test_work_and_clear_are_checkout_specific_even_with_the_same_input(self):
        self.simulate()
        self.send("open_case", case="C12")
        self.send("open_case", case="B01")
        release = threading.Event()
        self.addCleanup(release.set)

        def build(*args, **kwargs):
            if not release.wait(5):
                raise TimeoutError
            return {"plan": None, "alternatives": []}

        report = {"title": "Exact same input"}
        with patch.object(service.guide, "investigate", side_effect=build):
            scopes = (None, "C12", "B01")
            queued = [self.send("investigate", scope, report=report) for scope in scopes]
            self.assertEqual(len({task["id"] for task in queued}), 3)
            same = self.send("investigate", "C12", report=report)
            self.assertEqual(same["id"], queued[1]["id"])
            for i, scope in enumerate(scopes):
                activity = self.send("activity", scope)
                self.assertEqual((activity["workers"], activity["active"], activity["capacity"]), (2, 3, 8))
                self.assertEqual([item["id"] for item in activity["recent"]], [queued[i]["id"]])
                for op in ("job", "cancel"):
                    with self.assertRaises(jobs.Expired):
                        self.send(op, scope, id=queued[i - 1]["id"])
            release.set()
            for task, scope in zip(queued, scopes, strict=True):
                self.wait(task, scope)
        self.send("clear", "C12")
        self.assertEqual(self.send("activity", "C12")["recent"], [])
        with self.assertRaises(jobs.Expired):
            self.send("job", "C12", id=queued[1]["id"])
        self.wait(queued[0])
        self.wait(queued[2], "B01")
        self.assertEqual(self.send("activity")["totals"]["done"], 3)

    def test_expiry_and_shutdown_share_one_model_and_worker_pool(self):
        self.simulate()
        self.app.model = Mock(revision="stub")
        for key in ("A55", "B01"):
            self.send("open_case", case=key)
        first = self.send("prepare", "A55", call="shiftlog.format_duration(7)", kind="observe")
        self.now += service.PREVIEW_TTL
        self.app.expire()
        self.app.model.release_idle.assert_called_once_with()
        with self.assertRaisesRegex(ValueError, "expired"):
            self.send("check", "A55", ticket=first["ticket"], approved=True)
        with patch.object(self.app.jobs, "close", wraps=self.app.jobs.close) as close:
            self.app.close()
            close.assert_called_once_with()
        self.app.model.close.assert_called_once_with()
        self.app.model.complete.assert_not_called()
        self.app.model = None
        with self.assertRaises(ValueError):
            self.send("examples", "A55")

    def test_http_token_required_for_both_switching_and_later_case_operations(self):
        loader = self.simulate()
        host = "127.0.0.1:8477"

        def send(token, data):
            raw = json.dumps(data).encode()
            handler = server.Handler.__new__(server.Handler)
            handler.command = "POST"
            handler.path = server.API
            handler.headers = HTTPMessage()
            handler.headers["Host"] = host
            handler.headers["Origin"] = "http://" + host
            handler.headers["X-Workbench"] = token
            handler.headers["Content-Type"] = "application/json"
            handler.headers["Content-Length"] = str(len(raw))
            handler.server = SimpleNamespace(
                hosts={host}, repository=self.app, slots=threading.BoundedSemaphore(1)
            )
            handler.rfile = BytesIO(raw)
            handler._send = Mock()
            handler.do_POST()
            body, _, code = handler._send.call_args.args
            return code, json.loads(body)

        operation = {"op": "open_case", "case": "C12"}
        self.assertEqual(send("wrong", operation)[0], 403)
        loader.assert_not_called()
        status, case = send(self.app.secret, operation)
        self.assertEqual((status, case["scope"], case["token"]), (200, "C12", self.app.secret))
        search = {"op": "examples", "scope": "C12"}
        self.assertEqual(send("wrong", search)[0], 403)
        self.assertEqual(send(self.app.secret, search)[0], 200)
        for op in ("benchmark", "open_case"):
            self.assertEqual(send(self.app.secret, dict(search, op=op))[0], 400)


if __name__ == "__main__":
    if sys.argv[1:] == ["--pins"]:
        print_pins()
    else:
        unittest.main()
