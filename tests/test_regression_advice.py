"""A later failure is distinct from reproducing a complaint on its reported release."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from stillbroken import runner, service
from stillbroken.decision import assess, draft_reply, scope_text
from stillbroken.runner._pins import wheel_dir
from stillbroken.scope import measurements


def click_matrix(*, include_partial: bool = False) -> dict:
    """Synthetic history with a passing baseline, then a failing symptom."""
    probe = "click-parameter-source" if include_partial else "click-typed-flag"
    params = runner.validate_params(probe, {"name": "private-option"})
    releases = {r["version"]: r for r in runner.release_info("click")}
    rows = []
    for version in ("8.1.8", "8.2.0"):
        checks = runner.preview_checks(probe, params)
        for check in checks:
            if version == "8.2.0" and check["id"] == "supplied":
                check.update(status="fail", observed="None" if include_partial else "False")
            else:
                check.update(status="pass", observed=check["expected"])
        status = "pass" if version == "8.1.8" else "partial" if include_partial else "fail"
        rows.append(dict(releases[version], status=status, checks=checks, error=None))
    return dict(package="click", probe_id=probe, params=params, python="3.12.14", releases=rows)


class RegressionAdviceTests(unittest.TestCase):
    def test_later_failure_does_not_reproduce_a_passing_reported_release(self):
        for partial in (False, True):
            with self.subTest(partial=partial):
                matrix = click_matrix(include_partial=partial)
                decision = assess(matrix, reported="8.1.8")
                self.assertEqual(decision["code"], "not_reproduced")
                self.assertIsNone(decision["candidate"])
                self.assertEqual(decision["last_failure"], "8.2.0")
                self.assertEqual(decision["versions"][-1]["failed"], ["supplied"])
                self.assertEqual(decision["transitions"][0]["to_status"], "fail")
                self.assertIn("8.1.8", decision["heading"])
                self.assertIn("8.2.0", decision["heading"])
                reply = draft_reply(matrix, decision)
                self.assertIn("regression", reply)
                self.assertIn("smallest failing input", reply)
                self.assertNotIn("private-option", reply)

    def test_failure_on_the_reported_release_keeps_the_symptom_but_omits_the_option_name(self):
        matrix = click_matrix()
        decision = assess(matrix, reported="8.2.0")
        self.assertEqual(decision["code"], "reproduced")
        self.assertIn("--private-option", matrix["releases"][-1]["checks"][0]["label"])
        reply = draft_reply(matrix, decision)
        self.assertIn("boolean flag", reply)
        self.assertNotIn("private-option", reply)

    def test_no_valid_observations_do_not_claim_a_completed_run(self):
        matrix = click_matrix()
        for row in matrix["releases"]:
            row.update(status="error", checks=[], error="Missing wheel")
        decision = assess(matrix, reported="8.2.0")
        self.assertEqual(decision["code"], "inconclusive")
        self.assertIn("No selected release", scope_text(matrix))
        reply = draft_reply(matrix, decision)
        self.assertNotIn("I ran", reply)
        self.assertNotIn("I tested", reply)
        self.assertIn("8.2.0", reply)
        self.assertIn("inconclusive", reply)

    @unittest.skipUnless(wheel_dir().exists(), "Fetch pinned releases for live reply checks.")
    def test_failing_click_workflows_keep_private_names_in_the_evidence_only(self):
        for probe, version in (("click-typed-flag", "8.2.0"), ("click-optional-value", "8.3.1")):
            with self.subTest(probe=probe):
                result = service.investigate(
                    dict(
                        probe_id=probe,
                        params={"name": "private-option"},
                        versions=[version],
                        reported=version,
                    )
                )
                self.assertEqual(result["decision"]["code"], "reproduced")
                self.assertIn("private-option", result["test"])
                self.assertNotIn("private-option", result["draft"])

    def test_withheld_advice_survives_replay_without_trusting_the_imported_copy(self):
        matrix = click_matrix()
        with patch.object(runner, "run_matrix", return_value=matrix):
            result = service.investigate(dict(probe_id=matrix["probe_id"], params=matrix["params"]))
            self.assertEqual(result["decision"]["code"], "reproduced")
            for status in ("needs_review", "unlinked"):
                saved = measurements(result, status)
                canonical = saved["draft"]
                saved["draft"] = "Keep the report open."
                same, rerun = service.replay(saved)
                self.assertTrue(same)
                self.assertEqual(rerun["scope_status"], status)
                self.assertEqual(rerun["draft"], canonical)
                self.assertEqual(rerun["fingerprint"], result["fingerprint"])
                self.assertEqual(rerun["decision"]["code"], "inconclusive")
                self.assertIsNone(rerun["decision"]["candidate"])
                self.assertEqual(rerun["decision"]["versions"], result["decision"]["versions"])
                saved["decision"]["candidate"] = "8.2.0"
                same, rerun = service.replay(saved)
                self.assertFalse(same)
                self.assertIsNone(rerun["decision"]["candidate"])
            for status in ("unknown", None, [], True):
                with self.assertRaisesRegex(ValueError, "scope"):
                    service.replay(dict(result, scope_status=status))

    def test_replay_ignores_key_order_but_distinguishes_booleans_from_numbers(self):
        matrix = click_matrix()
        with patch.object(runner, "run_matrix", return_value=matrix):
            result = service.investigate(
                dict(probe_id=matrix["probe_id"], params=matrix["params"], target_python="3.9")
            )
            saved = json.loads(json.dumps(result, sort_keys=True))
            self.assertTrue(service.replay(saved)[0])
            for index, number in ((0, 1), (1, 0), (0, 1.0), (1, 0.0)):
                with self.subTest(index=index, number=number):
                    edited = json.loads(json.dumps(saved))
                    edited["decision"]["versions"][index]["eligible"] = number
                    matches, fresh = service.replay(edited)
                    self.assertFalse(matches)
                    self.assertIs(fresh["decision"]["versions"][index]["eligible"], bool(number))


if __name__ == "__main__":
    unittest.main()
