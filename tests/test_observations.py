"""Distinguish real release traces from examples of information the recipes discard."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks import observations
from stillbroken.runner._pins import PINS, wheel_dir


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.saved = json.loads(observations.SNAPSHOT.read_text(encoding="utf-8"))

    def test_fixed_inputs_match_the_workflow_cases(self):
        expected = json.loads(
            observations.SNAPSHOT.with_name("workflow-expected.json").read_text(encoding="utf-8")
        )
        inputs = self.saved["inputs"]
        for pair, versions in observations.VERSIONS.items():
            self.assertEqual(inputs[pair]["probe_id"], expected[pair]["probe_id"])
            self.assertEqual(versions[1], expected[pair]["reported_version"])
        self.assertEqual(inputs["p18"]["exit_code"], expected["p18"]["params"]["exit_code"])
        self.assertEqual(inputs["p21"]["argv"], ["--" + expected["p21"]["params"]["name"], "explicit"])

    def test_pinned_releases_and_actual_recipe_observations(self):
        self.assertTrue(self.saved["python"].startswith("3.12."))
        self.assertEqual(self.saved["repeats"], 3)
        releases = self.saved["releases"]
        self.assertEqual(set(releases), {"p18", "p21"})
        for pair, versions in observations.VERSIONS.items():
            self.assertEqual(set(releases[pair]), set(versions))
            for version, row in releases[pair].items():
                self.assertEqual(row["wheel_sha256"], PINS["click"][version]["sha256"])

        for version, raw in {"8.1.8": "test\n", "8.2.0": "", "8.2.1": "test\n"}.items():
            row = releases["p18"][version]
            self.assertEqual(row["exit_code"], 3)
            self.assertEqual(row["raw_output"], raw)
            self.assertEqual(row["recipe_output"], repr(raw.strip()))
        for version, source in {"8.3.3": "COMMANDLINE", "8.4.0": None, "8.4.1": "COMMANDLINE"}.items():
            row = releases["p21"][version]
            self.assertEqual(row["conversion_count"], 1)
            self.assertEqual(row["convert_sources"], [source])
            self.assertEqual(row["callback_source"], "COMMANDLINE")
            self.assertEqual((row["recipe_convert"], row["recipe_callback"]), (str(source), "COMMANDLINE"))

    def test_synthetic_differences_disappear_in_the_recipe(self):
        with patch("subprocess.run", side_effect=AssertionError):
            examples = observations.synthetic_counterexamples()
        self.assertEqual(examples, self.saved["synthetic_counterexamples"])
        line, no_newline = examples["p18"]["variants"]
        self.assertEqual((line["raw_output"], no_newline["raw_output"]), ("test\n", "test"))
        self.assertEqual(line["recipe_output"], no_newline["recipe_output"])
        once, twice = examples["p21"]["variants"]
        self.assertEqual((once["conversion_count"], twice["conversion_count"]), (1, 2))
        self.assertEqual(twice["convert_sources"], 2 * once["convert_sources"])
        for key in ("recipe_convert", "recipe_callback"):
            self.assertEqual(once[key], twice[key])

    def test_check_detects_raw_drift_even_when_the_recipe_is_unchanged(self):
        self.saved["releases"]["p18"]["8.2.1"]["raw_output"] = "test"
        with (
            patch.object(observations, "measure", return_value=self.saved),
            redirect_stderr(StringIO()) as errors,
            self.assertRaises(SystemExit),
        ):
            observations.main(["--check"])
        self.assertIn("Fresh observations differ", errors.getvalue())

    def test_invalid_wheel_cannot_start_a_worker(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(observations, "wheel_dir", return_value=Path(tmp)),
            patch("subprocess.run") as launch,
        ):
            pin = PINS["click"]["8.2.0"]
            (Path(tmp) / pin["filename"]).write_bytes(b"0" * pin["size"])
            with self.assertRaisesRegex(ValueError, "Integrity"):
                observations._invoke("p18", "8.2.0")
            launch.assert_not_called()

    @unittest.skipUnless(
        all(
            (wheel_dir() / PINS["click"][version]["filename"]).is_file()
            for versions in observations.VERSIONS.values()
            for version in versions
        ),
        "Six pinned Click wheels required for live observations.",
    )
    def test_live_releases_match_snapshot(self):
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(observations.main(["--check"]), 0)
        self.assertEqual(output.getvalue().count("Synthetic "), 2)
