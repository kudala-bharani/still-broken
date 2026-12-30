"""Exercise the application boundary without requesting any remote or native model."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from stillbroken import review, runner, service
from stillbroken.examples import EXAMPLES
from stillbroken.intake import report_text
from stillbroken.runner._pins import wheel_dir


REPORTS = {item["id"]: item for item in EXAMPLES}
PROVIDER = {
    "STILLBROKEN_LLM_BASE_URL": "https://provider.example.test/v1",
    "STILLBROKEN_LLM_MODEL": "test-model",
    "STILLBROKEN_LLM_API_KEY": "private-placeholder",
}


class PlannerBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(review, "available", return_value=False))
        self.enterContext(patch.dict(os.environ, PROVIDER, clear=True))
        self.transport = self.enterContext(patch("stillbroken.planner._provider.build_opener"))

    def tearDown(self):
        self.transport.assert_not_called()

    def test_bootstrap_has_no_credentials_and_explicit_modes(self):
        response = service.bootstrap()
        encoded = json.dumps(response)
        self.assertNotIn(PROVIDER["STILLBROKEN_LLM_API_KEY"], encoded)
        self.assertNotIn(PROVIDER["STILLBROKEN_LLM_BASE_URL"], encoded)
        default = response["planner"]["default"]
        self.assertIn(default, ("local", "guard"))
        modes = {m["id"]: m for m in response["planner"]["modes"]}
        self.assertTrue(modes[default]["available"])
        self.assertTrue(modes["local"]["available"])
        self.assertFalse(modes["device"]["available"])
        self.assertTrue(modes["llm"]["remote"])
        self.assertEqual(set(response["packages"]), {p["package"] for p in response["catalog"]})
        plan = service.analyze({"report": REPORTS["click-flag"], "package": "click"})
        self.assertEqual(plan["mode"], default)

    def test_local_examples_reach_preview_without_starting_the_runner(self):
        reports = {
            "jsonpath-fields": "jsonpath-nonmapping",
            "click-flag": "click-typed-flag",
            "pydash-samples": "pydash-sample-size",
            "click-linked": "click-optional-value",
        }
        with patch.object(runner, "run_matrix") as run:
            for key, expected in reports.items():
                report = REPORTS[key]
                with self.subTest(key=key):
                    plan = service.analyze(
                        {"report": report, "package": report["package"], "mode": "local"}
                    )
                    self.assertEqual(plan["mode"], "local")
                    self.assertEqual(plan["status"], "ready")
                    self.assertEqual(plan["probe_id"], expected)
                    self.assertTrue(plan["evidence"])
                    self.assertTrue(all(quote in report_text(report) for quote in plan["evidence"]))
                    preview = service.preview(plan)
                    self.assertEqual(preview["params"], plan["params"])
                    self.assertEqual({row["kind"] for row in preview["checks"]}, {"control", "symptom"})
            run.assert_not_called()

    def test_only_explicit_boolean_consent_enables_the_configured_provider(self):
        data = {"report": REPORTS["click-linked"], "mode": "llm", "package": "click"}
        with patch.object(service, "plan", return_value={"status": "clarify"}) as route:
            for value in (None, False, 1, "true", ["yes"]):
                with self.subTest(consent=value), self.assertRaises(ValueError):
                    service.analyze(dict(data, provider_consent=value))
            route.assert_not_called()
            result = service.analyze(dict(data, provider_consent=True))
            self.assertEqual(result["status"], "clarify")
            route.assert_called_once()
            self.assertEqual(route.call_args.args[0], report_text(data["report"]))
            self.assertEqual(route.call_args.kwargs, {"package": "click", "mode": "llm"})

    def test_bad_package_or_unavailable_mode_never_calls_a_planner(self):
        with patch.object(service, "plan") as plan, patch.object(review, "device_plan") as native:
            for extra in ({"package": "unlisted"}, {"mode": "device"}, {"mode": "unknown"}):
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    service.analyze({"report": REPORTS["click-flag"], **extra})
            plan.assert_not_called()
            native.assert_not_called()

    def test_cross_check_reports_missing_symptoms_and_changed_inputs(self):
        data = {
            "report": REPORTS["jsonpath-fields"],
            "package": "jsonpath-ng",
            "probe_id": "jsonpath-nonmapping",
        }
        complete = service.cross_check(dict(data, params={}))
        self.assertEqual(complete["verdict"], "covered")
        for mode in ("local", "device", "llm", "rules"):
            with self.subTest(mode=mode):
                result = service.cross_check(dict(data, mode=mode, params={"operations": "filter"}))
                self.assertEqual(result["verdict"], "gap")
                self.assertCountEqual(result["missing"], ["Update a list", "Update a string"])
        changed = service.cross_check(dict(data, params={"field": "other"}))
        self.assertEqual(changed["verdict"], "gap")
        self.assertIn("field", changed["summary"])

    def test_second_opinion_can_disagree_or_decline(self):
        base = {"engine": "Independent reviewer", "duration_ms": 10, "evidence": []}
        alt = dict(base, status="ready", probe_id="click-typed-flag")
        self.assertEqual(review.compare_choice(alt, "click-exit-stderr", {})["verdict"], "gap")
        unclear = dict(base, status="clarify", question="What value did you pass?")
        decision = review.compare_choice(unclear, "click-typed-flag", {})
        self.assertEqual(decision["verdict"], "unclear")
        self.assertEqual(decision["question"], unclear["question"])


class DeviceBridgeTests(unittest.TestCase):
    def setUp(self):
        review.available.cache_clear()
        self.addCleanup(review.available.cache_clear)
        self.enterContext(patch.object(review.sys, "platform", "darwin"))
        self.enterContext(patch.object(review, "BINARY", Path(__file__)))
        self.process = self.enterContext(patch.object(review.subprocess, "run"))

    def test_device_result_uses_a_real_passage_and_no_provider_credentials(self):
        self.process.return_value.stdout = json.dumps({"choice": "click-typed-flag", "source": "L1"})
        text = report_text(REPORTS["click-flag"])
        with patch.dict(os.environ, PROVIDER):
            result = review.device_plan(text, runner.catalog(), package="click")
        self.assertEqual((result["mode"], result["probe_id"]), ("device", "click-typed-flag"))
        self.assertEqual(result["params"], {"name": "version", "typed": True})
        args, kwargs = self.process.call_args
        request = json.loads(kwargs["input"])
        self.assertTrue(all(key.startswith("click-") for key in request["choices"]))
        self.assertIn(request["passages"][0], result["evidence"])
        self.assertNotIn(text, str(args))
        self.assertTrue(set(kwargs["env"]).isdisjoint(PROVIDER))
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)

    def test_oversized_reports_stop_before_launch(self):
        for text in ("a" * 3501, "line\n" * 701):
            with self.assertRaises(ValueError):
                review.device_plan(text, runner.catalog())
        self.process.assert_not_called()

    def test_line_heavy_reports_are_repacked_into_verifiable_passages(self):
        text = (
            report_text(REPORTS["click-flag"]) + "\n" + "\n".join(f"trace line {i:03d}" for i in range(195))
        )
        self.process.return_value.stdout = json.dumps({"choice": "click-typed-flag", "source": "L1"})
        result = review.device_plan(text, runner.catalog(), package="click")
        passages = json.loads(self.process.call_args.kwargs["input"])["passages"]
        self.assertLessEqual(len(passages), 18)
        self.assertTrue(all(part in text and len(part) <= 210 for part in passages))
        self.assertEqual(" ".join(" ".join(passages).split()), " ".join(text.split()))
        self.assertIn(passages[0], result["evidence"])

    def test_native_second_opinion_uses_only_the_report_and_catalog(self):
        self.process.return_value.stdout = json.dumps({"choice": "click-typed-flag", "source": "L1"})
        request = {
            "report": REPORTS["click-flag"],
            "probe_id": "click-typed-flag",
            "package": "click",
            "mode": "local",
            "params": {"name": "edited-name"},
        }
        with patch.object(review, "available", return_value=True):
            result = service.cross_check(request)
            self.assertEqual(result["verdict"], "gap")
            self.assertIn("name", result["summary"])
            self.assertNotIn("edited-name", self.process.call_args.kwargs["input"])
            # A native first opinion gets an independent local review.
            alternate = service.cross_check(dict(request, mode="device"))
            self.assertEqual(alternate["verdict"], "gap")
            self.process.assert_called_once()

    def test_malformed_device_output_is_never_taken_as_evidence(self):
        for reply in (
            "invalid JSON",
            "[]",
            '{"error":"private diagnostics"}',
            '{"choice":"pydash-sample-size","source":"L1"}',
            '{"choice":"click-typed-flag","source":"L0"}',
            '{"choice":"click-typed-flag","source":"L2"}',
        ):
            self.process.return_value.stdout = reply
            with self.subTest(reply=reply), self.assertRaises(review.ReviewUnavailable) as caught:
                review.device_plan("Boolean flag in Click", runner.catalog(), package="click")
            self.assertNotIn("private diagnostics", str(caught.exception))

    def test_availability_is_cached_and_timeout_is_nonfatal(self):
        self.process.side_effect = subprocess.TimeoutExpired("review", 10)
        self.assertFalse(review.available())
        self.assertFalse(review.available())
        self.process.assert_called_once()
        self.assertIn("--status", self.process.call_args.args[0])


class EvidenceTests(unittest.TestCase):
    def test_invalid_parameters_and_extra_executable_fields_never_run(self):
        request = {"probe_id": "click-typed-flag", "params": {}}
        with patch.object(runner, "run_matrix") as run:
            for extra in (
                {"code": "print(1)"},
                {"params": {"name": "bad value"}},
                {"reported": "v1"},
                {"target_python": "unknown"},
                {"versions": [], "url": "x"},
            ):
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    service.investigate({**request, **extra})
            run.assert_not_called()

    def test_malformed_saved_reports_are_rejected(self):
        with patch.object(runner, "run_matrix") as run:
            for item in (None, [], {}, {"schema": 2}, {"schema": 1, "matrix": {}}):
                with self.subTest(saved=item), self.assertRaises(ValueError):
                    service.replay(item)
            run.assert_not_called()

    @unittest.skipUnless(wheel_dir().exists(), "Fetch pinned releases for scope checks.")
    def test_draft_tracks_narrowed_checks_and_real_target(self):
        filters = service.investigate(
            {
                "probe_id": "jsonpath-nonmapping",
                "params": {"operations": "filter", "inputs": "list"},
                "versions": ["1.7.0", "1.8.0"],
            }
        )
        self.assertEqual(filters["decision"]["candidate"], "1.8.0")
        self.assertIn("filter only", filters["scope"])
        self.assertIn("one-item list", filters["scope"])
        self.assertNotIn("update", filters["draft"].lower())
        self.assertNotIn("string", filters["draft"].lower())
        self.assertIn(filters["scope"], filters["draft"])
        inferred = service.investigate(
            {
                "probe_id": "click-typed-flag",
                "params": {"typed": False, "name": "private-option"},
                "versions": ["8.2.0"],
                "target_python": "3.9",
            }
        )
        self.assertIn("inferred type", inferred["draft"])
        self.assertIn("inferred type", inferred["matrix"]["label"])
        self.assertIn("inferred type", inferred["test"])
        self.assertIn("Filter on a list", filters["test"])
        self.assertNotIn("explicit type", inferred["draft"])
        self.assertNotIn("private-option", inferred["draft"])
        self.assertIn("Python 3.9", inferred["draft"])

    @unittest.skipUnless(wheel_dir().exists(), "Fetch pinned wheels for live replay.")
    def test_live_evidence_ignores_timing_and_does_not_trust_exported_code(self):
        evidence = service.investigate(
            {
                "probe_id": "click-typed-flag",
                "params": {"name": "version"},
                "reported": "8.2.0",
                "versions": ["8.2.0", "8.2.1"],
            }
        )
        self.assertEqual(evidence["decision"]["candidate"], "8.2.1")
        saved = copy.deepcopy(evidence)
        saved["matrix"]["duration_ms"] = 1
        saved["matrix"]["releases"][0]["duration_ms"] = 5
        saved["test"] = "An edited attachment, never evaluated"
        saved["draft"] = "Untrusted note"
        self.assertEqual(service.fingerprint(saved["matrix"]), evidence["fingerprint"])
        matches, replayed = service.replay(saved)
        self.assertTrue(matches)
        self.assertEqual(replayed["test"], evidence["test"])
        self.assertEqual(replayed["draft"], evidence["draft"])

        saved["decision"]["candidate"] = "8.2.0"
        matches, corrected = service.replay(saved)
        self.assertFalse(matches)
        self.assertEqual(corrected["decision"]["candidate"], "8.2.1")

        saved["matrix"]["releases"][0]["checks"][0]["observed"] = "changed"
        with patch.object(runner, "run_matrix") as run, self.assertRaises(ValueError):
            service.replay(saved)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
