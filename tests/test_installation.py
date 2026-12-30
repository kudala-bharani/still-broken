"""Installed version, constraint, control and attempted selection are distinct."""

from __future__ import annotations

import unittest

from stillbroken.planner._versions import version_from_text
from stillbroken.releases import attribute
from stillbroken.report_fit import review_gap
from stillbroken.runner import release_info


def resolve(body: str, project: str = "click"):
    releases = {r["version"] for r in release_info(project)}
    selected, _ = version_from_text(body, project, releases)
    return attribute(body, project, selected)


class InstallationEvidence(unittest.TestCase):
    def test_range_or_build_is_not_an_unversioned_report(self):
        for body in (
            "requirements.txt contains click>=8.2.0,<9. No lockfile.",
            "The runner allows Click ~= 8.2.0. See Python 3.11.8.",
            "Our minimum requirement is Click 8.2.0.",
            "Click ^8.2.0, pytest==8.2.1",
            "click==8.2.*",
            "Click 8.2.0 or newer is allowed.",
            "I don't know the installed version.",
            "I saw this issue with Click 8.2.",
            "I installed Click from a branch. The docs suggest Click 8.2.0.",
            "Click version: 8.2.0.dev0",
            "Click 8.2.0rc2 breaks my test.",
            "Click from git, no version banner.",
            "It also works on my machine with Click 8.2.1. CI resolves click>=8.2.0.",
            "The runner is missing from the log. My workstation runs Click 8.2.1, but CI fails.",
            "My shell uses click==8.2.1. The failure is on a remote kernel with different packages.",
            "pip show in the base image says Click 8.2.0. Our job installs its own dependencies.",
            "Collecting click==8.2.1\nERROR: download failed.",
        ):
            with self.subTest(body=body):
                self.assertIsNone(resolve(body).version)
                gap = review_gap(body, "click-exit-stderr")
                self.assertIsNotNone(gap)
                self.assertIn(gap.excerpt, body)
                self.assertTrue(gap.question.endswith("?"))

    def test_positive_evidence_beats_irrelevant_constraints(self):
        for body in (
            "requirements.txt includes click>=8.2.0. The failing test runs click==8.2.0.",
            "Click 8.2.0 fails in CI and locally. pytest>=8.2.1",
            "Installed Click 8.2.0. Python>=3.11, Flask~=3.0.0.",
            "The CI build that failed uses Click 8.2.0. Click 8.2.1 works on my laptop.",
            "My local shell runs Click 8.2.1 but the failing kernel reports Click 8.2.0.",
            "I can reproduce this with Click 8.2.0. Our earlier pin, Click 8.1.8, returns COMMANDLINE.",
            "Click version: 8.2.0 (this does not occur with Click 8.1.8)",
            "This is a regression from Click version 8.1.8.\n- Click version: 8.2.0",
            "The problem started in Click 8.1.8.\n- Click version: 8.2.0",
            "Click since version 8.1.8 is affected.\n- Click version: 8.2.0",
            "It fails after upgrading the version of click from 8.1.8 to 8.2.0.",
            "Click 8.2.0 does not work - 8.1.8 works.",
            "GNOME Shell, version 44.1.5. GNU bash, version 5.0.17\nClick version: 8.2.0",
            "Python 3.12.4, pluggy 8.1.8, click 8.2.0 (installed)",
            "Typed using Click 8.2.0. On Python 3.13.0rc1.",
            "Collecting click==8.2.0\nSuccessfully installed click-8.2.0",
        ):
            with self.subTest(body=body):
                self.assertEqual(resolve(body).version, "8.2.0")
                self.assertIsNone(review_gap(body, "click-exit-stderr"))
        for body in (
            "Result.output is empty.",
            "I am using Python 3.12.0.",
            "On a feature branch in our app, the error text is gone.",
            "Flask>=3.1.0 and pytest==8.2.0 on CI.",
        ):
            with self.subTest(omitted=body):
                self.assertIsNone(review_gap(body, "click-exit-stderr"))

    def test_the_external_dependency_need_not_have_a_predefined_name(self):
        for other in ("coverage", "my-logger", "dogfood", "forge_client"):
            with self.subTest(other=other):
                self.assertEqual(
                    resolve(f"Python 3.12.4, {other} 1.6.0, jsonpath-ng 1.8.0", "jsonpath-ng").version,
                    "1.8.0",
                )
        for part in ("or", "and", "vs.", "/", "or Click"):
            with self.subTest(connector=part):
                self.assertEqual(resolve(f"Click 8.1.8 {part} 8.2.0").status, "ambiguous")

    def test_observation_must_include_the_failing_condition(self):
        for body in (
            "With no arguments, convert gets DEFAULT, but the callback sees None.",
            "When the option is omitted the command callback gets None for that default.",
            "Why is the source for my default lost in the callback? It is fine in conversion.",
        ):
            with self.subTest(body=body):
                self.assertIsNotNone(review_gap(body, "click-parameter-source"))
        for body in (
            "For my default, convert gets None. In the callback it correctly says DEFAULT.",
            "An explicit value returns None in convert and COMMANDLINE in the callback.",
        ):
            with self.subTest(body=body):
                self.assertIsNone(review_gap(body, "click-parameter-source"))
        self.assertIsNone(review_gap("lookup = {m.full_path: m.value for m in hits}", "jsonpath-full-path"))
        self.assertIsNone(review_gap(r'The expected value was "test\n" and I got "".', "click-exit-stderr"))
        self.assertIsNotNone(
            review_gap(r'The expected value was "test\n" and I got "test".', "click-exit-stderr")
        )
