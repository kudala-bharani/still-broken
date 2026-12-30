"""Check failing-release attribution and what an assertion can observe."""

import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from stillbroken import service

HERE = Path(__file__).resolve().parents[1]
PAIRS = {p["id"]: p for p in json.loads((HERE / "benchmarks/workflow-pairs.json").read_bytes())}
LOCAL = ("local", "rules", "guard", "claim")


def inspect(body, mode="local", **report):
    return service.analyze({"report": {"body": body, **report}, "mode": mode, "review_fit": True})


class SixMismatches(TestCase):
    def setUp(self):
        self.enterContext(patch.object(service.review, "available", return_value=False))
        self.enterContext(patch.object(service.runner, "run_matrix", side_effect=AssertionError))

    def test_release_competition_has_no_implicit_winner(self):
        for name in ("p01", "p16", "p25"):
            body = PAIRS[name]["ambiguous"]
            for mode in LOCAL:
                with self.subTest(name=name, mode=mode):
                    result = inspect(body, mode)
                    self.assertNotEqual(result["status"], "ready")
                    self.assertNotIn("fit_review", result)
                    if mode == "local":
                        self.assertEqual(result["status"], "clarify")
                        self.assertIsNone(result["reported_version"])
                        self.assertIsNone(result["reported_version_source"])
                        self.assertIn("version", result["question"])
                        self.assertIn(result["evidence"][0], body)

    def test_release_identified_with_verb_the_original_parser_missed(self):
        body = PAIRS["p16"]["clear"]
        for mode in LOCAL:
            with self.subTest(mode=mode):
                result = inspect(body, mode)
                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["reported_version"], "8.2.0")
                self.assertEqual(result["params"], {"exit_code": 4})
                self.assertIn(result["reported_version_source"], body)
                self.assertIn("8.2.0", result["reported_version_source"])
                self.assertNotIn("fit_review", result)

    def test_distinguish_missing_text_from_missing_format_and_source_from_call_count(self):
        for name, token in (("p18", "whitespace"), ("p21", "how many")):
            for mode in LOCAL:
                with self.subTest(name=name, mode=mode):
                    report = PAIRS[name]["ambiguous"]
                    result = inspect(report, mode)
                    self.assertNotEqual(result["status"], "ready")
                    self.assertNotIn("fit_review", result)
                    if mode == "local":
                        self.assertIn(token, result["explanation"].lower())
                        self.assertIn(result["evidence"][0], report)
                        self.assertTrue(result["question"].endswith("?"))
                        self.assertEqual(result["params"], {})
                        self.assertIsNone(result["probe_id"])
            clear = inspect(PAIRS[name]["clear"])
            self.assertEqual(clear["status"], "ready")
            self.assertNotIn("fit_review", clear)

    def test_an_optimistic_second_opinion_still_reports_the_specific_gap(self):
        labels = json.loads((HERE / "benchmarks/workflow-expected.json").read_bytes())
        for name in ("p01", "p16", "p18", "p21", "p25"):
            p = PAIRS[name]
            with (
                self.subTest(name=name),
                patch.object(service.review, "scope_review", return_value={"verdict": "covered"}),
            ):
                check = service.cross_check(
                    {
                        "report": {"body": p["ambiguous"]},
                        "probe_id": p["probe_id"],
                        "params": labels[name]["params"],
                    }
                )
                self.assertEqual(check["verdict"], "gap")
                self.assertIn(check["excerpt"], p["ambiguous"])
                self.assertIn("?", check["question"])

    def test_a_bad_external_or_native_pick_cannot_suppress_local_evidence_checks(self):
        for mode, route in (("device", "review.device_plan"), ("llm", "plan")):
            for name in ("p01", "p18", "p21"):
                body = PAIRS[name]["ambiguous"]
                raw = inspect(PAIRS[name]["clear"])
                with (
                    self.subTest(name=name, mode=mode),
                    patch.object(
                        service, "modes", return_value={"modes": [{"id": mode, "available": True}]}
                    ),
                    patch("stillbroken.service." + route, return_value={**raw, "mode": mode}),
                ):
                    out = service.analyze(
                        {
                            "report": {"body": body},
                            "mode": mode,
                            "provider_consent": True,
                            "review_fit": True,
                        }
                    )
                    self.assertNotEqual(out["status"], "ready")
                    self.assertNotIn("fit_review", out)


class MeasurementLimits(TestCase):
    def test_alternative_phrasings_of_a_property_not_asserted(self):
        from stillbroken.report_fit import review_gap

        for probe, complaints in {
            "click-exit-stderr": [
                r"The bytes are `b'test'`. Expected `b'test\n'`.",
                "The trailing spaces are trimmed.",
                "The line endings were normalized from CRLF to LF.",
                "The content is present. Only indentation changed.",
                "result.output.endswith(chr(10)) used to pass.",
                "The error message gets an extra blank line.",
            ],
            "click-parameter-source": [
                "My custom converter is called twice for one value.",
                "Is there a second invocation after the command has already run?",
                "I get duplicate convert calls for --port.",
                "Inside convert I record ctx.get_parameter_source. I checked convert.call_count == 1.",
                "It sees COMMANDLINE but it gets invoked three times.",
                "I expected one conversion. Why does the conversion happen again?",
            ],
            "jsonpath-full-path": [
                "Building the dictionary succeeds. A fresh parse cannot retrieve the keys.",
                "I get a KeyError with a separately reconstructed full_path.",
            ],
            "jsonpath-nonmapping": [
                "The output looks fine, but result is not data.",
                "I need to preserve object identity across this update.",
            ],
            "pydash-range-index": ["The index is correct, but latency is much worse."],
        }.items():
            for text in complaints:
                with self.subTest(probe=probe, text=text):
                    gap = review_gap(text, probe)
                    self.assertIsNotNone(gap)
                    self.assertIn(gap.excerpt, text)

    def test_controls_and_expected_string_literals_are_not_failures(self):
        from stillbroken.report_fit import review_gap

        for probe, controls in {
            "click-exit-stderr": [
                r"Expected 'problem\n' but result.output is empty.",
                "The entire message is missing, including the newline.",
                "I don't care about whitespace. I see no text.",
                "This is not about line endings. The text is missing.",
                "The trailing newline is preserved. The text itself is gone.",
            ],
            "click-parameter-source": [
                "I ran the command twice and the source was always None.",
                "Both calls see the wrong source.",
                "The converter runs once as expected and returns None.",
                "The source is missing. This isn't about how many invocations.",
                "I call get_parameter_source once per invocation and always see None.",
            ],
            "jsonpath-nonmapping": ["Object identity is fine. The returned contents are different."],
            "jsonpath-full-path": ["I do not care about a second parse. The keys fail to hash."],
        }.items():
            for text in controls:
                with self.subTest(probe=probe, text=text):
                    self.assertIsNone(review_gap(text, probe))

    def test_linked_report_is_not_the_primary_environment_or_requested_behavior(self):
        primary = PAIRS["p18"]["clear"]
        unrelated = PAIRS["p18"]["ambiguous"].replace("8.2.0", "8.1.8")
        result = inspect(
            primary, linked=[{"url": "https://github.com/pallets/click/issues/9", "body": unrelated}]
        )
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["reported_version"], "8.2.0")
        reverse = inspect(
            unrelated, linked=[{"url": "https://github.com/pallets/click/issues/9", "body": primary}]
        )
        self.assertNotEqual(reverse["status"], "ready")
        self.assertNotIn("fit_review", reverse)
