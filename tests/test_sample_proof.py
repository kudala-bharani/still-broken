"""Selection metadata must agree with the records used by the reader."""

from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from benchmarks.grounding import sample_proof as proof
from scripts.verified_drafts import PINS


class SelectionTests(unittest.TestCase):
    def test_every_portable_manifest_reaches_the_ledger(self):
        seen = set()
        for group in PINS:
            with self.subTest(group=group):
                result = proof.audit(group)
                rows = proof.load(proof.HERE / "selection" / group / "manifest.json")["rows"]
                self.assertEqual(result["selected"], len(rows))
                for row in rows:
                    self.assertNotIn(row["sha256"], seen)
                    seen.add(row["sha256"])
                    self.assertNotIn("body", row)
                    self.assertNotIn("title", row)

    def test_changed_protocol_and_missing_inputs(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            path = root / "selection" / "G"
            shutil.copytree(proof.HERE / "selection" / "G", path)
            (path / "protocol.md").write_bytes(b"Replacement procedure")
            with self.assertRaisesRegex(ValueError, "file changed"):
                proof.audit("G", root)
            (path / "bases.json").unlink()
            with self.assertRaisesRegex(ValueError, "file changed"):
                proof.audit("G", root)

    def test_swapping_cases_and_dropping_misses(self):
        folder = proof.HERE / "selection" / "G"
        manifest = proof.load(folder / "manifest.json")
        cases = proof.load(proof.HERE / "G" / "cases.json")
        bases = proof.load(folder / "bases.json")
        probe = deepcopy(cases)
        probe[0]["sha256"] = probe[1]["sha256"]
        altered = deepcopy(bases)
        altered[0]["base"] = "1" * 40
        for selected, revisions in (
            (probe, bases),
            (cases[:-1], bases),
            (cases, altered),
            (cases[::-1], bases),
        ):
            with self.assertRaises(ValueError):
                proof._rows("G", manifest, revisions, selected)

    def test_binding_rejects_changed_prior_sample_or_planner(self):
        for group in set("LMNO").intersection(PINS):
            folder = proof.HERE / "selection" / group
            bound = proof.load(folder / "bound.json")
            pins = proof.load(folder / "freeze.json")["sha256"]
            plan = proof.load(folder / "precommit.json")
            selected = proof._time(proof.load(folder / "manifest.json")["selected_at"])
            for name in ("precommit", *(k for k in bound if k.endswith("_freeze") or k == "reader_sha256")):
                with self.subTest(group=group, name=name), self.assertRaises(ValueError):
                    proof._binding(proof.HERE, group, {**bound, name: "0" * 64}, pins, plan, selected)

    def test_development_cannot_be_relabelled_as_prospective(self):
        folder = proof.HERE / "claims" / "G"
        planner = proof.load(folder / "planner.json")
        seals = proof.load(folder / "seals.json")
        frozen = proof._time(proof.load(proof.HERE / "selection/G/freeze.json")["sealed_at"])
        proof._chronology(planner, seals, frozen, prospective=False)
        with self.assertRaisesRegex(ValueError, "locked after"):
            proof._chronology(planner, seals, frozen, prospective=True)
        seals["stages"]["runs"]["at"] = planner["sealed_at"]
        with self.assertRaisesRegex(ValueError, "precedes"):
            proof._chronology(planner, seals, frozen, prospective=False)

    def test_project_comparison_uses_repositories_and_keeps_misses(self):
        _, reference = proof.reference()
        self.assertEqual(len(reference), 43)
        inputs = [
            {"case": "X01", "stages": ["narrow", "full"]},
            {"case": "X02", "stages": ["source_error", "no_answer"]},
            {"case": "X03", "stages": ["full", "no_call"]},
        ]
        counted = proof._breakdown(inputs, [27, 27, 49], {27})
        self.assertEqual(counted["in_development"]["projects"], 1)
        self.assertEqual(counted["in_development"]["cases"], ["X01", "X02"])
        self.assertEqual(counted["in_development"]["model"]["narrow"], 1)
        self.assertEqual(counted["in_development"]["without_model"]["full"], 1)
        self.assertEqual(counted["outside_development"]["model"]["verified"], 1)
        self.assertEqual(counted["outside_development"]["without_model"]["verified"], 0)
        self.assertEqual(proof._breakdown(inputs, [27, 27, 49], set())["in_development"]["reports"], 0)
        with self.assertRaises(ValueError):
            proof._breakdown(inputs, [27, 27], set())

    def test_sample_digest_and_unordered_methods(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for rel in ("G", "claims/G", "selection/G"):
                shutil.copytree(proof.HERE / rel, root / rel)
            result = proof.audit("G", root)
            self.assertEqual(result["selected"], 16)
            record = root / "claims/G/seals.json"
            seals = proof.load(record)
            seals["sample"] = "0" * 64
            record.write_text(json.dumps(seals), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "disagree"):
                proof.audit("G", root)
