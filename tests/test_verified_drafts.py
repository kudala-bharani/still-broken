"""The portable regression file must be exactly the one that earned credit."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmarks.grounding import __main__ as original
from benchmarks.grounding.study import HERE, load
from scripts import verified_drafts as catalog


class PortableTests(unittest.TestCase):
    def test_every_verified_test_and_only_those_tests(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("Offline only")):
            examples = catalog.entries()
        self.assertEqual(sorted(examples), list(examples))
        expected = set()
        for group in catalog.PINS:
            path = (
                HERE / group
                if group == "O"
                else HERE / ("revised" if group in "KLMN" else "paired") / group
            )
            version = "repo-v10" if group in "KLMNO" else "repo-v8"
            metrics = load(path / "summary.json")["arms"][version]
            expected.update(metrics["success_ids"])
        self.assertEqual(set(examples), expected)
        self.assertEqual(examples["G02"]["expected"], repr("sıfır"))
        self.assertEqual(examples["G02"]["phase"], "development")
        self.assertEqual(examples["G02"]["receipt"]["snapshots"][0]["outcome"], dict(status="ok", value=""))
        self.assertEqual(examples["G08"]["scope"], "display")
        self.assertNotIn("G05", examples)
        self.assertEqual(load(HERE / "drafts" / "checksums.json"), catalog.PINS)
        notes = catalog.comparison(examples)
        self.assertEqual(notes["G02"]["relation"], "same")
        self.assertEqual(notes["H07"]["line"], 209)
        self.assertEqual(notes["I04"]["relation"], "narrower")
        self.assertEqual(notes["J06"]["relation"], "related")
        with self.assertRaisesRegex(ValueError, "comparison"):
            catalog.comparison(dict(examples, G05={}))
        for group in "GH":
            original.audit(HERE / group)

    def test_offline_scorecard_keeps_the_control_and_unsuccessful_reports(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("Offline only")):
            report = catalog.scorecard()
        self.assertEqual(set(report), set(catalog.PINS))
        self.assertEqual(report["G"]["only_with_model"], ["G01", "G03", "G11", "G12"])
        self.assertEqual(report["G"]["identical_files"], report["G"]["both"])
        self.assertEqual(report["G"]["first_outcome"], {"full": 7, "narrow": 4, "import": 5})
        for group, row in report.items():
            self.assertEqual(row["phase"], {"O": "unseen", "N": "secondary"}.get(group, "development"))
            paths = ("only_with_model", "only_without_model", "both", "neither")
            ids = [case for name in paths for case in row[name]]
            self.assertEqual(sorted(ids), [c["case"] for c in load(HERE / group / "cases.json")])
            self.assertEqual(row["full"] + row["narrow"], row["verified"])
            self.assertEqual(sum(row["first_outcome_without_model"].values()), row["reports"])
            self.assertEqual(len(row["both"]) + len(row["only_without_model"]), row["without_model"])

    def test_scoring_rejects_a_relabelled_tie(self):
        study = catalog.drafting_results()["G"]
        study["cards"][0]["stages"][1] = "full"
        with patch.object(catalog, "drafting_results", return_value={"G": study}):
            with self.assertRaisesRegex(ValueError, "paired counts"):
                catalog.scorecard()

    def test_altered_or_incomplete_manifest(self):
        with TemporaryDirectory() as root:
            folder = Path(root) / "drafts/G"
            folder.mkdir(parents=True)
            name = folder / "verified.json"
            name.write_text("[]")
            with patch.object(catalog, "HERE", Path(root)), self.assertRaisesRegex(ValueError, "changed"):
                catalog.entries()
            name.unlink()
            name.symlink_to(HERE / "drafts/G/verified.json")
            with patch.object(catalog, "HERE", Path(root)), self.assertRaisesRegex(ValueError, "Missing"):
                catalog.entries()

    def test_edited_call_scope_receipt_and_test_are_ineligible(self):
        group = HERE / "paired/G"
        case = load(group / "cases.json")[0]
        row = next(
            r for r in load(group / "records.json") if r["case"] == case["case"] and r["arm"] == "repo-v8"
        )
        original = load(HERE / "drafts/G/verified.json")[0]
        for change in (
            dict(call="different()"),
            dict(repo="../forged"),
            dict(phase="unseen"),
            dict(scope="display"),
            dict(before=original["expected"]),
            dict(expected=original["before"]),
            dict(number=-1),
            dict(test=dict(original["test"], source=original["test"]["source"] + "\n")),
            dict(test=dict(original["test"], filename="../test.txt")),
            dict(test=dict(original["test"], extra=True)),
            dict(receipt=json.dumps(dict(json.loads(original["receipt"]), verdict="missed"))),
            dict(body="extra text"),
        ):
            with self.subTest(keys=list(change)), self.assertRaises(ValueError):
                catalog._verified(dict(original, **change), case, row)
        for change in (
            dict(votes=[["yes", "yes"], ["yes", "unclear"]]),
            dict(replay=["pass", "pass"]),
            dict(arm="repo-v7"),
            dict(proposal="0" * 16),
            dict(artifact="0" * 64),
            dict(receipt="0" * 64),
        ):
            with self.subTest(keys=list(change)), self.assertRaises(ValueError):
                catalog._verified(deepcopy(original), case, dict(row, **change))
