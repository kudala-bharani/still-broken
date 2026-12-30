"""Study mechanics use two development examples and no model or package execution."""

from __future__ import annotations

from contextlib import redirect_stderr
import copy
from io import StringIO
import json
import os
import subprocess
import unittest
from unittest.mock import Mock, patch

from benchmarks import decision_study as study


class DecisionStudyTests(unittest.TestCase):
    def setUp(self):
        ids = ("by-location", "empty-draw")
        self.rows = [r for r in study.read(study.HERE / "holdout.json") if r["id"] in ids]
        refs = study.read(study.HERE / "holdout-references.json")
        self.refs = {key: refs[key] for key in ids}

    def fixture(self, probe_id, params, versions):
        """Small stand-in for two known release histories, never the scored dataset."""
        row = next(r for r in self.rows if r["expected"]["probe_id"] == probe_id)
        ref = self.refs[row["id"]]
        releases = []
        for version in versions:
            failed = ref["failures"].get(version, [])
            checks = [
                {
                    "id": key,
                    "status": "fail" if key in failed else "pass",
                    "observed": ref["failure_values"][key] if key in failed else expected,
                }
                for key, expected in (ref["symptoms"] | ref["controls"]).items()
            ]
            releases.append({"version": version, "status": "fail" if failed else "pass", "checks": checks})
        return {"probe_id": probe_id, "params": params, "releases": releases}

    def record(self, predict):
        return study.study(self.rows, self.refs, run=self.fixture, predict=predict)

    def test_only_observations_differ_and_gold_is_never_in_the_request(self):
        self.rows[0]["reason"] = "Private reference explanation"
        requests = []

        def collect(request):
            requests.append(request)
            return {"action": "uncertain"}

        report = self.record(collect)
        self.assertEqual(len(requests), 4)
        bare, observed, second_observed, second_bare = requests
        for first, second in ((bare, observed), (second_bare, second_observed)):
            self.assertTrue(second["prompt"].startswith(first["prompt"] + "\n"))
            self.assertEqual(first["choices"], second["choices"])
            self.assertIn("uncertain", first["choices"])
            payload = json.loads(first["prompt"])
            self.assertEqual(
                set(payload),
                {
                    "package",
                    "report",
                    "reported_version",
                    "target_python",
                    "approved_test",
                    "description",
                    "inputs",
                    "assertions",
                    "releases",
                },
            )
            self.assertEqual({c["kind"] for c in payload["assertions"]}, {"control", "symptom"})
            self.assertNotIn("Private reference explanation", second["prompt"])
            self.assertNotIn("http", second["prompt"])
        withdrawn = next(r for r in json.loads(bare["prompt"])["releases"] if r["version"] == "1.9.0")
        self.assertTrue(withdrawn["withdrawn"])
        self.assertFalse(withdrawn["eligible"])
        self.assertIn("AttributeError", observed["prompt"])
        self.assertNotIn("AttributeError", bare["prompt"])
        self.refs["by-location"]["candidate"] = "1.18.0"
        changed = self.record(collect)
        self.assertEqual(report["prompts_sha256"], changed["prompts_sha256"])
        self.assertNotEqual(report["reference_sha256"], changed["reference_sha256"])

    def test_measurement_distinguishes_wrong_release_from_unwarranted_upgrade(self):
        predict = Mock(
            side_effect=[
                {"action": "verified@1.18.0"},
                {"action": "verified@1.9.1"},
                {"action": "reproduced"},
                {"action": "verified@8.1.0"},
            ]
        )
        study_data = study.with_diagnostics(self.record(predict))
        report, evidence, policy = [study_data["modes"][key] for key in ("report", "evidence", "policy")]
        self.assertEqual((report["wrong_version"], report["unwarranted_upgrades"]), (1, 1))
        self.assertEqual((report["incorrect_upgrades"], report["missed_upgrades"]), (2, 1))
        self.assertEqual(evidence["correct_upgrades"], 1)
        self.assertEqual(evidence["exact"], 2)
        self.assertEqual(policy["exact"], 2)
        self.assertEqual(study_data["paired"]["evidence_only"], 2)
        self.assertEqual(study_data["changed"], 2)
        self.assertEqual(study_data["evidence_matches"], 2)

    def test_uncertainty_errors_and_inconclusive_have_distinct_denominators(self):
        predict = Mock(
            side_effect=[
                {"action": "uncertain"},
                {"action": "inconclusive"},
                {"error": "timeout"},
                {"action": "invalid", "private": "never save me"},
            ]
        )
        result = study.with_diagnostics(self.record(predict))
        self.assertNotIn("never save me", json.dumps(result))
        self.assertEqual(result["total"], 2)
        report, evidence = [result["modes"][key] for key in study.ARMS]
        self.assertEqual((report["abstained"], report["errors"], report["covered"]), (1, 1, 0))
        self.assertEqual((evidence["decisive"], evidence["errors"], evidence["covered"]), (0, 1, 1))
        self.assertEqual(evidence["distribution"]["inconclusive"], 1)
        self.assertEqual(result["paired"]["neither"], 2)

    def test_setup_failure_never_creates_evidence_or_a_policy_upgrade(self):
        def missing(probe, params, versions):
            return {
                "probe_id": probe,
                "params": params,
                "releases": [{"version": v, "status": "error", "checks": []} for v in versions],
            }

        result = study.study(self.rows, self.refs, run=missing, predict=lambda req: {"action": "uncertain"})
        self.assertEqual((result["controls"], result["symptoms"], result["evidence_matches"]), (0, 0, 0))
        self.assertEqual(result["total"], 2)
        for case in result["cases"].values():
            self.assertEqual(case["results"]["policy"]["code"], "inconclusive")
            self.assertIsNone(case["results"]["policy"]["candidate"])

    def test_saved_predictions_rescore_without_inference_and_replay_detects_drift(self):
        saved = self.record(lambda req: {"action": "uncertain"})
        offline = Mock(side_effect=AssertionError("Offline check must not call a model or runner."))
        restored = study.study(self.rows, self.refs, saved=saved, predict=offline, run=offline)
        self.assertEqual(restored, saved)
        self.assertEqual(
            study.study(self.rows, self.refs, run=self.fixture, predict=offline, saved=saved, replay=True),
            saved,
        )
        saved["cases"]["by-location"]["observations"]["1.8.0"]["checks"]["key"][1] = "different"
        with self.assertRaisesRegex(ValueError, "live wheel observations differ"):
            study.study(self.rows, self.refs, run=self.fixture, saved=saved, replay=True, predict=offline)

    def test_integrity_checks_reject_changed_scores_observations_and_records(self):
        saved = self.record(lambda req: {"action": "uncertain"})
        for item in ("summary", "missing", "score", "observation"):
            changed = copy.deepcopy(saved)
            cases = changed["cases"]
            if item == "summary":
                changed["modes"]["report"]["exact"] = 42
            elif item == "missing":
                del cases["empty-draw"]["results"]["evidence"]
            elif item == "score":
                cases["empty-draw"]["results"]["report"]["correct"] = True
            else:
                cases["by-location"]["observations"]["1.8.0"]["checks"]["key"][1] = "different"
            with (
                self.subTest(field=item),
                patch.object(study, "read", return_value=changed),
                patch.object(study, "inputs", return_value=(self.rows, self.refs)),
                self.assertRaises((ValueError, KeyError)),
            ):
                study.load_results()

    def test_bridge_emits_only_bounded_errors_and_does_not_inherit_provider_credentials(self):
        request = {"prompt": "Private input", "choices": ["uncertain", "reproduced"]}
        with patch.object(study.subprocess, "run") as proc, patch.dict(os.environ, SECRET="hidden"):
            proc.return_value.stdout = '{"action":"reproduced","action":"uncertain"}'
            self.assertEqual(study.invoke(request), {"error": "invalid_output"})
            args, kwargs = proc.call_args
            self.assertNotIn("Private input", str(args))
            self.assertNotIn("SECRET", kwargs["env"])
            self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
            proc.side_effect = subprocess.TimeoutExpired("helper", 1, output="secret")
            self.assertEqual(study.invoke(request), {"error": "timeout"})
            proc.assert_called()
            self.assertEqual(proc.call_count, 2)

    def test_primary_snapshot_is_read_only_and_loads_offline(self):
        with patch.object(study.subprocess, "run", side_effect=AssertionError("Unexpected process")):
            result = study.load_results()
            self.assertEqual((result["total"], len(result["cases"])), (20, 20))
            self.assertEqual(sum(result["paired"].values()), result["total"])
            for counts in result["modes"].values():
                self.assertEqual(sum(counts["distribution"].values()), result["total"])
                self.assertEqual(
                    counts["correct_upgrades"] + counts["missed_upgrades"], result["reference_upgrades"]
                )
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                study.main(["--record"])
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
