"""Evidence checks prompted by the final public examples and contrast cases."""

from unittest import TestCase

from stillbroken import report_fit
from stillbroken.planner._versions import version_from_text
from stillbroken.releases import attribute
from stillbroken.runner import release_info


class FieldEvidence(TestCase):
    def test_release_announcement_is_not_a_bug_report(self):
        for text in (
            "Release 8.2.0\n\nRelease steps",
            "Release version 8.2.0\nUpload the package",
            "Click 9.0\nTentative guidelines\nRemove deprecations in 8.4.0",
            "Darwin Kernel Version 8.2.0",
            "Pytest is 8.2.0, schema version 8.2.1",
            "We saw different output between version 8.2.0 and later.",
        ):
            with self.subTest(text=text):
                selected = version_from_text(text, "click", {p["version"] for p in release_info("click")})[
                    0
                ]
                self.assertIsNone(attribute(text, "click", selected).version)

    def test_explicit_rollback_and_notebook_version_declarations(self):
        for body in (
            "Release 8.2.0 fails to capture the error.\n8.1.8 works.",
            "Reproduced with Click==8.2.0. Rolling back to click==8.1.8 makes the assertion pass.",
            "In [23]: click.__version__               \nOut[23]: '8.2.0'",
            "**Version:**\n\n8.2.0",
            "I pass --name explicit on Click 8.2.0.",
        ):
            with self.subTest(body=body):
                found = attribute(body, "click", None)
                self.assertEqual(found.version, "8.2.0")
                self.assertIn(found.excerpt, body)

    def test_a_working_pin_after_a_lost_installation_is_not_the_target(self):
        for text in (
            "Pytest is 8.2.0. I lost the original venv. Click 8.2.1 passes.",
            "The failing job installed an unpinned Click. Click 8.2.1 works locally.",
            "We never recorded the Click version. The working job uses Click 8.2.1.",
            "Click 8.2.1 passes. The failing run only logged the schema version (8.2.0), not its installed packages.",
        ):
            with self.subTest(text=text):
                self.assertIsNotNone(report_fit.review_gap(text, "click-exit-stderr"))

    def test_order_of_calls_is_not_tested(self):
        text = "My second call fails only when I reuse the same expression across calls."
        issue = report_fit.review_gap(text, "jsonpath-nonmapping")
        self.assertEqual(issue.finding, "Reuse across calls")
        self.assertIn(issue.excerpt, text)
        self.assertIsNone(
            report_fit.review_gap("Both update and filter fail on a list.", "jsonpath-nonmapping")
        )
