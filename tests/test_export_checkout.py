"""Exercise downloaded tests from a maintainer's project, outside the workbench."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from benchmarks.mutations import extended_test
from stillbroken.runner import export_test
from stillbroken.runner._pins import PINS, verified, wheel_dir


class CheckoutExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.tmp / "working tree"
        self.script = self.repo / "tests" / "test_release.py"
        self.script.parent.mkdir(parents=True)
        self.script.write_text(export_test("pydash-sample-size", {}), encoding="utf-8")

    def launch(self, *args, installed=None):
        env = {"HOME": str(self.tmp), "TMPDIR": str(self.tmp), "LANG": "C.UTF-8"}
        if installed:
            env["PYTHONPATH"] = str(installed)
        return subprocess.run(
            [sys.executable, "-BsS", *args],
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def sample_package(self, base):
        init = base / "pydash" / "__init__.py"
        init.parent.mkdir(parents=True)
        init.write_text("def sample_size(data, count=1): return data[:count]\n", encoding="utf-8")
        return init

    def test_discovery_and_direct_unittest_selection(self):
        init = self.sample_package(self.repo)
        discovery = self.launch("-m", "unittest", "discover", "-s", "tests")
        self.assertEqual(discovery.returncode, 0, discovery.stderr)
        self.assertIn("Ran 4 tests", discovery.stderr)
        self.assertNotIn("pydash from", discovery.stderr)
        one = self.launch(self.script, "--checkout", ".", "ReleaseCheck.test_symptom_list")
        self.assertEqual(one.returncode, 0, one.stderr)
        self.assertIn(f"pydash from {init}", one.stderr)
        self.assertIn("Ran 1 test", one.stderr)

    def test_missing_ambiguous_and_external_sources_never_use_the_installed_copy(self):
        installed = self.tmp / "installed"
        self.sample_package(installed)

        def reject(message):
            result = self.launch(self.script, "--checkout", self.repo, installed=installed)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn(message, result.stderr)
            self.assertNotIn("Ran ", result.stderr)

        reject("Expected exactly one")
        (self.repo / "pydash").symlink_to(installed / "pydash", target_is_directory=True)
        reject("outside the checkout")
        (self.repo / "pydash").unlink()
        self.sample_package(self.repo)
        self.sample_package(self.repo / "src")
        reject("Expected exactly one")

    def test_a_preloaded_import_from_another_tree_is_detected(self):
        installed = self.sample_package(self.tmp / "installed")
        checkout = self.sample_package(self.repo / "src")
        setup = (
            "import pydash, runpy, sys; sys.argv = sys.argv[1:]; "
            "runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        result = self.launch("-c", setup, self.script, "--checkout", ".", installed=installed.parents[1])
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(f"Imported {installed} but expected {checkout}", result.stderr)
        self.assertNotIn("Ran ", result.stderr)

    @unittest.skipUnless(wheel_dir().exists(), "Fetch pinned wheels for real source tree comparisons.")
    def test_older_source_wins_over_a_passing_installed_release(self):
        # Use verified wheel sources as flat and src fixtures, without fetching repositories.
        for package, layout, old, new, source, count, failures in (
            ("jsonpath-ng", ".", "1.8.0", "1.9.1", extended_test(), 7, 2),
            ("click", "src", "8.2.0", "8.2.1", export_test("click-typed-flag", {}), 3, 1),
        ):
            with self.subTest(package=package):
                module = package.replace("-", "_")
                pin = PINS[package][old]
                with ZipFile(BytesIO(verified(wheel_dir() / pin["filename"], pin))) as archive:
                    sources = [n for n in archive.namelist() if n.startswith(module + "/")]
                    archive.extractall(self.repo / layout, members=sources)
                self.script.write_text(source, encoding="utf-8")
                pin = PINS[package][new]
                wheel = self.tmp / pin["filename"]
                wheel.write_bytes(verified(wheel_dir() / pin["filename"], pin))
                installed = self.launch(self.script, installed=wheel)
                self.assertEqual(installed.returncode, 0, installed.stderr)
                self.assertIn(f"{module} from {wheel}", installed.stderr)
                self.assertIn(f"Ran {count} tests", installed.stderr)
                local = self.launch(self.script, "--checkout", self.repo, installed=wheel)
                self.assertEqual(local.returncode, 1, local.stderr)
                self.assertIn(f"{module} from {self.repo / layout / module / '__init__.py'}", local.stderr)
                self.assertIn(f"Ran {count} tests", local.stderr)
                self.assertEqual(local.stderr.count("FAIL: test_symptom_"), failures, local.stderr)
                self.assertIn(f"FAILED (failures={failures})", local.stderr)
