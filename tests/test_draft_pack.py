"""The small download must preserve all first attempts, even failed ones."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from scripts import draft_pack as pack


class Pack(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = pack.entries()
        cls.data = pack.files()

    def test_all_sixteen_and_exactly_five_followups(self):
        confirmed = {k for k, r in self.items.items() if r["first"]["success"]}
        helped = {k for k, r in self.items.items() if r["followup"]}
        self.assertEqual(len(confirmed), 11)
        self.assertEqual(confirmed | helped, {f"G{i:02}" for i in range(1, 17)})
        self.assertEqual(confirmed & helped, set())
        self.assertEqual(helped, {"G05", "G13", "G14", "G15", "G16"})
        for key in helped:
            row = self.items[key]
            self.assertEqual(row["first"]["test"] == row["followup"]["test"], key != "G13")
            self.assertEqual(row["base"] == row["followup"]["base"], key != "G15")
            self.assertEqual(row["first"]["receipt"]["verdict"], "inconclusive")
            self.assertEqual(row["first"]["receipt"]["test_sha256"], None)

    def test_index_and_files_are_complete(self):
        self.assertEqual(sum(k.endswith(".py") for k in self.data), 21)
        self.assertEqual(sum(k.endswith("receipt.json") for k in self.data), 21)
        checks = {}
        for line in self.data["SHA256SUMS"].decode().splitlines():
            sha, name = line.split("  ", 1)
            self.assertTrue(name and not Path(name).is_absolute() and ".." not in Path(name).parts)
            self.assertNotIn(name, checks)
            checks[name] = sha
        self.assertEqual(
            checks, {k: hashlib.sha256(v).hexdigest() for k, v in self.data.items() if k != "SHA256SUMS"}
        )
        for key in self.items:
            info = json.loads(self.data[key + "/case.json"])
            self.assertEqual(info["first"]["file"], self.items[key]["first"]["test"]["filename"])
            self.assertNotIn("receipt", info["first"])
            self.assertNotIn("source", info["first"])

    def test_original_reader_diagnosis_is_separate_from_scored_first_tests(self):
        history = {key: json.loads(self.data[key + "/case.json"])["original_reader"] for key in self.items}
        self.assertEqual(history, pack.original_reader.audit())
        self.assertEqual([k for k, r in history.items() if r["path"] == "disputed"], ["G05"])
        self.assertEqual(history["G05"]["turns"], 0)
        self.assertEqual(history["G08"]["rejected_calls"], 2)
        self.assertEqual(sum(r["path"] == "selection" for r in history.values()), 9)
        attempts = {k: r["recovery"] for k, r in history.items() if "recovery" in r}
        self.assertEqual(set(attempts), {"G01", "G02", "G12", "G13", "G14"})
        self.assertEqual({k for k, r in attempts.items() if r["same_answer"]}, {"G01", "G02", "G13"})
        self.assertEqual(
            {k for k, r in attempts.items() if r["replays"] == ["fail", "pass"]}, {"G01", "G02"}
        )
        self.assertEqual(history["G14"]["extra"]["replays"], ["fail", "fail"])
        self.assertEqual(self.items["G14"]["first"]["success"], False)
        for key, entry in history.items():
            self.assertIn(entry["explanation"], self.data["README.md"].decode())
            self.assertNotIn("want", entry)

    def test_first_attempt_cannot_claim_assisted_success(self):
        folder = pack.HERE / "claims/G"
        row = next(
            r for r in pack.load(folder / "records.json") if r["case"] == "G13" and r["arm"] == "repo-v9"
        )
        case = next(c for c in pack.load(folder / "cases.json") if c["case"] == "G13")
        first = self.items["G13"]["first"]
        extra = self.items["G13"]["followup"]
        for edits in (
            {"expected": "False"},
            {"test": extra["test"]},
            {"success": True},
            {"assisted": None},
            {"receipt": dict(first["receipt"], verdict="changed_to_expected")},
        ):
            with self.assertRaises(ValueError):
                pack._check(dict(first, **edits), row, case, extra)
        changed = deepcopy(first)
        changed["test"]["source"] += "\n"
        with self.assertRaises(ValueError):
            pack._check(changed, row, case, extra)

    def test_archive_is_deterministic_and_extra_files_are_detected(self):
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "drafts.zip"
            pack.build(dest)
            original = dest.read_bytes()
            pack.build(dest)
            self.assertEqual(original, dest.read_bytes())
            pack.verify(dest, self.data)
            with ZipFile(dest, "a") as z:
                z.writestr(pack.PREFIX + "extra.py", b"")
            with self.assertRaises(ValueError):
                pack.verify(dest, self.data)
