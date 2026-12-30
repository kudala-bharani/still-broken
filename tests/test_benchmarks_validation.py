"""Integrity and denominator checks for the independently authored final study."""

from __future__ import annotations

import io
import json
import re
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from benchmarks import validation
from benchmarks.device import load_results
from benchmarks.evaluate import fingerprint
from benchmarks.replay import REFERENCE_FILES
from stillbroken.runner import catalog, preview_checks


class ValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = catalog()
        cls.rows = validation.load_validation(cls.probes)
        cls.gold = {row["text"]: row["expected"] for row in cls.rows}

    def test_frozen_inputs_and_group_sizes(self):
        self.assertEqual(
            fingerprint(self.rows), "85ae2d0f6f540f4a94fe87f7e9e1f1e43ffb27a5ed957df53da9378a85acbe7d"
        )
        self.assertEqual(
            Counter(row["expected"]["status"] for row in self.rows),
            {"ready": 20, "unsupported": 26, "clarify": 14},
        )
        supported = Counter(r["family"] for r in self.rows if r["expected"]["status"] == "ready")
        self.assertEqual(supported, {p["id"]: 2 for p in self.probes})
        self.assertEqual(sum(r["origin"] == "github" for r in self.rows), 22)

    def test_no_verbatim_training_inputs(self):
        from stillbroken.planner._examples import EXAMPLES

        def normalize(text):
            return " ".join(re.findall(r"[a-z0-9]+", text.lower()))

        examples = {normalize(t) for group in EXAMPLES.values() for t in group}
        self.assertFalse(examples & {normalize(row["text"]) for row in self.rows})

    def test_inputs_cannot_repeat_earlier_reports(self):
        from benchmarks.evaluate import load_cases

        first = load_cases(self.probes)[0]
        edited = [dict(self.rows[0], text=first["text"]), *self.rows[1:]]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            path.write_text(json.dumps(edited), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "reuses"):
                validation.load_validation(self.probes, path)

    def test_plan_precision_penalizes_wrong_arguments_and_false_proposals(self):
        valid = [r["text"] for r in self.rows if r["expected"]["status"] == "ready"]
        unsupported = next(r["text"] for r in self.rows if r["expected"]["status"] == "unsupported")
        fallback = {"status": "unsupported", "probe_id": None, "params": {}, "reported_version": None}

        def stub(text, probes, *, mode, package):
            self.assertIsNone(package)
            self.assertEqual(probes, self.probes)
            if mode == "rules":
                return fallback
            if mode == "local":
                return self.gold[text]
            if text == valid[0]:
                return dict(self.gold[text], reported_version="0.0.0")
            if text == unsupported:
                return self.gold[valid[1]]
            return self.gold[text]

        report = validation.measure(self.rows, self.probes, stub)
        group = report["splits"]["eval"]
        self.assertEqual(group["families"], 50)
        self.assertEqual(set(group["modes"]), set(validation.MODES))
        audited = group["modes"]["guard"]
        self.assertEqual(audited["supported_correct"], 20)
        self.assertEqual(audited["false_ready"], 1)
        self.assertEqual(audited["exact_plans"], 19)
        self.assertEqual(audited["plan_precision"], round(19 / 21, 6))
        self.assertEqual(audited["coverage"], 0.35)
        self.assertEqual(audited["exact_recall"], 0.95)
        self.assertEqual(audited["supported_coverage"], 1.0)
        self.assertEqual(group["modes"]["local"]["exact_plans"], 20)
        self.assertIsNone(group["modes"]["rules"]["plan_precision"])
        self.assertEqual(group["modes"]["rules"]["coverage"], 0.0)
        self.assertIsNone(group["by_challenge"]["incomplete"]["modes"]["rules"]["exact_recall"])
        self.assertEqual(group["by_origin"]["github"]["total"], 22)

    def test_unavailable_results_never_improve_metrics(self):
        def broken(*a, **k):
            raise RuntimeError("hidden error message")

        result = validation.measure(self.rows, self.probes, broken)
        for scores in result["splits"]["eval"]["modes"].values():
            self.assertEqual(scores["errors"], 60)
            self.assertEqual(scores["route_correct"], 0)
            self.assertEqual(scores["exact_plans"], 0)
        self.assertNotIn("hidden error message", json.dumps(result))
        self.assertTrue(result["selection"]["review_only"])

    def test_predeclared_release_rule(self):
        exact_threshold = {"supported_correct": 16, "exact_plans": 14, "false_ready": 2, "ready": 18}
        modes = {mode: dict(exact_threshold) for mode in validation.MODES}
        tied = validation.select_default(modes)
        self.assertEqual(tied["mode"], "guard")
        self.assertFalse(tied["review_only"])
        # A stronger standalone planner wins even if the guard passes the three counts.
        modes["local"]["exact_plans"] = 15
        self.assertEqual(validation.select_default(modes)["mode"], "local")
        modes["local"]["exact_plans"] = 14
        modes["guard"].update(false_ready=3, ready=19)
        self.assertEqual(validation.select_default(modes)["mode"], "rules")
        modes["local"].update(supported_correct=17, false_ready=1)
        self.assertEqual(validation.select_default(modes)["mode"], "local")
        modes["local"]["supported_correct"] = 15
        modes["rules"]["exact_plans"] = 13
        result = validation.select_default(modes)
        self.assertTrue(result["review_only"])
        self.assertEqual(result["mode"], "local")
        self.assertEqual(result["eligible"], [])

    def test_preview_matches_every_assertion_and_control(self):
        refs = json.loads(REFERENCE_FILES["validation"].read_text(encoding="utf-8"))
        positives = {r["id"]: r["expected"] for r in self.rows if r["expected"]["status"] == "ready"}
        self.assertEqual(positives.keys(), refs.keys())
        for key, expected in positives.items():
            checks = preview_checks(expected["probe_id"], expected["params"])
            for kind in ("symptom", "control"):
                self.assertEqual(
                    {item["id"]: item["expected"] for item in checks if item["kind"] == kind},
                    refs[key][kind + "s"],
                )
            expected_failures = {item for group in refs[key]["failures"].values() for item in group}
            self.assertEqual(expected_failures, set(refs[key]["failure_values"]))

    def test_loader_ignores_the_optional_device_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "validation-results.json"
            path.write_text('{"title": "Test"}', encoding="utf-8")
            path.with_name("device.json").write_text("malformed", encoding="utf-8")
            self.assertEqual(load_results(path), {"title": "Test"})

    def test_no_package_hint_and_errors_cannot_replace_snapshot(self):
        answer = {"status": "unsupported", "probe_id": None, "params": {}, "reported_version": None}
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(validation, "RESULTS", Path(folder) / "validation-results.json"),
            patch("stillbroken.guard.assess_plan", return_value=answer) as guard,
            patch("stillbroken.planner.plan", return_value=answer) as planner,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(validation.main(["--write"]), 0)
            self.assertEqual(guard.call_count, len(self.rows))
            self.assertEqual(planner.call_count, len(self.rows) * 2)
            for call in guard.call_args_list + planner.call_args_list:
                self.assertIsNone(call.kwargs["package"])
                self.assertIn(call.args[0], self.gold)
            before = validation.RESULTS.read_bytes()
            self.assertEqual(validation.main(["--check"]), 0)
            guard.side_effect = RuntimeError("unavailable")
            self.assertEqual(validation.main(["--write"]), 2)
            self.assertEqual(validation.RESULTS.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
