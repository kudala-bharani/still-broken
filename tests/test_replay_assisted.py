"""The assisted checks are distinct from first-attempt scores and scopes."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmarks.grounding import original_recovery as evidence
from benchmarks.grounding import wheel_recovery
from benchmarks.grounding.study import HERE, load
from scripts import replay_assisted as cli
from workbench import prediction_cases, service


class Assisted(unittest.TestCase):
    def test_includes_unsuccessful_diagnostics_and_no_strict_credit(self):
        result = evidence.audit()
        self.assertEqual((result["cases"], result["configurations"], result["strict_credit"]), (5, 23, 0))
        self.assertEqual(result["results"], {"inconclusive": 5, "matched": 6, "changed_to_expected": 12})
        records = cli.entries()
        for key in evidence.LABELS:
            item = cli.select(key.lower(), records)
            self.assertTrue(item["primary"])
            self.assertEqual(cli._preview(item)["replay"], ["fail", "pass"])
        matched = cli.select("G15-1.1.0", records)
        earlier = cli.select("G15", records)
        self.assertEqual(earlier["test"], matched["test"])
        self.assertNotEqual(earlier["base"], matched["base"])
        self.assertEqual(cli._preview(matched)["replay"], ["pass", "pass"])
        self.assertEqual(cli._preview(cli.select("G16-tables", records))["replay"], [None, None])

    def test_bound_revisions_artifacts_and_execution(self):
        cases = load(HERE / "paired/G/cases.json")
        row = next(
            r for r in load(HERE / "paired/G/records.json") if r["case"] == "G15" and r["arm"] == "repo-v8"
        )
        item = cli.select("G15", cli.entries())
        for modify in (
            lambda v: v.update(base=cases[14]["base"]),
            lambda v: v.update(reported=False),
            lambda v: v["test"].update(source="# changed"),
            lambda v: v["receipt"]["measurement"]["snapshots"][0].update(test="pass"),
            lambda v: v["receipt"]["compatibility"]["target"].update(caveated=False),
        ):
            changed = deepcopy(item)
            modify(changed)
            with self.assertRaises(ValueError):
                evidence._check(changed, row, cases[14])

    def test_preview_uses_no_cache_checkouts_model_or_worker(self):
        with (
            TemporaryDirectory() as d,
            patch.object(cli, "CACHE", Path(d) / "missing"),
            patch.object(service, "execute", side_effect=AssertionError),
            patch.object(service, "open_project", side_effect=AssertionError),
        ):
            self.assertEqual([row["available"] for row in cli.options()], [False] * 6)
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["g13"]), 0)
            preview = json.loads(out.getvalue())
            self.assertFalse(preview["strict_credit"])
            self.assertTrue(preview["assisted"])
            with self.assertRaises(ValueError):
                cli.project_for("G13")
            self.assertFalse(any(Path(d).iterdir()))

    def test_web_accepts_only_featured_cases_no_cache_paths(self):
        with patch.object(cli, "project_for", return_value=object()) as check:
            for key in (
                "G15",
                "assisted-G12",
                "assisted-K07",
                "assisted-K08-3-wheels",
                "assisted-G13-src",
                "assisted-g14",
                "assisted-G15/../x",
                "assisted-G16-tables",
                "assisted-G13\\0",
                None,
            ):
                with self.assertRaises(ValueError):
                    prediction_cases.assisted_case(key)
            check.assert_not_called()
            self.assertIs(prediction_cases.assisted_case("assisted-G15"), check.return_value)
            check.assert_called_once_with("G15")

    def test_wheel_followup_keeps_strict_result_and_controls(self):
        data = wheel_recovery.read()
        self.assertEqual(data["strict"]["verdict"], "inconclusive")
        self.assertFalse(data["strict_credit"])
        pair = cli.select("K08", cli.entries())
        triple = cli.select("K08-3-wheels", cli.entries())
        self.assertEqual(pair["test"], triple["test"])
        self.assertEqual(cli._preview(pair)["replay"], ["fail", "pass"])
        self.assertEqual(len(pair["receipt"]["compatibility"]["base"]["wheels"]), 2)
        self.assertEqual(len(triple["receipt"]["compatibility"]["base"]["wheels"]), 3)
        case = next(c for c in load(HERE / "revised/K/cases.json") if c["case"] == "K08")
        row = next(
            r
            for r in load(HERE / "revised/K/records.json")
            if r["case"] == "K08" and r["arm"] == "repo-v10"
        )
        for change in (
            lambda d: d.update(strict_credit=True),
            lambda d: d["records"][0].update(merge=case["base"]),
            lambda d: d["records"][1]["test"].update(source="# changed"),
            lambda d: d["records"][0]["receipt"]["measurement"]["snapshots"][0].update(test="pass"),
            lambda d: d["controls"][0].update(verdict="matched"),
            lambda d: d["strict"].update(verdict="changed_to_expected"),
        ):
            altered = deepcopy(data)
            change(altered)
            with self.assertRaises(ValueError):
                wheel_recovery.check(altered, row, case)

    def test_unexpected_paths_and_cache_links_fail(self):
        with TemporaryDirectory() as d:
            where = Path(d)
            (where / "other").mkdir()
            (where / "tree").symlink_to(where / "other", target_is_directory=True)
            with self.assertRaises(ValueError):
                cli._path(where, "tree", folder=True)
            for path in ("", "..", "/", "x/y"):
                with self.assertRaises(ValueError):
                    cli._path(where, path, folder=True)
            self.assertEqual(cli._path(where, "other", folder=True), where / "other")
