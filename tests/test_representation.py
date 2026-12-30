"""Offline checks for the post-hoc table presentation and paired comparison."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import Mock, patch

from benchmarks import decision_study as study, representation


class RepresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.primary = study.load_results()
        cls.rows, _ = study.inputs()
        cls.probes = {p["id"]: p for p in study.catalog()}

    def test_table_preserves_each_input_release_and_observed_value(self):
        for row in self.rows:
            if row["id"] not in self.primary["cases"]:
                continue
            with self.subTest(case=row["id"]):
                case = self.primary["cases"][row["id"]]
                observations = case["observations"]
                requests, _ = study.prepare(
                    row, self.probes[case["probe_id"]], observations, self.primary["device_meta"]["python"]
                )
                table = representation.render(requests["report"], observations)
                self.assertEqual(table["choices"], requests["evidence"]["choices"])
                prompt = table["prompt"]
                common = json.loads(requests["report"]["prompt"])
                self.assertIn(json.dumps(common["report"], ensure_ascii=False), prompt)
                self.assertIn(f"Reported version {json.dumps(common['reported_version'])}", prompt)
                for field in ("package", "description", "approved_test", "target_python"):
                    self.assertIn(common[field], prompt)
                for key, value in common["inputs"].items():
                    self.assertIn(f"{key}={json.dumps(value)}", prompt)
                for check in common["assertions"]:
                    self.assertIn(
                        f"{check['id']} | {check['kind']} | {check['label']} | "
                        f"{json.dumps(check['expected'])}",
                        prompt,
                    )
                for release in common["releases"]:
                    version = release["version"]
                    line = next(line for line in prompt.splitlines() if line.startswith(version + " | "))
                    cells = line.split(" | ")
                    self.assertEqual(
                        cells[1:4],
                        [json.dumps(release[k]) for k in ("requires_python", "withdrawn", "eligible")],
                    )
                    actual = observations[version]
                    self.assertEqual(cells[4], actual["status"])
                    for i, check in enumerate(common["assertions"], 5):
                        status, observed = actual["checks"][check["id"]]
                        self.assertEqual(cells[i], f"{status} {json.dumps(observed)}")

    def test_errors_are_not_dropped_or_retried(self):
        fail = Mock(return_value={"error": "timeout"})
        result = representation.compare(self.primary, self.rows, predict=fail)
        self.assertEqual(fail.call_count, self.primary["total"])
        self.assertEqual(result["summary"]["errors"], self.primary["total"])
        self.assertEqual(result["summary"]["exact"], 0)
        self.assertEqual(result["paired"]["json_only"], self.primary["modes"]["evidence"]["exact"])
        self.assertEqual(sum(result["paired"].values()), self.primary["total"])

    def test_archive_is_reproducible_offline_and_rejects_changed_scores(self):
        saved = study.read(representation.SNAPSHOT)
        offline = Mock(side_effect=AssertionError("Never invoke a model when rescoring."))
        result = representation.compare(self.primary, self.rows, saved=saved, predict=offline)
        self.assertEqual(result, saved)
        self.assertTrue(result["post_hoc"])
        self.assertEqual(result["helper_sha256"], self.primary["helper_sha256"])
        self.assertEqual(set(result["results"]), set(self.primary["cases"]))
        self.assertEqual(
            result["summary"]["exact"], result["paired"]["both_correct"] + result["paired"]["table_only"]
        )
        with (
            redirect_stdout(StringIO()),
            redirect_stderr(StringIO()),
            patch.object(study, "invoke", offline),
        ):
            self.assertEqual(representation.main(["--check"]), 0)
            with self.assertRaises(SystemExit):
                representation.main(["--record"])
            saved["summary"]["exact"] += 1
            real_read = study.read

            def altered(path):
                return saved if path == representation.SNAPSHOT else real_read(path)

            with patch.object(study, "read", side_effect=altered):
                with self.assertRaises(SystemExit):
                    representation.main(["--check"])
        offline.assert_not_called()


if __name__ == "__main__":
    unittest.main()
