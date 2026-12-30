"""Offline contracts for the release lab. Uses no network or cached packages."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stillbroken.runner import (
    catalog,
    export_test,
    preview_checks,
    release_info,
    run_matrix,
    validate_params,
)
from stillbroken.runner import _engine, _pins


class CatalogTests(unittest.TestCase):
    def test_probes_have_reviewable_defaults(self):
        items = catalog()
        self.assertEqual(len(items), len({item["id"] for item in items}))
        for item in items:
            key = item["id"]
            with self.subTest(probe=key):
                self.assertEqual(validate_params(key, {}), item["defaults"])
                props = item["parameters"]["properties"]
                self.assertEqual(item["defaults"], {k: v["default"] for k, v in props.items()})
                self.assertFalse(item["parameters"]["additionalProperties"])
                all_versions = [x["version"] for x in release_info(item["package"])]
                self.assertEqual([v for v in all_versions if v in item["releases"]], item["releases"])
                preview = preview_checks(key, {})
                self.assertEqual({x["kind"] for x in preview}, {"symptom", "control"})
                self.assertEqual(len({x["id"] for x in preview}), len(preview))
                self.assertEqual(preview, preview_checks(key, item["defaults"]))
                self.assertEqual(preview, json.loads(json.dumps(preview)))
                for check in preview:
                    self.assertEqual(set(check), {"id", "label", "kind", "code", "expected"})
                    ast.parse(check["code"])
                source = export_test(key, {})
                ast.parse(source)
                self.assertNotIn("import stillbroken", source)
                self.assertEqual(source.count("    def test_"), len(preview))

    def test_pin_and_parameter_data_are_not_mutable_through_the_api(self):
        copy = catalog()[0]
        original = validate_params(copy["id"], {})
        copy["defaults"].clear()
        copy["parameters"]["properties"].clear()
        self.assertEqual(validate_params(copy["id"], {}), original)
        rows = release_info("jsonpath-ng")
        yanked = next(r for r in rows if r["version"] == "1.9.0")
        self.assertTrue(yanked["yanked"])
        self.assertIn("requires-python", yanked["yanked_reason"])
        yanked["yanked"] = False
        self.assertNotEqual(rows, release_info("jsonpath-ng"))

    def test_typed_inputs_reject_unknown_fields_and_unsafe_values(self):
        cases = [
            ("no-such-operation", {}),
            ("click-typed-flag", {"name": "x\n"}),
            ("click-typed-flag", {"name": "u" * 25}),
            ("click-typed-flag", {"name": "--force"}),
            ("click-typed-flag", {"typed": 1}),
            ("click-optional-value", {"kind": "float"}),
            ("click-parameter-source", {"name": "two words"}),
            ("click-exit-stderr", {"exit_code": True}),
            ("click-float-clamp", {"minimum": 1, "maximum": 0}),
            ("click-float-clamp", {"minimum": -1001}),
            ("click-float-clamp", {"maximum": float("nan")}),
            ("jsonpath-full-path", {"field": "a.b"}),
            ("jsonpath-nonmapping", {"operations": ["filter"]}),
            ("jsonpath-negative-index", {"index": 0}),
            ("pydash-range-index", {"stop": 1000}),
            ("pydash-range-index", {"step": 0}),
            ("pydash-sample-size", {"count": -1}),
            ("pydash-sample-size", {"count": 65}),
            ("pydash-sample-size", {"size": 3.0}),
            ("pydash-sample-size", {"code": "print('irrelevant')"}),
            ("pydash-sample-size", None),
        ]
        with patch.object(_engine, "_invoke") as invoke:
            for key, params in cases:
                with self.subTest(probe=key, params=params):
                    for entrypoint in (validate_params, preview_checks, export_test, run_matrix):
                        with self.assertRaises(ValueError):
                            entrypoint(key, params)
            invoke.assert_not_called()

    def test_only_distinct_whitelisted_releases(self):
        bad = [[], [["8.2.0"]], ["8.2.0", "8.2.0"], ["1.8.0"], ["unknown"], "8.2.0", {}]
        with patch.object(_engine, "_invoke") as invoke:
            for versions in bad:
                with self.subTest(versions=versions), self.assertRaises(ValueError):
                    run_matrix("click-typed-flag", {}, versions)
            invoke.assert_not_called()
        with self.assertRaises(ValueError):
            release_info("ply")

    def test_reduced_scope_does_not_add_unrequested_symptoms(self):
        params = {"field": "a", "operations": "filter", "inputs": "string"}
        checks = preview_checks("jsonpath-nonmapping", params)
        self.assertEqual([c["id"] for c in checks], ["filter-string", "filter-dict"])
        self.assertEqual(checks[0]["expected"], "'a'")


class EvidenceTests(unittest.TestCase):
    def _row(self, observation):
        with patch.object(_engine, "_invoke", return_value=observation):
            return run_matrix("click-exit-stderr", {}, ["8.2.0"])["releases"][0]

    def test_failed_control_overrides_symptom(self):
        row = self._row(
            [
                {"id": "stderr", "observed": "''", "status": "fail"},
                {"id": "stdout", "observed": "''", "status": "fail"},
            ]
        )
        self.assertEqual(row["status"], "error")
        self.assertIn("control", row["error"])
        self.assertEqual(len(row["checks"]), 2)

    def test_malformed_and_unstable_results_are_never_reproduction(self):
        good_control = {"id": "stdout", "observed": "'test'", "status": "pass"}
        bad = [
            None,
            [],
            [good_control],
            [{"id": "stderr", "status": "pass", "observed": "''"}, good_control],
            [{"id": "stderr", "status": "fail", "observed": "'test'"}, good_control],
            [{"id": "stderr", "status": "error", "observed": "Unstable"}, good_control],
            [good_control, good_control],
        ]
        for value in bad:
            with self.subTest(result=value):
                row = self._row(value)
                self.assertEqual(row["status"], "error")
                self.assertTrue(row["error"])

    def test_timeout_is_inconclusive(self):
        with patch.object(_engine, "_invoke", side_effect=subprocess.TimeoutExpired("worker", 1)):
            row = run_matrix("click-exit-stderr", {}, ["8.2.0"])["releases"][0]
        self.assertEqual(row["status"], "error")
        self.assertIn("timed out", row["error"])

    def test_cache_errors_never_reach_the_worker(self):
        pin = _pins.PINS["click"]["8.2.0"]
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, STILLBROKEN_WHEELS=tmp):
            with patch.object(subprocess, "run") as launch:
                missing = run_matrix("click-typed-flag", {}, ["8.2.0"])["releases"][0]
                self.assertEqual(missing["status"], "error")
                self.assertIn("Missing", missing["error"])
                file = Path(tmp) / pin["filename"]
                file.write_bytes(b"0" * pin["size"])
                corrupted = run_matrix("click-typed-flag", {}, ["8.2.0"])["releases"][0]
                self.assertEqual(corrupted["status"], "error")
                self.assertIn("Integrity", corrupted["error"])
                self.assertEqual(corrupted["checks"], [])
                launch.assert_not_called()

    def test_worker_gets_only_the_normalized_plan(self):
        completed = subprocess.CompletedProcess([], 0, b"[]")
        with (
            patch.dict(os.environ, HIDDEN_CREDENTIAL="unrelated"),
            patch.object(_engine, "verified", return_value=b"test"),
            patch.object(subprocess, "run", return_value=completed) as launch,
        ):
            run_matrix("click-typed-flag", {}, ["8.2.0"])
        args, kwargs = launch.call_args
        self.assertIn("-IBS", args[0])
        self.assertNotIn("HIDDEN_CREDENTIAL", kwargs["env"])
        self.assertFalse(kwargs.get("shell", False))
        self.assertFalse(Path(kwargs["cwd"]).exists())
        self.assertEqual(
            json.loads(kwargs["input"]),
            {
                "probe_id": "click-typed-flag",
                "version": "8.2.0",
                "params": {"name": "verbose", "typed": True},
            },
        )


if __name__ == "__main__":
    unittest.main()
