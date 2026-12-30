"""Synthetic checks for the paired pre/post workflow and its blind review."""

from copy import deepcopy
import unittest

from benchmarks import coverage_expansion as study, coverage as audit
from benchmarks.coverage_labels import release_labels
from benchmarks.coverage_score import labels


def record(number, *, proposal=True, accepted=True):
    row = {
        "repo": "pallets/click",
        "number": number,
        "created_at": "2021-01-01T10:00:00Z",
        "sha256": str(number) * 64,
        "baseline": "unsupported",
        "stratum": "click",
        "skip": False,
        "upgrade": None,
    }
    if proposal:
        item = {
            "operation": "parse",
            "package": "click",
            "observed": ["8.1.3", "8.1.7"],
            "failed": [],
            "variants": 2,
            "variants_without_paths": 2,
            "reported": "8.1.3",
            "input_sha256": "f" * 64,
            "readout_sha256": "c" * 64,
        }
        item["key"] = study.key(row, item)
        item["reviews"] = [labels("exact|8.1.3"), labels("exact|8.1.3" if accepted else "partial|8.1.3")]
        if accepted:
            for review in item["reviews"]:
                review["symptom"] = ["8.1.3"]
        row["example"] = item
    return row


class Expansion(unittest.TestCase):
    def test_reuse_is_limited_to_the_same_inputs_and_readings(self):
        original = record(1)
        row = deepcopy(original)
        del row["example"]["reviews"]
        study._comparison(row, original, "development", {}, {}, {})
        self.assertEqual(row, original)
        for field in ["input_sha256", "readout_sha256"]:
            different = deepcopy(row)
            item = different["example"]
            del item["reviews"]
            item[field] = "7" * 64
            source = {item["key"]: {"text": "Synthetic"}}
            packet = {}
            study._comparison(different, original, "development", source, {}, packet)
            self.assertNotIn("reviews", item)
            self.assertNotEqual(item["key"], original["example"]["key"])
            self.assertIn(item["key"], packet)

    def test_prior_mask_is_preserved_only_when_evidence_matches(self):
        previous = record(3)
        item = previous["example"]
        item["key"] = "d" * 12
        row = deepcopy(previous)
        del row["example"]["reviews"]
        row["example"]["key"] = "e" * 12
        packet = {}
        study._comparison(row, previous, "continuation", {}, {}, packet, {"archive"})
        self.assertEqual(row, previous)
        self.assertEqual(packet, {})
        # A stable output on a different set of releases needs fresh grades.
        revised = deepcopy(row)
        candidate = revised["example"]
        del candidate["reviews"]
        candidate["observed"].append("8.2.1")
        candidate["readout_sha256"] = "9" * 64
        source = {candidate["key"]: {"text": "Test case"}}
        study._comparison(revised, previous, "continuation", source, {}, packet, {"archive"})
        self.assertNotIn("reviews", candidate)
        self.assertEqual(list(packet), [study.key(revised, candidate)])

    def test_new_reports_mask_both_workflows_without_duplicate_grading(self):
        for changed in (False, True):
            row = record(2)
            del row["example"]["reviews"]
            previous = deepcopy(row)
            if changed:
                previous["example"]["readout_sha256"] = "a" * 64
            source = {row["example"]["key"]: {"text": "Synthetic"}}
            packet = {}
            study._comparison(row, previous, "continuation", source, source, packet)
            self.assertEqual(len(packet), 2 if changed else 1)
            self.assertEqual(study.select(row, "previous"), previous)
            self.assertNotIn("previous", study.select(row))

    def test_account_for_changes_despite_flat_total(self):
        rows = [record(1), record(2), record(3, accepted=False), record(4, proposal=False)]
        rows[0]["previous"] = deepcopy(rows[0]["example"])
        rows[2]["previous"] = record(3)["example"]
        result = study.report(rows, "continuation", {})
        self.assertEqual(result["paired"], {"kept": 1, "gained": 1, "lost": 1, "neither": 1})
        for arm in ("previous", "revised"):
            self.assertEqual(result[arm]["combined"], 2)
            self.assertEqual(result[arm]["symptom_observed"], 2)
            self.assertEqual(result[arm]["total"], 4)

    def test_masks_and_order_are_part_of_the_seal(self):
        row = record(3)
        item = row["example"]
        packet = dict(started="a", finished="b", groups={"continuation": [row]}, lock="c")
        frozen = deepcopy(packet)
        del frozen["groups"]["continuation"][0]["example"]["reviews"]
        packet["packet_hashes"] = {
            "predictions.json": audit._hash(frozen),
            **{f"fit-{who}.json": audit._hash({item["key"]: "exact|8.1.3"}, True) for who in "ab"},
            **{f"observed-{who}.json": audit._hash({item["key"]: ["8.1.3"]}, True) for who in "ab"},
        }
        empty = {"groups": {}}
        self.assertEqual(study._packets(packet, empty), (1, 1))
        for field, value in (
            ("key", "000000000000"),
            ("input_sha256", "a" * 64),
            ("observed", list(reversed(item["observed"]))),
        ):
            test = deepcopy(packet)
            test["groups"]["continuation"][0]["example"][field] = value
            with self.assertRaises(ValueError):
                study._packets(test, empty)
        item["reviews"][1]["symptom"] = []
        with self.assertRaises(ValueError):
            study._packets(packet, empty)

    def test_additional_screening_may_not_hide_a_prior_proposal(self):
        before = record(5)
        after = {**record(5, proposal=False), "skip": True, "baseline": "withheld"}
        with self.assertRaises(ValueError):
            study._comparison(after, before, "reserve", {}, {}, {})
        del before["example"]
        study._comparison(after, before, "reserve", {}, {}, {})
        with self.assertRaises(ValueError):
            study._comparison(after, before, "holdout", {}, {}, {})

    def test_primary_version_labels_keep_suffixes(self):
        with release_labels():
            for version in ("3.6", "3.10.1", "7.0rc2", "8.0.0.post1", "8.8.8.dev0"):
                self.assertEqual(labels("exact|" + version)["version"], version)
