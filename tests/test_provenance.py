"""Cross-check the evidence for the remaining version and input, even after resolving a control."""

from unittest import TestCase

from stillbroken import report_fit
from stillbroken.planner._versions import version_from_text
from stillbroken.releases import attribute
from stillbroken.runner import release_info


class Provenance(TestCase):
    def test_working_comparison_does_not_turn_a_guess_into_a_version(self):
        for cause in (
            "I guessed Click 8.2.0 based on the label.",
            "Click 8.2.0 is from memory.",
            "Our image contains Click 8.2.0. The container was deleted. No record of which release ran.",
            "The issue template suggests Click 8.2.0.",
            "Click 8.2.0 is a placeholder.",
            "A form defaults to Click 8.2.0.",
            "No release information for CI. Click 8.2.0 was installed on a second host.",
        ):
            for control in ("", "Click 8.1.8 works. ", "Click 8.2.1 works. "):
                with self.subTest(cause=cause, control=control):
                    result = report_fit.review_gap(control + cause, "click-exit-stderr")
                    self.assertIsNotNone(result)
                    self.assertIn(result.excerpt, control + cause)

    def test_environment_lists_and_malformed_alternatives(self):
        for body, expected in (
            ("Click version: 8.2.0 and 8.2,1", "ambiguous"),
            ("Python 3.12.0 (also seen on 3.7.3 and 3.6.8)\nClick version: 8.2.0", "clear"),
            ("tool, version 8.2.0 from /temp", "none"),
            ("Click 8.2.0 breaks. I guessed 8.1.8 might work. It does.", "clear"),
            ("Click 8.2.0 fails. The report template says 8.1.8 because it last worked there.", "clear"),
            ("Click 8.2.0 fails; the same script works in 8.2.1.", "clear"),
        ):
            with self.subTest(body=body):
                prior, _ = version_from_text(body, "click", {r["version"] for r in release_info("click")})
                result = attribute(body, "click", prior)
                self.assertEqual(result.status, expected)
                self.assertEqual(result.version, "8.2.0" if expected == "clear" else None)

    def test_where_the_source_is_read_matters(self):
        for body in (
            "Can I read the source in the option's callback?",
            "Source is missing for the option callback.",
            "During click.option(callback=handle_region) the source is None.",
        ):
            with self.subTest(body=body):
                gap = report_fit.review_gap(body, "click-parameter-source")
                self.assertEqual(gap.finding, "Option callback")
        self.assertIsNone(
            report_fit.review_gap(
                "It sees None in convert but COMMANDLINE in the command callback.", "click-parameter-source"
            )
        )

    def test_an_index_can_be_a_string_without_the_input_being_a_string(self):
        raw = {
            "status": "ready",
            "probe_id": "jsonpath-nonmapping",
            "params": {"field": "pear", "inputs": "both", "operations": "both"},
            "signals": [],
            "reported_version": None,
            "defaults_used": [],
            "parameter_sources": {},
        }
        for body, expected in (
            ("A list. They try to index the list by a string.", "list"),
            ("A list. They try to index it with a string. A bare string fails too.", "both"),
            ("A list. The error is list indices must be integers, not str.", "list"),
            ("I tried it with a list and with a string.", "both"),
            ("The list failed. I also tried .update('pear',2) on a string.", "both"),
        ):
            with self.subTest(body=body):
                reviewed = report_fit.checked(body, body, raw)
                self.assertEqual(reviewed["params"]["inputs"], expected)
                self.assertEqual(raw["params"]["inputs"], "both")
                if expected == "list":
                    self.assertIn(reviewed["parameter_sources"]["inputs"], body)
