"""Synthetic replay catalogs only. No network, saved checkouts or models are needed."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import replay_prediction as replay
from workbench import contract, index, isolate, observations, service

BASE, MERGE = "a" * 40, "b" * 40
REPO = "ExampleOwner/Weave"
SOURCES = {
    BASE: b"def spin(value): return value\n",
    MERGE: b"def spin(value): return value + 1\n",
}


def write_tree(path, sha, *, marked=False):
    path.mkdir(parents=True)
    (path / "loom.py").write_bytes(SOURCES[sha])
    snapshot = index.scan(path)
    if marked:
        (path.parent / "archive.sha256").write_text("c" * 64 + "\n")
        (path.parent / "index.sha256").write_text(snapshot.digest + "\n")
    return snapshot


def attempts(display=False, backend="macos"):
    return [
        *(
            dict(status="ok", value=[str(value)] if display else value, backend=backend, duration_ms=1)
            for value in (1, 2, 1, 2)
        ),
        dict(status="exception", exception="AssertionError", backend=backend, duration_ms=1),
        dict(status="ok", value=None, backend=backend, duration_ms=1),
    ]


def example(display=False):
    with tempfile.TemporaryDirectory() as folder:
        before, after = [write_tree(Path(folder) / rev / "Weave", rev) for rev in (BASE, MERGE)]
    catalog = contract.Catalog(before)
    call = "str(loom.spin(1)).splitlines()" if display else "loom.spin(1)"
    spec = observations.parse_call(call, catalog)
    expected = {"status": "ok", "value": ["2"] if display else 2}
    with patch.object(isolate, "run", side_effect=attempts(display)):
        result = observations.run(before, after, spec, expected, backend="macos")
    assert result["verdict"] == "changed_to_expected" and result["test"]["verified"]
    return {
        "case": "G42",
        "repo": REPO,
        "number": 42,
        "base": BASE,
        "merge": MERGE,
        "phase": "development",
        "scope": "display" if display else "value",
        "call": call,
        "expected": contract.format_outcome(expected),
        "test": service.draft(catalog, spec, expected)["test"],
        "receipt": result["receipt"],
    }


def rehash(receipt):
    receipt["sha256"] = contract.fingerprint({k: v for k, v in receipt.items() if k != "sha256"})


class PredictionReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.item = example()
        cls.display = example(display=True)

    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.temp / ".work/replays"
        self.enterContext(patch.object(replay, "CACHE", self.cache))
        self.items = {"G42": deepcopy(self.item)}
        self.enterContext(patch.object(replay.verified_drafts, "entries", return_value=self.items))
        for method in ("build_opener", "urlopen"):
            self.enterContext(
                patch.object(replay.archives.request, method, side_effect=AssertionError("No network"))
            )

    def tree(self, sha):
        return self.cache / "trees" / sha / "Weave"

    def seed(self, *, marked=False):
        for sha in (BASE, MERGE):
            write_tree(self.tree(sha), sha, marked=marked)

    def invoke(self, *args):
        stdout = StringIO()
        with redirect_stdout(stdout):
            status = replay.main(list(args))
        return status, stdout.getvalue()

    def reject(self, *args):
        err = StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as stopped:
            self.invoke(*args)
        self.assertEqual(stopped.exception.code, 2)
        return err.getvalue()

    def test_list_and_required_case_never_resolve_or_fetch_source(self):
        self.items["H11"] = {**self.item, "case": "H11", "phase": "unseen"}
        with (
            patch.object(replay.archives, "download", side_effect=AssertionError),
            patch.object(index, "scan", side_effect=AssertionError),
            patch.object(isolate, "run", side_effect=AssertionError),
        ):
            status, text = self.invoke("--list")
            self.assertEqual(status, 0)
            self.assertIn("G42 development", text)
            self.assertIn("H11 unseen", text)
            for args in (
                (),
                ("--fetch",),
                ("--run",),
                ("absent", "--fetch"),
                ("G42", "--list"),
                ("--list", "--fetch"),
                ("G42", "--run", "--open"),
                ("G42", "--fe"),
                ("G42", "--port", "65536"),
                ("G42", "--backend", "host"),
                ("G42", "--revision", MERGE),
                ("G42", "--project", str(self.temp)),
            ):
                with self.subTest(args=args):
                    self.reject(*args)
        self.assertFalse(self.cache.exists())

    def test_offline_preview_validates_source_and_recovers_the_check_for_both_grammars(self):
        self.seed()
        with (
            patch.object(replay.archives, "download", side_effect=AssertionError),
            patch.object(isolate, "available", side_effect=AssertionError),
            patch.object(isolate, "run", side_effect=AssertionError),
            patch.object(service, "execute", side_effect=AssertionError),
            patch.object(replay.server, "serve", side_effect=AssertionError),
        ):
            for item in (self.item, self.display):
                self.items["G42"] = item
                status, raw = self.invoke("g42")
                answer = json.loads(raw)
                self.assertEqual(status, 0)
                self.assertEqual(answer["stage"], "preview")
                self.assertEqual(answer["url"], f"https://github.com/{REPO}/issues/42")
                for field in (
                    "case",
                    "phase",
                    "scope",
                    "base",
                    "merge",
                    "call",
                    "expected",
                    "receipt",
                    "test",
                ):
                    self.assertEqual(answer[field], item[field])
                self.assertEqual(answer["receipt_sha256"], item["receipt"]["sha256"])
                self.assertEqual(answer["test_sha256"], item["test"]["sha256"])
                self.assertNotIn(str(self.temp), raw)
        for sha in (BASE, MERGE):
            self.assertEqual({p.name for p in self.tree(sha).parent.iterdir()}, {"Weave"})
            self.assertEqual((self.tree(sha) / "loom.py").read_bytes(), SOURCES[sha])

    def test_unsafe_catalog_fields_cannot_address_the_cache_or_trigger_requests(self):
        with (
            patch.object(replay.archives, "download", side_effect=AssertionError),
            patch.object(index, "scan", side_effect=AssertionError),
            patch.object(service, "execute", side_effect=AssertionError),
        ):
            for repo in (
                "../x",
                "a/..",
                "a/./x",
                "/tmp/x",
                "a/x/y",
                "a/%2E%2E",
                "a/\\b",
                "a/.hidden",
                "a/abc?x",
                "a/abc#x",
                "a/abc\n",
                "a/abc\0",
                "other@host/ok",
                "a/abc.",
            ):
                with self.subTest(repo=repo):
                    self.items["G42"] = {**self.item, "repo": repo}
                    self.reject("G42", "--fetch", "--run")
            for field, value in (
                ("base", ".." * 20),
                ("merge", "c" * 39),
                ("base", "A" * 40),
                ("merge", BASE),
                ("case", "../G42"),
                ("phase", "pending"),
                ("number", True),
            ):
                self.items["G42"] = {**self.item, field: value}
                self.reject("G42", "--fetch")
        self.assertFalse(self.cache.exists())

    def test_stale_tampered_or_inconsistent_receipts_and_tests_are_rejected(self):
        self.seed()
        with (
            patch.object(isolate, "available", side_effect=AssertionError),
            patch.object(service, "execute", side_effect=AssertionError),
        ):
            for field in (
                "call",
                "expected",
                "checksum",
                "filename",
                "code",
                "source",
                "verdict",
                "direction",
                "digest",
            ):
                item = deepcopy(self.item)
                self.items["G42"] = item
                record = item["receipt"]
                if field in ("call", "expected"):
                    item[field] = "different"
                if field == "checksum":
                    record["sha256"] = "0" * 64
                if field == "filename":
                    item["test"]["filename"] = "../different.py"
                if field == "code":
                    item["test"]["source"] += "\n"
                if field == "source":
                    test = item["test"]
                    test["source"] += "\n# changed\n"
                    test["sha256"] = record["test_sha256"] = sha256(test["source"].encode()).hexdigest()
                    test["filename"] = "test_regression_" + test["sha256"][:12] + ".py"
                    rehash(record)
                if field == "verdict":
                    record["verdict"] = "inconclusive"
                    rehash(record)
                if field in ("direction", "digest"):
                    record["snapshots"][0]["test" if field == "direction" else "digest"] = (
                        "pass" if field == "direction" else "a" * 64
                    )
                    rehash(record)
                with self.subTest(field=field):
                    self.reject("G42", "--run")

    def test_missing_sources_fail_closed_and_fetch_is_pinned_once_per_revision(self):
        seen = []

        def fake_stage(url, path, sha):
            self.assertEqual(path.name, "Weave")
            self.assertEqual(url, f"https://codeload.github.com/{REPO}/tar.gz/{sha}")
            seen.append(sha)
            write_tree(path, sha, marked=True)

        with (
            patch.object(replay.archives, "_stage", side_effect=fake_stage),
            patch.object(replay.archives, "download", wraps=replay.archives.download) as downloads,
            patch.object(isolate, "run", side_effect=AssertionError),
        ):
            self.assertIn("--fetch", self.reject("G42"))
            self.assertFalse(self.cache.exists())
            downloads.assert_not_called()
            self.assertEqual(self.invoke("G42", "--fetch")[0], 0)
            self.assertEqual(seen, [BASE, MERGE])
            self.assertEqual(downloads.call_count, 2)
            for call, sha in zip(downloads.call_args_list, (BASE, MERGE)):
                pins, cache, repo, revision = call.args
                self.assertEqual((cache, repo, revision), (self.cache, REPO, sha))
                self.assertEqual(call.kwargs["merge_pin"], None if sha == BASE else (REPO, MERGE))
                self.assertEqual(pins._pinned("bases.json"), [{"repo": REPO, "base": BASE}])
                with self.assertRaises(ValueError):
                    pins.location(cache, repo, "b" * 39 + "a")
                with self.assertRaises(ValueError):
                    pins.location(cache, "Other/Weave", BASE)
            self.assertEqual(self.invoke("G42", "--fetch")[0], 0)
            self.assertEqual(downloads.call_count, 2)

    def test_invalid_second_tree_stops_even_the_first_download(self):
        later = self.tree(MERGE)
        write_tree(later, MERGE, marked=True)
        changed = b"def spin(value): return 123\n"
        (later / "loom.py").write_bytes(changed)
        with patch.object(replay.archives, "download", side_effect=AssertionError):
            self.reject("G42", "--fetch")
            # A locally refreshed marker cannot override the measured digest.
            (later.parent / "index.sha256").write_text(index.scan(later).digest + "\n")
            self.reject("G42", "--fetch")
        self.assertFalse(self.tree(BASE).parent.exists())
        self.assertEqual((later / "loom.py").read_bytes(), changed)

    def test_only_the_missing_revision_can_be_staged(self):
        before = self.tree(BASE)
        write_tree(before, BASE)
        original = (before / "loom.py").stat()

        def stage(url, path, sha):
            self.assertEqual(sha, MERGE)
            write_tree(path, sha, marked=True)

        with patch.object(replay.archives, "_stage", side_effect=stage) as staged:
            self.assertEqual(self.invoke("G42", "--fetch")[0], 0)
            staged.assert_called_once()
        self.assertEqual((before / "loom.py").stat().st_ino, original.st_ino)
        self.assertEqual({p.name for p in before.parent.iterdir()}, {"Weave"})

    def test_the_operation_must_still_compile_against_the_second_index(self):
        self.seed()
        path = self.tree(MERGE)
        (path / "loom.py").write_text("def something_else(value): return value + 1\n")
        record = self.items["G42"]["receipt"]
        record["snapshots"][1]["digest"] = index.scan(path).digest
        rehash(record)
        with patch.object(isolate, "run", side_effect=AssertionError):
            self.reject("G42", "--run")

    def test_partial_cache_and_marker_links_are_never_repaired_implicitly(self):
        path = self.tree(BASE)
        path.parent.mkdir(parents=True)
        with patch.object(replay.archives, "download", side_effect=AssertionError):
            self.reject("G42", "--fetch")
            write_tree(path, BASE)
            write_tree(self.tree(MERGE), MERGE)
            marker = path.parent / "index.sha256"
            marker.write_text(index.scan(path).digest + "\n")
            self.reject("G42", "--fetch")
            archive = path.parent / "archive.sha256"
            archive.write_text("wrong")
            self.reject("G42", "--fetch")
            archive.unlink()
            archive.symlink_to(marker)
            self.reject("G42", "--fetch")

    def test_no_ancestor_tree_file_or_ignored_subdirectory_links(self):
        self.seed()
        target = self.tree(BASE)
        with patch.object(replay.archives, "download", side_effect=AssertionError):
            for component in (
                self.cache.parent,
                self.cache,
                target.parent.parent,
                target.parent,
                target,
                target / "loom.py",
            ):
                moved = component.with_name(component.name + "-moved")
                component.rename(moved)
                try:
                    component.symlink_to(moved)
                    with self.subTest(component=component.name):
                        self.reject("G42", "--fetch")
                finally:
                    component.unlink()
                    moved.rename(component)
            docs = target / "docs"
            docs.mkdir()
            other = docs / "second.py"
            os.link(target / "loom.py", other)
            self.reject("G42", "--fetch")
            other.unlink()
            (docs / "data.bin").write_bytes(b"unexpected data")
            self.reject("G42", "--fetch")

    def test_review_opens_only_a_checked_project_with_no_model_or_direct_execution(self):
        self.seed()
        with (
            patch.object(replay.server, "require_ui") as ui,
            patch.object(replay.server, "serve") as serve,
            patch.object(service, "execute", side_effect=AssertionError),
            patch.object(isolate, "run", side_effect=AssertionError),
        ):
            for mode in ("--serve", "--open"):
                self.assertEqual(self.invoke("G42", mode, "--port", "9876", "--backend", "docker")[0], 0)
                project = serve.call_args.args[0]
                self.assertFalse(project.example)
                self.assertEqual(project.replay["source"], "proposal")
                self.assertEqual(project.replay["draft"]["test"], self.item["test"])
                self.assertEqual(project.replay["receipt"], contract.wire(self.item["receipt"]).decode())
                self.assertEqual(
                    serve.call_args.kwargs,
                    dict(port=9876, launch=mode == "--open", backend="docker", with_model=False),
                )
            self.assertEqual(ui.call_count, 2)
        with (
            patch.object(replay.server, "require_ui", side_effect=SystemExit("No UI")),
            patch.object(replay, "load", side_effect=AssertionError),
            self.assertRaises(SystemExit),
        ):
            self.invoke("G42", "--open", "--fetch")

    def test_explicit_run_refuses_unavailable_isolation_without_an_unboxed_fallback(self):
        self.seed()
        with (
            patch.object(isolate, "available", return_value={"available": False}) as canary,
            patch.object(service, "execute", side_effect=AssertionError),
        ):
            status, raw = self.invoke("G42", "--run", "--backend", "podman")
            canary.assert_called_once_with(backend="podman")
        self.assertEqual(status, 1)
        self.assertFalse(json.loads(raw)["matched_receipt"])
        self.assertEqual(json.loads(raw)["verdict"], "unavailable")

    def test_approved_run_checks_all_receipt_bytes_even_when_only_backend_changes(self):
        self.seed()
        for backend, code in (("macos", 0), ("docker", 1)):
            with (
                patch.object(isolate, "available", return_value={"available": True}),
                patch.object(isolate, "run", side_effect=attempts(backend=backend)) as worker,
            ):
                status, raw = self.invoke("G42", "--run", "--backend", backend)
            result = json.loads(raw)
            self.assertEqual(status, code)
            self.assertEqual(worker.call_count, 6)
            self.assertTrue(all(c.kwargs["backend"] == backend for c in worker.call_args_list))
            self.assertIs(result["matched_receipt"], code == 0)
            self.assertEqual(result["result"]["verdict"], "changed_to_expected")
            self.assertEqual(result["recorded_sha256"], self.item["receipt"]["sha256"])
            self.assertEqual(result["receipt_sha256"] == result["recorded_sha256"], code == 0)

    def test_a_copied_digest_without_the_same_receipt_is_a_mismatch(self):
        self.seed()
        receipt = deepcopy(self.item["receipt"])
        receipt["snapshots"][0]["outcome"]["value"] = 1234
        result = {"verdict": "changed_to_expected", "test": {"verified": True}, "receipt": receipt}
        with (
            patch.object(isolate, "available", return_value={"available": True}),
            patch.object(service, "execute", return_value=result),
        ):
            status, raw = self.invoke("G42", "--run")
        self.assertEqual(status, 1)
        self.assertFalse(json.loads(raw)["matched_receipt"])

    @unittest.skipUnless(
        os.environ.get("STILLBROKEN_TEST_BOX") == "macos", "Requires isolated macOS worker"
    )
    def test_real_isolated_approval_matches_the_synthetic_receipt(self):
        self.seed()
        status, raw = self.invoke("G42", "--run", "--backend", "macos")
        self.assertEqual(status, 0)
        self.assertTrue(json.loads(raw)["matched_receipt"])
