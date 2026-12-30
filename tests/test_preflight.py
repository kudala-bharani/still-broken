"""Regression tests for the live interface, separate from frozen planner scores."""

from contextlib import redirect_stdout
from io import StringIO
import json
import sys
from unittest import TestCase
from unittest.mock import patch

from stillbroken import __main__ as cli, preflight, service
from stillbroken.examples import EXAMPLES
from stillbroken.planner import plan
from stillbroken.runner import catalog


MISMATCH = "jsonpath-ng 1.7.0 parse('x').update(['y'], 2) raises TypeError on a list."
MODES = ("local", "rules", "guard", "claim")


class PreflightTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(service.review, "available", return_value=False))
        self.enterContext(patch.object(service.runner, "run_matrix", side_effect=AssertionError))

    def assertHeld(self, result, body):
        self.assertEqual(result["status"], "clarify")
        self.assertIsNone(result["probe_id"])
        self.assertEqual(result["params"], {})
        self.assertEqual(result["parameter_sources"], {})
        self.assertEqual(result["defaults_used"], [])
        self.assertIn("field name", result["explanation"])
        self.assertIn("field name", result["question"])
        self.assertTrue(result["evidence"][0])
        self.assertIn(result["evidence"][0], body)
        self.assertNotIn("fit_review", result)
        if result["mode"] == "claim":
            self.assertEqual(result["claim"]["finding"], "Different input")
            self.assertEqual(result["claim"]["question"], result["question"])

    def test_ui_holds_updates_and_filters_across_offline_planners(self):
        for mode in MODES:
            for body in (
                MISMATCH,
                """jsonpath-ng parse('x').filter(lambda item: True, ["y"]) raises TypeError on a list.""",
                """jsonpath-ng parse("x").update('xx', 2) raises TypeError on a string.""",
                """jsonpath-ng parse("x").filter(lambda v: True, 'X') raises TypeError on a string.""",
            ):
                with self.subTest(mode=mode, body=body):
                    result = service.analyze({"report": {"body": body}, "mode": mode, "review_fit": True})
                    self.assertHeld(result, body)
                    self.assertEqual(result["mode"], mode)
                    if body == MISMATCH:
                        self.assertEqual(result["reported_version"], "1.7.0")

    def test_cli_checks_without_requesting_a_second_opinion(self):
        out = StringIO()
        with (
            patch.object(sys, "argv", ["stillbroken", "plan", "--mode", "claim"]),
            patch.object(sys, "stdin", StringIO(MISMATCH)),
            redirect_stdout(out),
        ):
            self.assertEqual(cli.main(), 0)
        self.assertHeld(json.loads(out.getvalue()), MISMATCH)

    def test_native_and_provider_selections_pass_through_the_same_check(self):
        raw = plan(MISMATCH, catalog())
        self.assertEqual(raw["status"], "ready")
        for mode, route in (("device", "review.device_plan"), ("llm", "plan")):
            with (
                self.subTest(mode=mode),
                patch.object(service, "modes", return_value={"modes": [{"id": mode, "available": True}]}),
                patch("stillbroken.service." + route, return_value=dict(raw, mode=mode)),
            ):
                result = service.analyze(
                    {"report": {"body": MISMATCH}, "mode": mode, "provider_consent": True}
                )
                self.assertHeld(result, MISMATCH)
                self.assertEqual(result["mode"], mode)

    def test_manual_cross_check_cannot_claim_the_mismatched_input_is_covered(self):
        result = service.cross_check(
            {
                "report": {"body": MISMATCH},
                "probe_id": "jsonpath-nonmapping",
                "params": {"field": "x", "operations": "update", "inputs": "list"},
            }
        )
        self.assertEqual(result["verdict"], "gap")
        self.assertIn("field name", result["summary"])
        self.assertIn(result["excerpt"], MISMATCH)

    def test_alternative_cannot_offer_a_mismatched_input_after_the_primary_declines(self):
        with patch.object(service, "plan", return_value={"status": "unsupported"}):
            result = service.analyze({"report": {"body": MISMATCH}, "review_fit": True})
        self.assertNotIn("fit_review", result)

    def test_recovered_field_is_an_explicit_alternative_to_the_wrong_default(self):
        body = (
            "jsonpath-ng 1.7.0 fails on a list.\nfield = 'state'\n"
            "parse(field).update(['state'], 2) raises TypeError."
        )
        result = service.analyze({"report": {"body": body}, "review_fit": True})
        self.assertEqual(result["status"], "clarify")
        self.assertIsNone(result["probe_id"])
        self.assertEqual(result["params"], {})
        other = result["fit_review"]
        self.assertEqual((other["mode"], other["status"]), ("claim", "ready"))
        self.assertEqual(other["params"], {"field": "state", "operations": "update", "inputs": "list"})

    def test_example_and_working_comparisons_stay_ready(self):
        example = next(item for item in EXAMPLES if item["id"] == "jsonpath-fields")
        comparison = (
            "jsonpath-ng parse('x').update(['y'], 2) works but "
            "parse('x').update(['x'], 2) raises TypeError on a list."
        )
        for mode in MODES:
            for report in (example, {"body": comparison}):
                with self.subTest(mode=mode, report=report):
                    result = service.analyze({"report": report, "mode": mode, "review_fit": True})
                    self.assertEqual(result["status"], "ready")
                    self.assertEqual(result["probe_id"], "jsonpath-nonmapping")
                    self.assertNotIn("fit_review", result)

    def test_checks_whole_inputs_and_preserves_primary_over_linked_examples(self):
        valid = """parse("x").update([ "x", ], "other")"""
        for call in (
            "path.update([], 2)",
            "path.update([1], 2)",
            "path.update(['x', 'y'], 2)",
            "path.update(['x'] + extra, 2)",
            "path.filter(lambda v: True, data='x' + suffix)",
            "path.filter(lambda v: isinstance(v, str), ['other'])",
            "path.filter(lambda v: True,\n  ['other'])",
            "path.update(['" + "x" * 800 + "'], 2)",
            valid + "\npath.filter(always, ['other'])",
        ):
            with self.subTest(call=call):
                self.assertTrue(preflight.conflicting_input(call, "x"))
        linked = "\n\nLinked report #42\n" + MISMATCH
        self.assertTrue(preflight.conflicting_input("The linked case fails." + linked, "x"))
        for call in (valid, valid + linked, "path.filter(lambda v: True, 'x')", "path.update(data, 'y')"):
            with self.subTest(call=call):
                self.assertIsNone(preflight.conflicting_input(call, "x"))


class UncertaintyTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(service.review, "available", return_value=False))
        self.enterContext(patch.object(service.runner, "run_matrix", side_effect=AssertionError))

    def test_competing_releases_do_not_preselect_the_first_one(self):
        text = (
            "On Click 8.2.0 or 8.2.1 my --verbose flag stays False. "
            "@click.option('--verbose', type=click.BOOL, is_flag=True, default=False)"
        )
        initial = plan(text, catalog())
        self.assertEqual(initial["status"], "ready")
        out = preflight.check_inputs(text, {**initial, "reported_version": "8.2.0"})
        self.assertEqual(out["status"], "clarify")
        self.assertIsNone(out["reported_version"])
        self.assertIsNone(out["reported_version_source"])
        self.assertIn("package version", out["question"])
        self.assertIn(out["evidence"][0], text)
        self.assertEqual(initial["status"], "ready")

    def test_python_versions_and_working_controls_are_separate(self):
        for case in (
            "On Click 8.2.0, Python 3.11.1 or 3.12.6. Cannot tell which Python job failed.",
            "CPython 3.11.1, 3.12.2 and 3.13.0. Click 8.2.0 fails. The logs disagree.",
            "Click 8.2.0 fails, but 8.1.8 works. Version log location unknown.",
            "Click 8.2.0 fails. The job runs Click 8.2.0. Not sure whether related.",
            "Click 8.2.0 fails.\n\nLinked report #42\nUnknown release, either 8.1.8 or 8.2.0.",
        ):
            with self.subTest(case=case):
                self.assertIsNone(preflight.reservation(case, "click-typed-flag", {}))

    def test_two_sides_of_a_range_are_supported(self):
        for text in (
            "FloatRange(-8, 12, clamp=True). For -9 or 15 I expected a float.",
            "Out of range with FloatRange(-8,12,clamp=True), for -9 or 15 the result is int.",
        ):
            self.assertIsNone(preflight.reservation(text, "click-float-clamp", {}))
        self.assertEqual(
            preflight.reservation(
                "FloatRange(0, limit, clamp=True). The maximum could be 2 or 9.", "click-float-clamp", {}
            ).finding,
            "Competing inputs",
        )

    def test_competing_source_values_need_a_question(self):
        for probe, text in (
            (
                "click-typed-flag",
                "I don't remember whether the option had an explicit BOOL type or was inferred.",
            ),
            ("click-optional-value", "We cannot identify whether the bare option is text or integer."),
            ("click-parameter-source", "The failed call had --first or --second."),
            ("pydash-sample-size", "The count was 1 or 2."),
            ("jsonpath-negative-index", "One script uses [-8] or [-9]."),
            ("jsonpath-full-path", "The field was 'serial' or 'number'."),
            ("click-exit-stderr", "The tests use code 5 and the other uses 9. Only one failed."),
        ):
            with self.subTest(probe=probe):
                issue = preflight.reservation(text, probe, {})
                self.assertEqual(issue.finding, "Competing inputs")
                self.assertIn(issue.excerpt, text)
                self.assertTrue(issue.question.endswith(("?", ".")))

    def test_stream_order_is_different_from_presence(self):
        text = "Click 8.2.0. CliRunner mixes stderr and stdout in the wrong order after sys.exit(5)."
        for mode in MODES:
            with self.subTest(mode=mode):
                result = service.analyze({"report": {"body": text}, "mode": mode, "review_fit": True})
                self.assertNotEqual(result["status"], "ready")
                self.assertNotIn("fit_review", result)
        ordinary = "I write to stderr in order to warn the user before sys.exit(5). Result.output is empty."
        self.assertIsNone(preflight.reservation(ordinary, "click-exit-stderr", {}))

    def test_review_cannot_silently_resolve_alternatives(self):
        text = "CliRunner captures stderr incorrectly, using exit code 5 or 7."
        with patch.object(service.review, "scope_review", return_value={"verdict": "covered"}):
            response = service.cross_check(
                {"report": {"body": text}, "probe_id": "click-exit-stderr", "params": {"exit_code": 5}}
            )
        self.assertEqual(response["verdict"], "gap")
        self.assertIn(response["excerpt"], text)

    def test_known_mismatches_are_regressions_after_the_initial_scores(self):
        from benchmarks.prospective import load_results

        rows = {row["id"]: row for row in load_results()["cases"]}
        for key in ["b006", "b016", "b041", "b042", "b050"]:
            with self.subTest(key=key):
                row = rows[key]
                for method in ("local", "claim"):
                    self.assertEqual(row["results"][method]["match"], "false")
                    live = service.analyze(
                        {"report": {"body": row["text"]}, "mode": method, "review_fit": True}
                    )
                    self.assertNotEqual(live["status"], "ready")
                    self.assertNotIn("fit_review", live)
