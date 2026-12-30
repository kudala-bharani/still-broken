"""Dependency provenance must survive the CLI, the approval boundary and a replay."""

from __future__ import annotations

from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sys

from tests.test_dependency_wheels import API, SPEC, wheel
from workbench import __main__ as cli
from workbench import checks, contract, isolate, service


def invoke(*args):
    return cli.invoke(cli._parser().parse_args(list(map(str, args))))


class WheelCommands(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.before = self.root / "before"
        self.after = self.root / "after"
        for repo in (self.before, self.after):
            pkg = repo / "src/units"
            pkg.mkdir(parents=True)
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            body = API if repo == self.after else API.replace("triple(n)", "triple(n)-1")
            (pkg / "api.py").write_text(body, encoding="utf-8")
        self.dep = wheel(self.root)
        self.paths = ["--project", self.before, "--against", self.after]
        self.flags = [*self.paths, "--dependency-wheel", self.dep]

    def with_metadata(self):
        for root in (self.before, self.after):
            (root / "src/units/__init__.py").write_text(
                "from importlib.metadata import version\n__version__ = version(__name__)\n",
                encoding="utf-8",
            )
        return [*self.flags, "--distribution-metadata", "units"]

    def test_metadata_is_launch_only_and_composes_with_local_wheels(self):
        self.with_metadata()
        with self.assertRaises(ValueError):
            service.open_project(distribution_name="units")
        before = service.open_project(self.before, self.after)
        after = service.open_project(
            self.before,
            self.after,
            dependency_wheels=[self.dep],
            distribution_name="units",
        )
        for side in ("base", "target"):
            self.assertEqual(after.support[side]["original_digest"], getattr(before, side).digest)
            self.assertEqual(after.support[side]["digest"], getattr(after, side).digest)
            self.assertEqual(after.support[side]["wheels"][0]["filename"], self.dep.name)
            self.assertEqual(after.support[side]["distribution"], "units")
            self.assertTrue(after.support[side]["caveated"])
        self.assertTrue(
            all(not {"distribution", "distribution_name"} & keys for keys in service.FIELDS.values())
        )
        self.assertEqual(
            after.support["base"]["metadata_sha256"], after.support["target"]["metadata_sha256"]
        )
        (self.after / "src/units/__init__.py").write_text("", encoding="utf-8")
        with self.assertRaises(ValueError):
            service.open_project(self.before, self.after, distribution_name="units")

    @unittest.skipUnless(os.environ.get("STILLBROKEN_TEST_BOX"), "Requires an isolated runner.")
    def test_cli_metadata_and_wheels_need_matching_receipts(self):
        flags = self.with_metadata()
        backend = ["--backend", os.environ["STILLBROKEN_TEST_BOX"]]
        path = self.root / "measurement.json"
        args = ["--call", "units.api.scale(7)", "--want", "21"]
        strict, _ = invoke("check", *self.flags, *backend, *args)
        self.assertEqual(strict["verdict"], "inconclusive")
        self.assertIn("--distribution-metadata units", " ".join(strict["guidance"]["setup"]))
        first, code = invoke("check", *flags, *backend, *args, "--receipt", path)
        self.assertEqual((first["verdict"], code), ("changed_to_expected", 0))
        self.assertEqual(
            [first["test"]["replays"][side]["result"] for side in ("base", "target")], ["fail", "pass"]
        )
        again, code = invoke("verify", path, *flags, *backend, "--run")
        self.assertEqual((again["replayed"], code), (True, 0))
        for wrong in (self.paths, self.flags, [*self.paths, "--distribution-metadata", "units"]):
            with self.assertRaises(ValueError):
                invoke("verify", path, *wrong, *backend)

    def test_wheel_policy_is_explicit_and_bound_to_the_receipt(self):
        with self.assertRaisesRegex(ValueError, "--dependency-wheel"):
            service.open_project(self.before, wheel_modules_only=True)
        paths = [*self.flags, "--wheel-modules-only"]
        baseline = service.open_project(self.before, self.after, dependency_wheels=[self.dep])
        new = service.open_project(
            self.before, self.after, dependency_wheels=[self.dep], wheel_modules_only=True
        )
        self.assertNotEqual(baseline.base.digest, new.base.digest)
        self.assertEqual(baseline.base.files, new.base.files)
        self.assertTrue(new.support["target"]["wheels"][0]["modules_only"])
        staged = self.root / "modules.json"
        replies = [dict(status="ok", value=i) for i in (20, 21, 20, 21)]
        with patch.object(isolate, "run", side_effect=replies):
            invoke("check", *paths, "--call", "units.api.scale(7)", "--receipt", staged)
        preview, code = invoke("verify", staged, *paths)
        self.assertEqual((preview["stage"], code), ("preview", 0))
        with self.assertRaises(ValueError):
            invoke("verify", staged, *self.flags)

    def test_dependency_never_becomes_a_callable_and_paths_are_private(self):
        project = service.open_project(self.before, self.after, dependency_wheels=[self.dep])
        info = project.info()
        self.assertNotIn(str(self.root), json.dumps(info))
        self.assertEqual(info["support"]["base"]["wheels"], info["support"]["target"]["wheels"])
        for name in ("base", "target"):
            self.assertEqual(info[name]["digest"], info["support"][name]["digest"])
            self.assertNotEqual(info[name]["digest"], info["support"][name]["original_digest"])
            self.assertTrue(info["support"][name]["caveated"])
        catalog = contract.Catalog(project.base)
        self.assertEqual(checks.parse_call("units.api.scale(7)", catalog), SPEC)
        with self.assertRaises(ValueError):
            checks.parse_call("mintfactor.triple(7)", catalog)
        self.assertIsNone(service.open_project(self.before, self.after).caveat)
        with self.assertRaises(ValueError):
            service.open_project(dependency_wheels=[self.dep])

    def test_planning_never_runs_dependencies(self):
        report = StringIO("assert units.api.scale(7) == 21")
        with patch.object(sys, "stdin", report), patch.object(isolate, "run") as runner:
            data, status = invoke("analyze", "--literal-only", *self.flags)
            self.assertEqual(status, 0)
            self.assertEqual(data["plan"]["spec"], SPEC)
            self.assertEqual(data["support"]["base"]["wheels"][0]["filename"], self.dep.name)
            runner.assert_not_called()

    def test_verification_requires_exact_archive_and_opt_in(self):
        receipt = self.root / "check.json"
        results = [{"status": "ok", "value": n} for n in (20, 21, 20, 21)]
        results.extend(
            [{"status": "exception", "exception": "AssertionError"}, {"status": "ok", "value": None}]
        )
        with patch.object(isolate, "run", side_effect=results):
            data, code = invoke(
                "check", *self.flags, "--call", "units.api.scale(7)", "--want", "21", "--receipt", receipt
            )
        self.assertEqual(code, 0)
        record = json.loads(receipt.read_bytes())
        self.assertEqual(record["schema"], "still-broken.exploratory/1")
        self.assertEqual(data["receipt"], record)
        with patch.object(isolate, "run") as runner:
            preview, code = invoke("verify", receipt, *self.flags)
            self.assertEqual((preview["stage"], code), ("preview", 0))
            with self.assertRaises(ValueError):
                invoke("verify", receipt, *self.paths)
            wheel(self.root, comment=b"new archive, same source")
            with self.assertRaises(ValueError):
                invoke("verify", receipt, *self.flags)
            runner.assert_not_called()

    @unittest.skipUnless(os.environ.get("STILLBROKEN_TEST_BOX"), "Requires an isolated runner.")
    def test_run_and_replay(self):
        receipt, test = self.root / "result.json", self.root / "test_scale.py"
        backend = ["--backend", os.environ["STILLBROKEN_TEST_BOX"]]
        data, code = invoke(
            "check",
            *self.flags,
            *backend,
            "--call",
            "units.api.scale(7)",
            "--want",
            "21",
            "--receipt",
            receipt,
            "--test",
            test,
        )
        self.assertEqual(code, 0)
        self.assertEqual(test.read_text(encoding="utf-8"), data["test"]["source"])
        self.assertEqual(
            [data["test"]["replays"][side]["result"] for side in ("base", "target")], ["fail", "pass"]
        )
        again, code = invoke("verify", receipt, *self.flags, *backend, "--run")
        self.assertEqual((again["replayed"], code), (True, 0))
