"""Decision and reply contracts using small, offline release observations."""

from __future__ import annotations

import copy
import itertools
import unittest

from stillbroken.decision import assess, draft_reply


def release(version, status="pass", *, yanked=False, requires=None, compatible=True):
    """Two independent symptoms from jsonpath-ng #104 plus a dictionary control."""
    checks = []
    for method in ("update", "filter"):
        failed = status == "fail" or (status == "partial" and method == "update")
        checks.append(
            {
                "id": f"{method}-list",
                "kind": "symptom",
                "label": f"{method.title()} a list",
                "expected": "['c']",
                "observed": "TypeError: list indices must be integers or slices, not str"
                if failed
                else "['c']",
                "status": "fail" if failed else "pass",
            }
        )
    checks.append(
        {
            "id": "update-dict",
            "kind": "control",
            "label": "Update a dictionary",
            "expected": "{'c': 2}",
            "observed": "{'c': 2}",
            "status": "pass",
        }
    )
    return {
        "version": version,
        "status": status,
        "checks": [] if status == "error" else checks,
        "error": "Missing artifact" if status == "error" else None,
        "yanked": yanked,
        "yanked_reason": "Missing release metadata" if yanked else None,
        "requires_python": requires,
        "compatible": compatible,
    }


def matrix(*rows):
    return {
        "package": "jsonpath-ng",
        "label": "Named fields on lists",
        "python": "3.12.14",
        "releases": list(rows),
    }


class DecisionTests(unittest.TestCase):
    def test_partial_fix_then_withdrawn_version_then_eligible_release(self):
        data = matrix(
            release("1.18.0", requires=">=3.11"),
            release("1.7.0", "fail"),
            release("1.9.1", requires=">=3.11"),
            release("1.8.0", "partial"),
            release("1.9.0", yanked=True),
        )
        before = copy.deepcopy(data)
        result = assess(data, reported="1.7.0")
        self.assertEqual(result["code"], "verified")
        self.assertEqual(result["candidate"], "1.9.1")
        self.assertEqual(result["latest"], "1.18.0")
        self.assertEqual(result["last_failure"], "1.8.0")
        self.assertEqual(
            [r["version"] for r in result["versions"]], ["1.7.0", "1.8.0", "1.9.0", "1.9.1", "1.18.0"]
        )
        self.assertEqual(result["versions"][1]["failed"], ["update-list"])
        self.assertEqual(result["versions"][1]["passed"], ["filter-list"])
        self.assertFalse(result["versions"][2]["eligible"])
        reply = draft_reply(data, result)
        self.assertIn("jsonpath-ng", reply)
        self.assertIn("1.9.1", reply.splitlines()[-1])
        self.assertNotIn("1.9.0", reply.splitlines()[-1])
        self.assertIn(("yanked", "1.9.0"), {(w["kind"], w["version"]) for w in result["warnings"]})
        self.assertEqual(data, before, "Assessing a release history must not rewrite evidence.")

    def test_latest_partial_keeps_the_remaining_symptom_visible(self):
        data = matrix(release("1.7.0", "fail"), release("1.8.0", "partial"))
        result = assess(data)
        self.assertEqual(result["code"], "partial")
        self.assertIsNone(result["candidate"])
        self.assertIn("Update a list", result["detail"])
        self.assertNotIn("Filter a list", result["detail"])
        self.assertEqual([t["id"] for t in result["transitions"]], ["filter-list"])
        text = draft_reply(data, result)
        self.assertIn("1/2", text)
        self.assertIn("Update a list", text)
        self.assertNotIn("1/3", text, "Controls are not symptoms.")

    def test_a_later_regression_invalidates_an_earlier_candidate(self):
        earlier = [release("1.7.0", "fail"), release("1.8.0"), release("1.9.1")]
        for status, code in [("fail", "reproduced"), ("partial", "partial")]:
            with self.subTest(status=status):
                regression = release("1.10.0", status)
                result = assess(matrix(*earlier, regression))
                self.assertEqual(result["code"], code)
                self.assertIsNone(result["candidate"])
                self.assertEqual(result["last_failure"], "1.10.0")
                next_result = assess(matrix(*earlier, regression, release("1.10.1")))
                self.assertEqual(next_result["candidate"], "1.10.1")

    def test_untested_reported_version_is_inconclusive_even_if_a_nearby_test_fails(self):
        data = matrix(release("1.7.0", "fail"), release("1.9.1"))
        result = assess(data, reported="1.8.0")
        self.assertEqual(result["code"], "inconclusive")
        self.assertIsNone(result["candidate"])
        self.assertIn("1.8.0", draft_reply(data, result))

    def test_passes_alone_do_not_establish_a_fix(self):
        for reported in (None, "1.8.0"):
            with self.subTest(reported=reported):
                result = assess(matrix(release("1.8.0"), release("1.9.1")), reported=reported)
                self.assertEqual(result["code"], "not_reproduced")
                self.assertIsNone(result["candidate"])
                self.assertIsNone(result["last_failure"])

    def test_unrelated_older_failure_does_not_override_a_passing_reported_release(self):
        data = matrix(release("1.7.0", "fail"), release("1.8.0"), release("1.9.1"))
        result = assess(data, reported="1.8.0")
        self.assertEqual(result["code"], "not_reproduced")
        self.assertIsNone(result["candidate"])

    def test_no_eligible_upgrade_when_only_passing_version_is_excluded(self):
        blocked_rows = [
            ("yanked", release("1.9.0", yanked=True)),
            ("python", release("1.9.1", requires=">=3.11")),
            ("python", release("1.9.1", requires=">=3.9,<3.12")),
            ("python", release("1.9.1", compatible=False)),
        ]
        for kind, row in blocked_rows:
            with self.subTest(kind=kind, version=row["version"], requires=row["requires_python"]):
                data = matrix(release("1.8.0", "partial"), row)
                result = assess(data, target_python="3.10")
                self.assertEqual(result["code"], "limited")
                self.assertIsNone(result["candidate"])
                self.assertFalse(result["versions"][-1]["eligible"])
                self.assertIn(kind, [w["kind"] for w in result["warnings"]])

    def test_target_python_filters_releases_without_changing_the_measured_runtime(self):
        data = matrix(release("1.8.0", "fail"), release("1.9.1", requires=">=3.11"))
        old = assess(data, target_python="3.10")
        new = assess(data, target_python="3.11")
        self.assertIsNone(old["candidate"])
        self.assertEqual(new["candidate"], "1.9.1")
        self.assertIn("runtime", [warning["kind"] for warning in new["warnings"]])
        self.assertIn("3.12.14", draft_reply(data, new))
        self.assertEqual(data["python"], "3.12.14")

    def test_bad_controls_or_mismatched_checks_block_upgrade_advice(self):
        for fault in (
            "failed control",
            "missing control",
            "missing symptom",
            "check drift",
            "error on symptom",
            "inconsistent summary",
            "setup failure",
        ):
            with self.subTest(fault=fault):
                latest = release("1.9.1")
                checks = latest["checks"]
                if fault == "failed control":
                    checks[-1].update(status="fail", observed="{}")
                elif fault == "missing control":
                    checks.pop()
                elif fault == "missing symptom":
                    checks.pop(0)
                elif fault == "check drift":
                    checks[0].update(expected="[]", observed="[]")
                elif fault == "error on symptom":
                    checks[0].update(status="error", observed="Unexpected exception")
                elif fault == "inconsistent summary":
                    latest["status"] = "partial"
                else:
                    latest["error"] = "Worker unavailable"
                data = matrix(release("1.8.0", "fail"), latest)
                result = assess(data)
                self.assertEqual(result["code"], "inconclusive")
                self.assertIsNone(result["candidate"])
                self.assertEqual(result["versions"][-1]["status"], "error")
                self.assertEqual(result["transitions"], [])
                self.assertIn("inconclusive", draft_reply(data, result).lower())

    def test_a_gap_after_last_failure_is_not_a_continuous_passing_history(self):
        rows = [release("1.7.0", "fail"), release("1.8.0"), release("1.9.0", "error", yanked=True)]
        for latest in (release("1.9.1"), release("1.9.1", requires=">=3.11")):
            with self.subTest(requires=latest["requires_python"]):
                data = matrix(*rows, latest)
                result = assess(data, target_python="3.10")
                self.assertEqual(result["code"], "inconclusive")
                self.assertIsNone(result["candidate"])
                self.assertNotIn("first eligible", draft_reply(data, result).lower())

    def test_duplicate_or_contradictory_observations_cannot_support_a_fix(self):
        for fault in ("duplicate", "value mismatch", "missing value", "incorrect failure"):
            with self.subTest(fault=fault):
                first, last = release("1.8.0", "fail"), release("1.9.1")
                passing = last["checks"][0]
                if fault == "duplicate":
                    last["checks"].append(dict(passing))
                elif fault == "value mismatch":
                    passing["observed"] = "TypeError"
                elif fault == "missing value":
                    passing.pop("observed")
                else:
                    first["checks"][0]["observed"] = first["checks"][0]["expected"]
                result = assess(matrix(first, last), reported="1.8.0")
                self.assertEqual(result["code"], "inconclusive")
                self.assertIsNone(result["candidate"])
                self.assertIn("error", [r["status"] for r in result["versions"]])

    def test_failed_setup_on_reported_release_prevents_a_fix_claim(self):
        data = matrix(release("1.7.0", "fail"), release("1.8.0", "error"), release("1.9.1"))
        result = assess(data, reported="1.8.0")
        self.assertEqual(result["code"], "inconclusive")
        self.assertIsNone(result["candidate"])
        self.assertEqual(result["transitions"], [], "An error breaks a chain of comparable observations.")

    def test_transition_identity_uses_ids_when_labels_and_order_are_ambiguous(self):
        first, second = release("1.7.0", "fail"), release("1.8.0", "partial")
        for row in (first, second):
            for check in row["checks"]:
                check["label"] = "Same display label"
        second["checks"].reverse()
        result = assess(matrix(second, first))
        self.assertEqual(len(result["transitions"]), 1)
        transition = result["transitions"][0]
        self.assertEqual(transition["id"], "filter-list")
        self.assertEqual((transition["before"], transition["after"]), ("1.7.0", "1.8.0"))
        self.assertEqual((transition["from_status"], transition["to_status"]), ("fail", "pass"))

    def test_malformed_or_duplicate_versions_are_rejected(self):
        for bad in ("1.8", "1.8.0rc1", "v1.8.0", "latest", "1.-2.3", 42):
            with self.subTest(version=bad), self.assertRaises(ValueError):
                assess(matrix(release(bad)))
        with self.assertRaises(ValueError):
            assess(matrix())
        with self.assertRaises(ValueError):
            assess(matrix(release("1.7.0", "fail"), release("1.7.0")))
        with self.assertRaises(ValueError):
            assess(matrix(release("1.7.0")), target_python="unknown")
        with self.assertRaises(ValueError):
            assess(matrix(release("1.7.0")), reported="7.x")

    def test_candidate_always_follows_evidence_and_survives_later_checks(self):
        # Enumerate short histories to catch unsafe interactions across branches.
        labels = ("1.7.0", "1.8.0", "1.9.0", "1.9.1")
        for statuses in itertools.product(("pass", "partial", "fail", "error"), repeat=4):
            rows = [release(v, s, yanked=v == "1.9.0") for v, s in zip(labels, statuses)]
            result = assess(matrix(*rows))
            if result["candidate"] is None:
                self.assertNotEqual(result["code"], "verified")
                continue
            with self.subTest(statuses=statuses):
                idx = labels.index(result["candidate"])
                self.assertEqual(result["code"], "verified")
                self.assertFalse(rows[idx]["yanked"])
                self.assertTrue({"partial", "fail"}.intersection(statuses[:idx]))
                self.assertTrue(all(s == "pass" for s in statuses[idx:]))


if __name__ == "__main__":
    unittest.main()
