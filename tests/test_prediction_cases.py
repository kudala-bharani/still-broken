"""Offline catalog and approval boundaries, with no study files or real cache."""

from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from workbench import index, prediction_cases, service, showcase
from workbench.jobs import Expired


class PredictionCasesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = b"def read(value):\n    return value\n"
        skipped = Counter()
        files = index._plan("sample", {"loom.py": len(source)}, skipped)
        snap = index._snapshot("sample", files, {"loom.py": source}, skipped)
        cls.sample = service.Project(snap, snap, True, "sample", "Before", "After")

    def setUp(self):
        scripts = ModuleType("scripts")
        self.catalog = scripts.verified_drafts = Mock()
        self.replay = scripts.replay_prediction = Mock(CACHE=Path("mock-cache"))
        self.enterContext(patch.dict(sys.modules, {"scripts": scripts}))
        self.enterContext(patch.object(service.isolate, "available", return_value={"available": False}))
        self.execute = self.enterContext(patch.object(service, "execute", side_effect=AssertionError))
        self.enterContext(patch.object(showcase, "options", return_value=[{"id": "G02"}]))
        self.app = service.Service(self.sample, with_model=False)
        self.addCleanup(self.app.close)
        self.preview = replace(
            self.sample,
            example=False,
            replay={
                "id": "G02",
                "source": "proposal",
                "phase": "development",
                "summary": "Review this saved prediction.",
                "scope": "value",
                "receipt": "verified receipt",
                "draft": {"call": "loom.read(0)"},
            },
        )
        self.replay.load.return_value = self.preview

    def tearDown(self):
        self.execute.assert_not_called()
        self.replay.archives.download.assert_not_called()

    def request(self, op, **fields):
        return self.app.dispatch({"op": op, **fields})

    def catalog_data(self):
        entries = {
            "Z99": dict(repo="sample/new", number=8, phase="unseen", scope="lines"),
            "G02": dict(repo="sample/original", number=4, phase="development", scope="value"),
        }
        self.catalog.entries.return_value = entries
        self.catalog.comparison.return_value = {"G02": {"title": "Count"}, "Z99": {"title": "Display"}}

        def validate(key, item):
            self.assertTrue(self.app._opening.locked())
            self.assertIs(item, entries[key])
            return SimpleNamespace(
                repo=item["repo"],
                base="before",
                merge="after",
                location=lambda root, repo, rev: root / repo / rev,
            )

        self.replay._validate.side_effect = validate
        self.replay._directory.side_effect = lambda path: path != self.replay.CACHE / "sample/new/after"
        return entries

    def test_explicit_listing_returns_only_metadata_for_all_phases(self):
        entries = self.catalog_data()
        self.assertEqual(self.app.info()["cases"], [{"id": "G02"}])
        self.catalog.entries.assert_not_called()
        with patch.object(
            prediction_cases.os, "scandir", side_effect=lambda _: nullcontext(iter(["x.py"]))
        ) as scan:
            self.assertEqual(
                self.request("predictions"),
                [
                    dict(id="G02", title="Count", available=True, **entries["G02"]),
                    dict(id="Z99", title="Display", available=False, **entries["Z99"]),
                ],
            )
        self.assertEqual(scan.call_count, 3)
        self.catalog.comparison.assert_called_once_with(entries)
        self.replay.load.assert_not_called()
        self.replay._snapshot.assert_not_called()
        self.assertEqual(self.app._cases, {})

    def test_empty_or_unsafe_cache_is_unavailable_and_listing_is_refreshed(self):
        self.catalog_data()
        with patch.object(prediction_cases.os, "scandir", side_effect=lambda _: nullcontext(iter([]))):
            self.assertFalse(any(row["available"] for row in self.request("predictions")))
        self.replay._directory.side_effect = ValueError("unsafe link")
        self.assertEqual([row["available"] for row in self.request("predictions")], [False, False])
        self.catalog.comparison.side_effect = ValueError("pin mismatch")
        self.assertEqual(self.request("predictions"), [])
        self.assertEqual(self.catalog.entries.call_count, 3)

    def test_study_dependencies_are_optional_for_the_sample(self):
        with patch.dict(sys.modules, {"scripts": None}):
            self.assertEqual(self.request("predictions"), [])
            with self.assertRaisesRegex(ValueError, "missing or changed"):
                self.request("open_case", case="v8-G02")
            self.assertEqual(self.app.info()["cases"], [{"id": "G02"}])

    def test_only_a_sample_root_can_list_or_open_predictions(self):
        for project in (
            replace(self.sample, example=False),
            self.preview,
            replace(self.preview, example=True),
        ):
            app = service.Service(project, with_model=False)
            self.addCleanup(app.close)
            with self.assertRaises(ValueError):
                app.dispatch({"op": "predictions"})
            with self.assertRaises(ValueError):
                app.dispatch({"op": "open_case", "case": "v8-G02"})
        self.catalog.entries.assert_not_called()
        self.replay.load.assert_not_called()

    def test_only_exact_keys_and_no_paths_or_fetch_options(self):
        for key in (
            "v8-g02",
            "v8-G2",
            "v8-G02\n",
            "v8-Ｇ02",
            "v8-G０２",
            "v8-G02/..",
            "app-K10/..",
            "v8-K02",
            "app-G02",
            "app-Ｍ01",
            "app-M０1",
            "v8-",
            {},
            None,
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.request("open_case", case=key)
        for fields in ({"fetch": True}, {"path": "source"}, {"receipt": "input"}, {"scope": "G02"}):
            with self.assertRaises(ValueError):
                self.request("predictions", **fields)
            with self.assertRaises(ValueError):
                self.request("open_case", case="v8-G02", **fields)
        self.catalog.entries.assert_not_called()
        self.replay.load.assert_not_called()

    def test_explicit_opens_revalidate_each_time_and_hide_failures(self):
        result = self.request("open_case", case="v8-G02")
        self.assertEqual(result["scope"], "v8-G02")
        self.assertEqual(result["replay"], self.preview.replay)
        self.assertNotIn("cases", result)
        self.assertNotIn("ticket", result)
        self.replay.load.side_effect = ValueError("private cache filename")
        for key in ("v8-G02", "v8-J99"):
            with self.assertRaises(ValueError) as error:
                self.request("open_case", case=key)
            self.assertEqual(str(error.exception), showcase.UNAVAILABLE)
        self.assertEqual(
            self.replay.load.call_args_list, [call("G02", fetch=False)] * 2 + [call("J99", fetch=False)]
        )
        self.assertEqual(list(self.app._cases), ["v8-G02"])
        self.assertEqual(self.request("activity", scope="v8-G02")["recent"], [])

    def test_application_replays_are_local_with_separate_scopes(self):
        for case in ("K01", "L02", "M03"):
            with self.subTest(case=case):
                key = "app-" + case
                opened = self.request("open_case", case=key)
                self.replay.load.assert_called_with(case, fetch=False)
                self.assertEqual(opened["scope"], key)
                self.assertEqual(self.request("activity", scope=key)["recent"], [])
                with self.assertRaises(ValueError):
                    self.request("open_case", case=key, fetch=True)

    def test_classic_and_prediction_scopes_do_not_share_tickets_or_jobs(self):
        classic = replace(self.preview, replay={"id": "G02", "source": "classic"})
        with patch.object(showcase, "load", return_value=classic) as loader:
            old = self.request("open_case", case="G02")
            new = self.request("open_case", case="v8-G02")
        loader.assert_called_once_with("G02")
        self.replay.load.assert_called_once_with("G02", fetch=False)
        self.assertEqual((old["scope"], new["scope"]), ("G02", "v8-G02"))
        self.assertEqual(old["replay"]["id"], new["replay"]["id"])
        for op in ("predictions", "open_case"):
            with self.assertRaises(ValueError):
                self.request(op, scope="v8-G02")

        preview = self.request("prepare", scope="v8-G02", call="loom.read(0)", kind="observe")
        ticket = preview["ticket"]
        with self.assertRaisesRegex(ValueError, "preview expired"):
            self.request("check", scope="G02", approved=True, ticket=ticket)
        self.request("clear", scope="G02")
        self.assertIn(ticket, self.app._cases["v8-G02"]._tickets)
        with self.assertRaisesRegex(ValueError, "Review and approve"):
            self.request("check", scope="v8-G02", approved=False, ticket=ticket)

        job = self.app._cases["v8-G02"]._submit("investigate", ["example"], lambda *_: {})
        self.assertEqual(self.request("job", scope="v8-G02", id=job["id"])["id"], job["id"])
        for op in ("job", "cancel"):
            with self.assertRaises(Expired):
                self.request(op, scope="G02", id=job["id"])
        self.assertEqual(self.request("activity", scope="G02")["recent"], [])


if __name__ == "__main__":
    unittest.main()
