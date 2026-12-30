"""Validate recorded measurements and exercise all three layers of the downloaded tests."""

from __future__ import annotations

import ast
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks import mutations, strength
from stillbroken.runner import export_test
from stillbroken.runner._pins import PINS, verified, wheel_dir

FILE = "test_strengthened.py"


def exports(probe):
    result = {"original": export_test(probe, strength.STUDIES[probe].params)}
    if probe == strength.JSONPATH:
        result["userdict"] = mutations.extended_test()
    result["stronger"] = strength.strengthened_test(probe)
    return result


class StrengthTests(unittest.TestCase):
    def test_recorded_comparisons_and_exports_need_no_workers(self):
        with patch("subprocess.run", side_effect=AssertionError):
            studies = strength.load_results()["studies"]
            for probe, old, added in ((strength.JSONPATH, 7, 1), (strength.CLICK, 3, 2)):
                with self.subTest(probe=probe):
                    study = studies[probe]
                    self.assertEqual((study["prior_total"], study["extra_total"]), (old, added))
                    release, mutant = study["variants"]
                    self.assertEqual([v["prior_passed"] for v in (release, mutant)], [old, old])
                    self.assertEqual([v["extra_passed"] for v in (release, mutant)], [added, 0])
                    for check in study["checks"]:
                        if check["suite"] == "prior":
                            key = check["id"]
                            self.assertEqual(release["observed"][key], mutant["observed"][key])
                    source = strength.strengthened_test(probe)
                    ast.parse(source)
                    self.assertEqual(source.count("    def test_"), old + added)
                    self.assertNotRegex(source, r"stillbroken|benchmarks|Fields\.update|BoolParamType")
                    self.assertIn("--checkout", source)
            self.assertEqual(
                studies[strength.JSONPATH]["variants"][1]["observed"]["dict-in-place"], "{'c': 1}"
            )
            self.assertEqual(
                studies[strength.CLICK]["variants"][1]["observed"]["callback-omitted"],
                "'False' (str, truthy=True)",
            )
            with self.assertRaises(ValueError):
                strength.strengthened_test("click-optional-value")

    def test_changed_values_are_detected_even_if_scores_match(self):
        saved = strength.load_results()
        rows = [row["observed"] for key in strength.STUDIES for row in saved["studies"][key]["variants"]]
        rows[1]["dict-in-place"] = "{'c': 99}"
        with (
            patch.object(Path, "read_text", return_value=json.dumps(saved)),
            self.assertRaisesRegex(ValueError, "observations"),
        ):
            strength.load_results()
        with (
            patch.object(strength, "_invoke", side_effect=rows),
            redirect_stderr(StringIO()) as error,
            self.assertRaises(SystemExit),
        ):
            strength.main(["--check"])
        self.assertIn("Fresh observations differ", error.getvalue())

    def test_unverified_artifacts_do_not_start_a_worker(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(strength, "wheel_dir", return_value=Path(tmp)),
            patch("subprocess.run") as launch,
        ):
            pin = PINS["click"]["8.2.1"]
            (Path(tmp) / pin["filename"]).write_bytes(b"0" * pin["size"])
            with self.assertRaisesRegex(ValueError, "Integrity"):
                strength._invoke(strength.CLICK, "mutant")
            launch.assert_not_called()


@unittest.skipUnless(wheel_dir().exists(), "Fetch the two pinned wheels for live comparisons.")
class LiveStrengthTests(unittest.TestCase):
    def test_live_measurements_match_the_archive(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(strength.main(["--check"]), 0)

    def test_downloaded_tests_on_releases_simulations_and_checkouts(self):
        for probe, study in strength.load_results()["studies"].items():
            with tempfile.TemporaryDirectory() as tmp:
                pin = PINS[study["package"]][study["version"]]
                wheel = Path(tmp) / pin["filename"]
                wheel.write_bytes(verified(wheel_dir() / pin["filename"], pin))
                env = {"HOME": tmp, "TMPDIR": tmp, "LANG": "C.UTF-8", "TZ": "UTC"}
                for layer, source in exports(probe).items():
                    (Path(tmp) / FILE).write_text(source, encoding="utf-8")
                    for row in study["variants"]:
                        with self.subTest(probe=probe, variant=row["kind"], layer=layer):
                            run = subprocess.run(
                                [
                                    sys.executable,
                                    "-IBS",
                                    str(Path(__file__).resolve()),
                                    "--export",
                                    probe,
                                    row["kind"],
                                    layer,
                                ],
                                cwd=tmp,
                                env=env,
                                capture_output=True,
                                text=True,
                                timeout=8,
                            )
                            failures = {
                                c["id"].replace("-", "_")
                                for c in study["checks"]
                                if layer == "stronger" and row["observed"][c["id"]] != c["expected"]
                            }
                            total = source.count("    def test_")
                            self.assertIn(f"Ran {total} tests", run.stderr, run.stderr)
                            self.assertNotIn("ERROR:", run.stderr)
                            actual = re.findall(r"FAIL: test_(?:control|symptom)_(\w+)", run.stderr)
                            self.assertEqual(set(actual), failures, run.stderr)
                            self.assertEqual(run.returncode, int(bool(failures)), run.stderr)
                (Path(tmp) / FILE).write_text(strength.strengthened_test(probe), encoding="utf-8")
                with ZipFile(wheel) as archive:
                    archive.extractall(Path(tmp) / "src")
                run = subprocess.run(
                    [sys.executable, "-IBS", FILE, "--checkout", "."],
                    cwd=tmp,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn(str(Path(tmp).resolve() / "src"), run.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--export" and sys.flags.isolated:
        probe, kind, layer = sys.argv[2:]
        strength._load_variant(probe, kind)
        if Path(FILE).read_bytes() != exports(probe)[layer].encode():
            raise ValueError("The staged script differs from the fixed export.")
        sys.argv = [FILE]
        runpy.run_path(FILE, run_name="__main__")
    else:
        unittest.main()
