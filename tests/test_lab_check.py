"""User-selected reference behavior must be stable before it can gate another release."""

from copy import deepcopy
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from stillbroken.lab import engine
from stillbroken.lab.check import check
from stillbroken.lab.contract import digest, encode


class Reference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_data = engine.run(
            "python-dateutil",
            {"operation": "isoparse", "text": "2024-03-01T24:00:00Z", "options": {}},
            ["2.7.5", "2.8.0"],
        )
        cls.raw = cls.run_data["receipt"]

    def cli(self, version):
        return subprocess.run(
            [
                sys.executable,
                "-EsBS",
                "-m",
                "stillbroken.lab",
                "check",
                "--reference",
                "2.8.0",
                "--version",
                version,
            ],
            input=self.raw.encode("utf-8"),
            capture_output=True,
            timeout=20,
        )

    def test_actual_check_cli_exit_codes(self):
        case = self.cli("4.0.0")
        self.assertEqual(case.returncode, 0, case.stderr)
        self.assertEqual(json.loads(case.stdout)["status"], "match")
        earlier = self.cli("2.7.5")
        self.assertEqual(earlier.returncode, 1, earlier.stderr)
        result = json.loads(earlier.stdout)
        self.assertEqual(result["status"], "different")
        self.assertTrue(result["reference"]["reproduced"])
        self.assertFalse(result["comparisons"][0]["matches"])
        self.assertNotIn("decision", result)
        self.assertEqual(self.cli("9.9.9").returncode, 2)

    def test_reference_drift_or_failure_never_passes(self):
        for target in (0, 1):
            changed = deepcopy(self.run_data)
            row = changed["releases"][target]
            row.update(error="Unavailable", result=None)
            with patch("stillbroken.lab.check.run", return_value=changed):
                code, res = check(self.raw, "2.8.0", ["2.7.5"])
            self.assertEqual(code, 2)
            self.assertEqual(res["status"], "inconclusive")
            self.assertIsNone(res["comparisons"][0]["matches"])

    def test_saved_value_is_not_accepted_without_rechecking(self):
        edited = json.loads(self.raw)
        del edited["digest"]
        edited["releases"][1]["result"] = edited["releases"][0]["result"]
        edited["digest"] = digest(edited)
        code, out = check(encode(edited).decode(), "2.8.0", ["2.7.5"])
        self.assertEqual(code, 2)
        self.assertFalse(out["reference"]["reproduced"])
        self.assertIsNone(out["comparisons"][0]["matches"])

    def test_missing_reference_repeated_targets_and_empty_selection(self):
        for reference, versions in [
            ("2.8.1", ["4.0.0"]),
            ("2.8.0", []),
            ("2.8.0", ["2.8.0"]),
            ("2.8.0", ["4.0.0", "4.0.0"]),
        ]:
            with (
                self.subTest(versions=versions),
                self.assertRaises(ValueError),
                patch.object(engine, "_invoke", side_effect=AssertionError),
            ):
                check(self.raw, reference, versions)
