"""Cross-check the blind report study without network access or external providers."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from benchmarks import prospective, claim_study as scoring
from stillbroken import service


class StudyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.study = prospective.load_results()

    def test_registered_criteria_and_honest_denominators(self):
        data = self.study
        exp, field = data["experiment"], data["field"]
        self.assertEqual((exp["total"], exp["supported"], exp["other"]), (90, 30, 60))
        self.assertEqual(field["supported"], 0)
        self.assertIsNone(field["modes"]["claim"]["precision"])
        self.assertEqual(data["selection"]["default"], service.DEFAULT_MODE)
        self.assertEqual(
            {k for k, v in data["selection"]["criteria"].items() if not v},
            {"operation_floor", "false_ceiling"},
        )
        self.assertEqual(exp["paired"]["guard"], {"gained": 2, "lost": 0, "added": 0, "avoided": 14})
        self.assertEqual(exp["modes"]["claim"]["exact"], 23)
        self.assertEqual(exp["modes"]["claim"]["proposed"], 28)
        self.assertEqual(
            data["consequences"]["claim"], {"mismatched": 5, "upgrades": 19, "on_abstention": 5}
        )
        self.assertEqual(data["consequences"]["guard"]["mismatched"], 16)

    def test_guardrails_are_conjunctive(self):
        exp, field = copy.deepcopy(self.study["experiment"]), copy.deepcopy(self.study["field"])
        candidate = exp["modes"]["claim"]
        candidate.update(operations=24, exact=23, proposed=27, false=3)
        self.assertEqual(scoring.select(exp, field)["default"], "claim")
        for key, value in (("operations", 23), ("exact", 20), ("false", 4), ("proposed", 0)):
            with patch.dict(candidate, {key: value}):
                self.assertEqual(scoring.select(exp, field)["default"], "local")
        field["modes"]["claim"]["false"] = 1
        self.assertEqual(scoring.select(exp, field)["default"], "local")

    def test_deleting_or_altering_any_public_outcome_breaks_integrity(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "edited.json"
            data = json.loads(prospective.ARCHIVE.read_bytes())
            data["public"][0]["results"]["claim"]["status"] = "error"
            target.write_text(json.dumps(data), encoding="utf-8")
            with (
                patch.object(prospective, "ARCHIVE", target),
                self.assertRaisesRegex(ValueError, "changed"),
            ):
                prospective.load_results()

    def test_release_packets_deduplicate_across_planners(self):
        data = self.study
        plans, links = scoring.requests(data["cases"])
        self.assertEqual(len(plans), 52)
        self.assertEqual(data["release_rows"], 266)
        self.assertEqual(len(plans), len(data["records"]))
        for p in plans:
            self.assertEqual(set(p), {"probe_id", "params", "reported", "target_python", "versions"})
        self.assertEqual(data["consequences"], scoring.consequences(data["cases"], links, data["records"]))
        for case, link in zip(data["cases"], links, strict=True):
            for method, p in case["results"].items():
                self.assertEqual(p["plan"], link.get(method))
                if p["status"] != "ready":
                    self.assertIsNone(p["plan"])

    def test_one_ablation_difference_and_strict_types(self):
        diff = [r["id"] for r in self.study["cases"] if r["results"]["claim"] != r["results"]["ablation"]]
        self.assertEqual(diff, ["b044"])
        p = {
            "status": "ready",
            "probe_id": "click-typed-flag",
            "reported_version": None,
            "params": {"typed": True},
        }
        self.assertEqual(scoring.outcome(p, p | {"params": {"typed": 1}}, field=False), "inputs")
        self.assertEqual(scoring.outcome(p, p | {"reported_version": "8.2.0"}, field=False), "version")

    def test_field_export_is_source_free(self):
        self.assertEqual(len(self.study["public"]), 90)
        for r in self.study["public"]:
            self.assertFalse(set(r) & {"text", "body", "actor", "title", "author", "params"})
            for p in r["results"].values():
                self.assertEqual(set(p), {"probe_id", "status"})

    def test_secondary_planner_is_advisory_without_a_second_provider(self):
        for key, status, other in (
            ("b044", "ready", "clarify"),
            ("b064", "unsupported", "ready"),
            # The product preflight now checks the default against the literal
            # 'draft' before allowing the user to run the original proposal.
            ("b035", "clarify", "ready"),
        ):
            case = next(r for r in self.study["cases"] if r["id"] == key)
            req = {"report": {"body": case["text"]}}
            with patch.object(
                service.review, "device_plan", side_effect=AssertionError("device invocation")
            ):
                first = service.analyze(req)
                revised = service.analyze(req | {"review_fit": True})
                self.assertEqual(first["status"], status)
                self.assertEqual(revised["fit_review"]["status"], other)
                self.assertEqual(revised["fit_review"]["mode"], "claim")
                self.assertNotIn("fit_review", first)
                self.assertEqual([first[k] for k in scoring.KEYS], [revised[k] for k in scoring.KEYS])
                direct = service.analyze(req | {"mode": "claim", "review_fit": True})
                self.assertNotIn("fit_review", direct)
                self.assertEqual(
                    [direct[k] for k in scoring.KEYS], [revised["fit_review"][k] for k in scoring.KEYS]
                )
