"""The browser route, replay receipt, process boundaries and paired measurement score."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from benchmarks.coverage_score import check_item, summary
from stillbroken import server
from stillbroken.lab import engine, service
from stillbroken.lab.contract import digest, encode

REPORT = {
    "title": "Example with private context",
    "body": "import pydash\nassert pydash.chunk([1,2], 1) == [[1], [2]]",
}
VERSIONS = ["5.0.1", "8.1.0"]


def request():
    data = {"report": REPORT}
    top = service.plan(data)["candidates"][0]
    return {**data, "versions": VERSIONS, "id": top["id"], "confirmed": True}


class LabService(unittest.TestCase):
    def test_preview_is_inert_and_primary_only(self):
        with (
            patch.object(engine, "_invoke", side_effect=AssertionError),
            patch.object(subprocess, "run", side_effect=AssertionError),
        ):
            result = server.ROUTES["/api/examples/plan"]({"report": REPORT})
            self.assertEqual((result["package"], len(result["candidates"])), ("pydash", 1))
            self.assertEqual(result["candidates"][0]["expected"]["value"], [[1], [2]])
            linked = {**REPORT, "url": "https://github.com/dgilland/pydash/issues/1"}
            primary = {"body": "The app fails", "linked": [linked], "repository": "dgilland/pydash"}
            result = service.plan({"report": primary})
            self.assertEqual((result["package"], result["candidates"]), ("pydash", []))

    def test_sensitive_inputs_fail_closed(self):
        for heading in [
            "CVE-2001-0000",
            "security advisory",
            "-----BEGIN PRIVATE KEY",
            "token=placeholder",
            '{"api_key": "example-content"}',
            "Authorization: Bearer example-content",
            "$ tool --token example-content",
        ]:
            response = service.plan({"report": {**REPORT, "title": heading}})
            self.assertTrue(response["withheld"])
            self.assertFalse(response["candidates"])

    def test_gap_guidance_is_specific_and_does_not_copy_inputs(self):
        for package, body, signal in [
            ("click", "Usage: secretname --amount 12", "declaration"),
            ("click", "Windows crashes in secretname", "operating system"),
            ("jsonpath-ng", "json.load(open('secretname'))", "inline"),
            ("jsonpath-ng", "Regular expression =~ secretname", "regular expression"),
            ("pydash", "lambda x: secretname(x)", "Custom Python"),
        ]:
            plan = service.plan({"report": {"body": body}, "package": package})
            self.assertEqual(plan["candidates"], [])
            self.assertIn(signal, plan["hint"])
            self.assertIn(package, plan["request"])
            self.assertNotIn("secretname", plan["request"])
        self.assertNotIn("request", service.plan({"report": REPORT}))
        sensitive = service.plan({"report": {**REPORT, "title": "token=placeholder"}})
        self.assertNotIn("request", sensitive)

    def test_preview_keeps_numeric_types_and_mapping_order(self):
        data = {"report": {"body": "pydash.to_list({'10': 1.0, '2': 3})"}}
        proposal = service.plan(data)["candidates"][0]
        result = service.investigate(
            {**data, "confirmed": True, "id": proposal["id"], "versions": VERSIONS}
        )
        self.assertIn('{"10":1.0,"2":3}', "".join(proposal["exact_inputs"].values()))
        preview = service.preview_receipt({"receipt": result["receipt"]})
        self.assertEqual(preview["exact_inputs"], proposal["exact_inputs"])
        self.assertEqual(result["exact_inputs"], proposal["exact_inputs"])

    def test_two_part_and_unavailable_development_releases(self):
        for text, expected in [
            ("Installed Click 6.2.", "6.2"),
            ("[click v6.7] Unexpected behavior", "6.7"),
            ("Click version is 7.0.", "7.0"),
            ("Click, `main` (8.4.5.dev0)", "8.4.5.dev0"),
            ("Click 8.3.2rc1", "8.3.2rc1"),
            ("This fails on Python 3.12", None),
            ("The rollback to Click 7.0 works", None),
            ("https://docs.example.org/click-6.2", None),
            ("click 6.2 or 6.6", None),
            ("click 7.0 and Click 8.5.1", None),
        ]:
            result = service.plan({"report": {"body": text}, "package": "click"})
            self.assertEqual(result["reported"]["version"], expected, text)

    def test_multiple_package_context_needs_disambiguation(self):
        ambiguous = {"body": "Using pydash with jsonpath-ng. Which is wrong?"}
        self.assertIsNone(service.plan({"report": ambiguous})["package"])
        self.assertEqual(service.plan({"report": ambiguous, "package": "click"})["package"], "click")
        for value in [False, [], {}, "setuptools"]:
            with self.assertRaises(ValueError):
                service.plan({"report": REPORT, "package": value})

    def test_no_stale_plans_extra_fields_or_arbitrary_versions(self):
        base = request()
        for patch_data in [
            {"id": "deadbeef"},
            {"report": {**REPORT, "title": "Changed title"}},
            {"confirmed": "yes"},
            {"confirmed": False},
            {"spec": {}},
            {"script": "anything"},
            {"versions": []},
            {"versions": [3]},
            {"versions": ["5.0.1", "5.0.1"]},
            {"versions": ["current"]},
            {"versions": "5.0.1"},
        ]:
            with self.subTest(value=patch_data), self.assertRaises(ValueError):
                service.investigate({**base, **patch_data})

    def test_three_repeats_clean_receipt_and_replay(self):
        result = server.ROUTES["/api/examples/run"](request())
        self.assertEqual(result["observed"], 2)
        self.assertEqual(result["matching"], VERSIONS)
        self.assertEqual(result["repeats"], 3)
        self.assertNotIn("decision", result)
        saved = result["receipt"]
        self.assertNotIn(REPORT["title"], saved)
        self.assertNotIn("import", saved)
        self.assertNotIn("expected", saved)
        self.assertEqual(server.ROUTES["/api/examples/inspect"]({"receipt": saved})["versions"], VERSIONS)
        with self.assertRaises(ValueError):
            service.verify({"receipt": saved})
        rerun = server.ROUTES["/api/examples/replay"]({"receipt": saved, "confirmed": True})
        self.assertTrue(rerun["comparison"]["matches"])
        self.assertEqual(rerun["digest"], result["digest"])
        self.assertEqual(rerun["receipt"], saved)

    def test_changed_receipt_and_new_checksum_do_not_authorize_unsupported_inputs(self):
        saved = json.loads(service.investigate(request())["receipt"])
        saved["spec"]["function"] = "unsupported"
        with self.assertRaisesRegex(ValueError, "changed"):
            engine.inspect_receipt(json.dumps(saved))
        del saved["digest"]
        saved["digest"] = digest(saved)
        with self.assertRaises(ValueError):
            engine.inspect_receipt(json.dumps(saved))
        self.assertNotEqual(digest({"a": 1, "b": 2}), digest({"b": 2, "a": 1}))

    def test_receipt_rejects_untyped_or_contradictory_results(self):
        saved = service.investigate(request())["receipt"]
        for change in (
            {"result": {"note": "no observation"}},
            {"result": {"value": 1, "exception": "TypeError"}},
            {"result": None},
            {"error": "despite a value"},
        ):
            example = json.loads(saved)
            example["releases"][0].update(change)
            del example["digest"]
            example["digest"] = digest(example)
            with self.assertRaises(ValueError):
                engine.inspect_receipt(json.dumps(example))

    def test_replay_detects_drift_including_type_and_error(self):
        with patch.object(engine, "_invoke", return_value={"value": 1}):
            result = service.investigate(request())
        for change in [{"value": True}, {"value": 1.0}, {"exception": "TypeError"}]:
            with patch.object(engine, "_invoke", return_value=change):
                self.assertFalse(engine.replay(result["receipt"])["comparison"]["matches"])
        with patch.object(engine, "_invoke", side_effect=ValueError("control")):
            failed = service.investigate(request())
            self.assertEqual(failed["observed"], 0)
            self.assertFalse(engine.replay(failed["receipt"])["comparison"]["matches"])

    def test_two_independent_processes_must_agree_on_the_typed_observation(self):
        for second in ({"value": 1.0}, {"value": True}, ValueError("control")):
            with (
                self.subTest(second=second),
                patch.object(engine, "_invoke", side_effect=[{"value": 1}, second]) as launch,
            ):
                outcome = service.investigate({**request(), "versions": [VERSIONS[0]]})
                self.assertEqual([call.kwargs["repeats"] for call in launch.call_args_list], [2, 1])
                self.assertEqual(outcome["processes"], 2)
                self.assertEqual(outcome["observed"], 0)
                self.assertIsNone(outcome["releases"][0]["result"])
                self.assertTrue(outcome["releases"][0]["error"])
                self.assertIsNone(json.loads(outcome["receipt"])["releases"][0]["result"])

    def test_failed_control_is_not_a_library_exception(self):
        fake = subprocess.CompletedProcess([], 0, stdout=encode({"error": "control"}))
        with patch.object(subprocess, "run", return_value=fake):
            result = service.investigate(request())
        self.assertEqual(result["observed"], 0)
        self.assertTrue(all(r["result"] is None and "control" in r["error"] for r in result["releases"]))

    def test_missing_artifact_and_worker_timeout(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(engine, "wheel_dir", return_value=Path(directory)),
        ):
            result = service.investigate(request())
            self.assertIn("fetch_examples", result["releases"][0]["error"])
            self.assertIn("fetch_wheels", result["releases"][1]["error"])
        with patch.object(engine, "_invoke", side_effect=subprocess.TimeoutExpired("worker", 8)):
            result = service.investigate(request())
            self.assertEqual(result["observed"], 0)
            self.assertIn("Timed out", result["releases"][0]["error"])

    def test_command_line_round_trip(self):
        def cli(args, value):
            job = subprocess.run(
                [sys.executable, "-EsBS", "-m", "stillbroken.lab", *args],
                input=value,
                capture_output=True,
                timeout=20,
            )
            self.assertEqual(job.returncode, 0, job.stderr[:360])
            return job.stdout

        data = encode({"report": REPORT})
        proposal = json.loads(cli(["plan"], data))["candidates"][0]
        saved = cli(["run", "--id", proposal["id"], "--version", "8.1.0", "--receipt"], data)
        self.assertTrue(json.loads(cli(["replay"], saved))["comparison"]["matches"])


class CoverageScoring(unittest.TestCase):
    def test_union_deduplication_dissent_and_symptoms(self):
        item = {
            "key": "a" * 12,
            "package": "click",
            "operation": "call",
            "input_sha256": "b" * 64,
            "readout_sha256": "c" * 64,
            "observed": ["8.0.1", "8.0.2"],
            "failed": ["7.1.2"],
            "variants": 2,
            "variants_without_paths": 2,
            "reported": "8.0.1",
            "reviews": [{"fit": "exact", "version": "8.0.1", "symptom": ["8.0.1"]}] * 2,
        }
        check_item(item)
        dissent = {
            **item,
            "reviews": [{"fit": "exact", "version": "none"}, {"fit": "partial", "version": "none"}],
        }
        check_item(dissent)
        row = {"upgrade": None, "stratum": "click", "skip": False}
        test = summary(
            [
                {**row, "fixed": item, "example": item},
                {**row, "example": item},
                {**row, "example": dissent},
                {**row, "skip": True},
            ]
        )
        self.assertEqual(
            [test[k] for k in ("total", "original", "combined", "gained", "lost", "symptom_observed")],
            [4, 1, 2, 1, 0, 2],
        )
        self.assertEqual(test["example"]["grade_counts"], {"exact": 2, "disputed": 1})
        a, b = item["reviews"]
        different = {**item, "reviews": [a, {**b, "symptom": ["8.0.2"]}]}
        self.assertEqual(summary([{**row, "example": different}])["symptom_observed"], 0)
        with self.assertRaises(ValueError):
            check_item({**item, "observed": ["8.0.2", "8.0.3"]})
