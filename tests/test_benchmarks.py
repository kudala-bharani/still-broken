"""Benchmark integrity tests. No provider, network access or wheel cache required."""

from __future__ import annotations

import copy
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from benchmarks import device, history, run
from benchmarks.evaluate import (
    HOLDOUT,
    HOLDOUT_SPLITS,
    evaluate,
    fingerprint,
    load_cases,
    score,
    validate_cases,
    validate_holdout,
)
from benchmarks.replay import REFERENCE_FILES, REFERENCES, compare_release, replay
from benchmarks.timings import distribution, measure
from stillbroken.runner import catalog, preview_checks

ABSTAIN = {"status": "unsupported", "probe_id": None, "params": {}, "reported_version": None}
READY = {
    "status": "ready",
    "probe_id": "click-typed-flag",
    "params": {"name": "audit", "typed": True},
    "reported_version": "8.2.0",
}


class DatasetTests(unittest.TestCase):
    def setUp(self):
        self.catalog = catalog()
        self.rows = load_cases(self.catalog)

    def test_primary_families_and_variants(self):
        primary = [r for r in self.rows if r["split"] == "eval"]
        development = [r for r in self.rows if r["split"] == "dev"]
        self.assertEqual(len(primary), len({r["family"] for r in primary}))
        self.assertGreaterEqual(sum(r["origin"] == "github" for r in primary), 30)
        self.assertFalse({r["family"] for r in primary} & {r["family"] for r in development})
        self.assertEqual({"ready", "clarify", "unsupported"}, {r["expected"]["status"] for r in primary})
        for tag in ("parameters", "paraphrase"):
            grouped = {r["expected"]["probe_id"] for r in self.rows if r["challenge"] == tag}
            self.assertEqual(grouped, {p["id"] for p in self.catalog})

    def test_no_verbatim_training_reports(self):
        from stillbroken.planner._examples import EXAMPLES

        def normalize(text):
            return " ".join(re.findall(r"[a-z0-9]+", text.lower()))

        training = {normalize(text) for examples in EXAMPLES.values() for text in examples}
        self.assertFalse(
            training & {normalize(row["text"]) for row in self.rows + load_cases(self.catalog, HOLDOUT)}
        )

    def test_duplicate_source_or_prompt_is_rejected(self):
        real = [row for row in self.rows if row["origin"] == "github" and row["package"] == "click"]
        for key in ("text", "url", "family"):
            altered = dict(real[1], **{key: real[0][key]})
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_cases([real[0], altered], self.catalog)

    def test_orphan_variant_and_invented_provenance_are_rejected(self):
        variant = next(row for row in self.rows if row["split"] == "variants")
        with self.assertRaises(ValueError):
            validate_cases([variant], self.catalog)
        synthetic = next(
            row for row in self.rows if row["origin"] == "synthetic" and row["split"] == "eval"
        )
        bad = dict(synthetic, url="https://github.com/example/example/issues/1")
        with self.assertRaises(ValueError):
            validate_cases([bad], self.catalog)

    def test_label_must_match_package_and_full_schema(self):
        positive = next(row for row in self.rows if row["expected"]["status"] == "ready")
        altered = copy.deepcopy(positive)
        altered["expected"]["params"] = {}
        with self.assertRaises(ValueError):
            validate_cases([altered], self.catalog)
        other_package = next(p["package"] for p in self.catalog if p["package"] != positive["package"])
        altered = dict(positive, package=other_package, origin="synthetic", url=None, opened=None)
        with self.assertRaises(ValueError):
            validate_cases([altered], self.catalog)

    def test_equal_data_has_same_fingerprint(self):
        self.assertEqual(fingerprint({"x": 1, "y": 2}), fingerprint({"y": 2, "x": 1}))
        self.assertNotEqual(fingerprint({"x": 1}), fingerprint({"x": 2}))

    def test_reference_obligations_still_match_previews(self):
        for key, cases in (("original", self.rows), ("holdout", load_cases(self.catalog, HOLDOUT))):
            with self.subTest(dataset=key):
                self._compare_previews(REFERENCE_FILES[key], cases)

    def _compare_previews(self, path, cases):
        refs = json.loads(path.read_text(encoding="utf-8"))
        probes = {p["id"]: p for p in self.catalog}
        supported = {
            row["id"]: row["expected"]
            for row in cases
            if row["split"] != "variants" and row["expected"]["status"] == "ready"
        }
        self.assertEqual(supported.keys(), refs.keys())
        for key, decision in supported.items():
            ref = refs[key]
            self.assertEqual(probes[decision["probe_id"]]["releases"], ref["versions"])
            checks = preview_checks(decision["probe_id"], decision["params"])
            for kind in ("symptom", "control"):
                self.assertEqual(
                    {c["id"]: c["expected"] for c in checks if c["kind"] == kind},
                    ref[kind + "s"],
                )
            for version, failed in ref["failures"].items():
                self.assertIn(version, ref["versions"])
                self.assertLessEqual(set(failed), set(ref["symptoms"]))
            all_failures = {item for group in ref["failures"].values() for item in group}
            self.assertEqual(set(ref["failure_values"]), all_failures)
            for item, value in ref["failure_values"].items():
                self.assertNotEqual(ref["symptoms"][item], value)
            if ref["candidate"]:
                self.assertNotIn(ref["candidate"], ref["yanked"])
                self.assertNotIn(ref["candidate"], ref["failures"])


class ScoringTests(unittest.TestCase):
    def test_route_is_not_exact_parameters(self):
        outcome = score(READY, dict(READY, params={"typed": False, "name": "audit"}))
        self.assertTrue(outcome["route_correct"])
        self.assertFalse(outcome["params_correct"])
        self.assertTrue(outcome["version_correct"])
        self.assertFalse(outcome["strict_correct"])

    def test_wrong_version_and_defaults(self):
        partial = dict(READY, params={"name": "audit"})
        self.assertTrue(score(READY, partial)["strict_correct"])
        outcome = score(READY, dict(partial, reported_version="3.12.4"))
        self.assertTrue(outcome["params_correct"])
        self.assertFalse(outcome["version_correct"])
        self.assertFalse(outcome["strict_correct"])

    def test_distinguishes_non_execution_from_precise_disposition(self):
        result = score(ABSTAIN, dict(ABSTAIN, status="clarify"))
        self.assertTrue(result["route_correct"])
        self.assertFalse(result["strict_correct"])
        self.assertIsNone(result["params_correct"])
        self.assertIsNone(result["version_correct"])
        self.assertFalse(score(ABSTAIN, READY)["route_correct"])

    def test_errors_never_earn_credit_or_publish_raw_messages(self):
        rows = load_cases(catalog())

        def broken(*args, **kwargs):
            raise RuntimeError("private diagnostics")

        for mock in (
            broken,
            lambda *a, **k: {"status": "unsupported"},
            lambda *a, **k: dict(ABSTAIN, error_code="offline"),
        ):
            result = evaluate(rows, catalog(), mock, modes=("test",), splits=("eval",))
            primary = result["splits"]["eval"]
            counts = primary["modes"]["test"]
            self.assertEqual(counts["errors"], primary["total"])
            self.assertEqual(counts["route_correct"], 0)
            self.assertEqual(counts["strict_correct"], 0)
            self.assertNotIn("private diagnostics", json.dumps(result))

    def test_always_abstaining_is_half_balanced_accuracy(self):
        rows = load_cases(catalog())

        def abstain(text, probes, **kwargs):
            self.assertEqual(kwargs, {"mode": "test", "package": None})
            self.assertIn(text, {r["text"] for r in rows})
            self.assertEqual(probes, catalog())
            probes.clear()
            return ABSTAIN

        report = evaluate(rows, catalog(), abstain, modes=("test",))
        primary = report["splits"]["eval"]
        counts = primary["modes"]["test"]
        self.assertEqual(counts["route_correct"], primary["should_abstain"])
        self.assertEqual(counts["errors"], 0)
        self.assertEqual(counts["balanced_accuracy"], 0.5)
        self.assertIsNone(counts["ready_precision"])
        self.assertIsNone(report["splits"]["dev"]["modes"]["test"]["balanced_accuracy"])

    def test_a_failed_control_cannot_go_missing(self):
        baseline = {
            "version": "1.0.0",
            "status": "fail",
            "error": None,
            "yanked": False,
            "checks": [
                {"id": "x", "kind": "symptom", "status": "fail", "expected": "a", "observed": "b"},
                {"id": "y", "kind": "control", "status": "pass", "expected": "b", "observed": "b"},
            ],
        }
        ref = {
            "symptoms": {"x": "a"},
            "controls": {"y": "b"},
            "failures": {"1.0.0": ["x"]},
            "failure_values": {"x": "b"},
            "yanked": [],
        }
        self.assertFalse(compare_release(baseline, ref))
        # A different failure is a regression, even with the same red/green status.
        altered = copy.deepcopy(baseline)
        altered["checks"][0]["observed"] = "c"
        self.assertTrue(compare_release(altered, ref))
        altered = copy.deepcopy(baseline)
        altered["checks"][1]["status"] = "fail"
        self.assertTrue(compare_release(altered, ref))
        altered["checks"].pop()
        self.assertTrue(compare_release(altered, ref))
        self.assertTrue(compare_release(dict(baseline, yanked=True), ref))


class HoldoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = catalog()
        cls.rows = load_cases(cls.probes, HOLDOUT)
        cls.initial = load_cases(cls.probes)

    def test_source_balance_and_prior_family_links(self):
        primary = [row for row in self.rows if row["split"] == "eval"]
        self.assertEqual(len(primary), 40)
        self.assertEqual(sum(r["origin"] == "github" for r in primary), 22)
        self.assertEqual(sum(r["expected"]["status"] == "clarify" for r in primary), 10)
        supported = [r for r in primary if r["expected"]["status"] == "ready"]
        self.assertEqual({r["expected"]["probe_id"] for r in supported}, {p["id"] for p in self.probes})
        self.assertTrue(all(r["overlap"] for r in supported))

    def test_reject_overlap_and_broken_pairs(self):
        prior = next(row for row in self.initial if row["url"])
        pair = next(i for i, row in enumerate(self.rows) if row["pair"])
        for key, value in (
            ("id", prior["id"]),
            ("url", prior["url"]),
            ("text", prior["text"]),
            ("pair", None),
            ("overlap", "invented"),
        ):
            rows = self.rows.copy()
            rows[pair] = dict(rows[pair], **{key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_holdout(rows, self.initial)

    def test_pair_requires_both_routes_and_both_strict_matches(self):
        gold = {r["text"]: r["expected"] for r in self.rows}
        report = evaluate(self.rows, self.probes, lambda t, *a, **k: gold[t], splits=HOLDOUT_SPLITS)
        pairs = report["splits"]["variants"]["pairs"]
        self.assertEqual(pairs["total"], 10)
        self.assertEqual(pairs["modes"]["local"], {"route_correct": 10, "strict_correct": 10})
        raw = evaluate(
            self.rows, self.probes, lambda *a, **k: ABSTAIN, modes=("device",), splits=HOLDOUT_SPLITS
        )
        raw["device_meta"] = device.device_metadata()
        combined = device.merge(report, device.compact(raw))
        self.assertEqual(tuple(combined["splits"]), HOLDOUT_SPLITS)
        variants = combined["splits"]["variants"]
        self.assertEqual(variants["modes"]["device"]["route_correct"], 10)
        self.assertEqual(variants["pairs"]["modes"]["device"]["route_correct"], 0)

    def test_holdout_command_and_archiving(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("stillbroken.planner.plan", return_value=ABSTAIN),
            patch("stillbroken.planner.planner_info", return_value={"local": {"version": "test"}}),
            patch("stillbroken.review.available", return_value=True),
            patch("stillbroken.review.device_plan", return_value=ABSTAIN),
            patch.object(run, "RESULTS", Path(folder) / "results.json"),
            patch.object(device, "OFFLINE", Path(folder) / "results.json"),
            patch.object(device, "SNAPSHOT", Path(folder) / "device.json"),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            args = ["--dataset", "holdout"]
            with self.assertRaises(SystemExit):
                run.main(args + ["--split", "dev"])
            self.assertEqual(run.main(args + ["--write"]), 0)
            self.assertEqual(run.main(args + ["--check"]), 0)
            raw = str(Path(folder) / "raw.json")
            self.assertEqual(run.main(args + ["--include-device", "--output", raw]), 0)
            self.assertEqual(device.main(args + [raw]), 0)
            self.assertEqual(device.main(args + ["--check"]), 0)
            combined = device.load_results(Path(folder) / "holdout-results.json")
            self.assertEqual(len(combined["cases"]), 60)
            self.assertIn("device_info", combined)
            self.assertFalse(run.RESULTS.exists())


class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        probes = catalog()
        rows = load_cases(probes)
        cls.offline = evaluate(rows, probes, lambda *a, **k: ABSTAIN)
        cls.raw = evaluate(rows, probes, lambda *a, **k: ABSTAIN, modes=("device",))
        cls.raw["device_meta"] = device.device_metadata()

    def test_archive_preserves_uncounted_errors_and_recomputes_scores(self):
        raw = copy.deepcopy(self.raw)
        first = raw["cases"][0]["results"]["device"]
        first.update(status="error", route_correct=True, strict_correct=True)
        snapshot = device.compact(raw)
        row = snapshot["outcomes"][raw["cases"][0]["id"]]
        self.assertEqual(set(row), {"status", "probe_id", "params", "reported_version"})
        result = device.merge(self.offline, snapshot)
        combined = result["cases"][0]["results"]["device"]
        self.assertFalse(combined["route_correct"])
        self.assertFalse(combined["strict_correct"])
        self.assertEqual(result["splits"]["eval"]["modes"]["device"]["errors"], 1)
        self.assertNotIn("device", self.offline["cases"][0]["results"])
        self.assertIn("device", result["splits"]["dev"]["by_challenge"]["supported"]["modes"])

    def test_smaller_or_altered_sets_cannot_enter_the_ui(self):
        partial = copy.deepcopy(self.raw)
        partial["splits"].pop("dev")
        with self.assertRaises(ValueError):
            device.compact(partial)
        tampered = copy.deepcopy(self.raw)
        tampered["cases"][0]["text"] = "changed"
        with self.assertRaises(ValueError):
            device.compact(tampered)
        snapshot = device.compact(self.raw)
        with self.assertRaises(ValueError):
            device.merge(self.offline, dict(snapshot, catalog_sha256="changed"))
        with self.assertRaises(ValueError):
            device.merge(self.offline, dict(snapshot, local_model={"version": "stale"}))
        snapshot["outcomes"].popitem()
        with self.assertRaises(ValueError):
            device.merge(self.offline, snapshot)

    def test_optional_file_is_validated_and_can_be_absent(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "results.json"
            path.write_text(json.dumps(self.offline), encoding="utf-8")
            self.assertEqual(device.load_results(path), self.offline)
            snapshot_path = path.with_name("device.json")
            snapshot_path.write_text("{", encoding="utf-8")
            bad = device.load_results(path)
            self.assertIn("device_warning", bad)
            self.assertEqual(bad["splits"], self.offline["splits"])
            snapshot_path.write_text(json.dumps(device.compact(self.raw)), encoding="utf-8")
            self.assertIn("device_info", device.load_results(path))

    def test_archive_recomputes_scores_and_detects_tampering(self):
        initial = history.load_archive()
        self.assertEqual(initial["local_model"]["version"], "pa-tfidf-1")
        self.assertEqual(set(initial["splits"]["eval"]["modes"]), {"local", "rules", "device"})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "v1.json"
            for field in ("decisions_sha256", "dataset_sha256", "counts"):
                saved = json.loads(history.ARCHIVE.read_text(encoding="utf-8"))
                saved[field] = "invalid"
                path.write_text(json.dumps(saved), encoding="utf-8")
                with self.subTest(field=field), self.assertRaises(ValueError):
                    history.load_archive(path)

    def test_first_source_is_identical_across_archived_studies(self):
        initial = history.load_archive()
        holdout = history.load_archive(dataset="holdout")
        self.assertEqual(initial["source_sha256"], holdout["source_sha256"])
        self.assertEqual(initial["local_model"], holdout["local_model"])
        self.assertEqual(set(holdout["splits"]["eval"]["modes"]), {"local", "rules"})
        self.assertEqual(holdout["splits"]["variants"]["pairs"]["total"], 10)
        with self.assertRaisesRegex(ValueError, "matching cases"):
            history.compare(initial, holdout)

    def test_paired_counts_preserve_both_gain_and_loss(self):
        current = copy.deepcopy(self.offline)
        original = self.offline["cases"]
        yes = next(
            r for r in current["cases"] if r["split"] == "eval" and r["expected"]["status"] == "ready"
        )
        no = next(
            r for r in current["cases"] if r["split"] == "eval" and r["expected"]["status"] == "unsupported"
        )
        yes["results"]["local"] = score(yes["expected"], yes["expected"])
        no["results"]["local"] = score(no["expected"], READY)
        counts = history.compare(self.offline, current)["eval"]["local"]["route_correct"]
        self.assertEqual(counts["gained"], [yes["id"]])
        self.assertEqual(counts["lost"], [no["id"]])
        total = sum(r["split"] == "eval" for r in original)
        self.assertEqual(counts["both_correct"] + counts["both_wrong"], total - 2)
        current["cases"][0]["text"] = "changed input"
        with self.assertRaises(ValueError):
            history.compare(self.offline, current)

    def test_device_replay_rejects_unrelated_snapshot_before_running(self):
        rows = load_cases(catalog(), HOLDOUT)
        refs = json.loads(REFERENCE_FILES["holdout"].read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "matching benchmark"):
            replay(
                rows,
                refs,
                run=lambda *args: self.fail("Should have stopped"),
                recorded_device=history.load_archive(),
            )


class OptionalModeTests(unittest.TestCase):
    def test_reference_files_are_not_custom_outputs(self):
        for name in (
            "cases.json",
            "references.json",
            "results.json",
            "device.json",
            "holdout.json",
            "holdout-references.json",
            "holdout-results.json",
            "holdout-device.json",
            "archive/v1.json",
            "validation.json",
            "validation-results.json",
            "validation-references.json",
            "claim-results.json",
            "context-audit.json",
            "TRANSFER-FREEZE.JSON",
            "location-results.json",
            "../stillbroken/test-index.json",
            "../scripts/contents.txt",
        ):
            path = REFERENCES.parent / name
            with self.subTest(name=name), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                run.main(["--output", str(path)])

    def test_timings_are_separate_from_scores(self):
        stats = distribution([i * 1_000_000 for i in range(1, 21)])
        self.assertEqual(stats, {"calls": 20, "median_ms": 10.5, "p95_ms": 19.0})
        with patch("benchmarks.timings.plan", return_value=ABSTAIN) as planner:
            result = measure(2, False)
        expected = 2 * result["reports"]
        self.assertEqual(result["warm_plans"]["local"]["calls"], expected)
        self.assertEqual(planner.call_count, 2 * (expected + 1))
        self.assertNotIn("release_matrices", result)

    def test_optional_models_are_never_used_for_the_reference(self):
        for flag in ("--include-device", "--include-llm"):
            with self.subTest(flag=flag), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                run.main([flag, "--write"])

    def test_device_and_remote_scoring_use_identical_prompts(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch(
                "stillbroken.planner.planner_info",
                return_value={"modes": [{"id": "llm", "available": True}], "local": {}},
            ),
            patch("stillbroken.planner.plan", return_value=ABSTAIN) as planner,
            patch("stillbroken.review.available", return_value=True),
            patch("stillbroken.review.device_plan", return_value=ABSTAIN) as device,
            redirect_stdout(io.StringIO()),
        ):
            path = Path(directory) / "scores.json"
            code = run.main(["--include-llm", "--include-device", "--split", "dev", "--output", str(path)])
            self.assertEqual(code, 0)
            result = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(set(result["splits"]), {"dev"})
            self.assertEqual(set(result["splits"]["dev"]["modes"]), {"local", "rules", "llm", "device"})
            self.assertEqual(
                [c.args[0] for c in planner.call_args_list if c.kwargs["mode"] == "llm"],
                [c.args[0] for c in device.call_args_list],
            )
