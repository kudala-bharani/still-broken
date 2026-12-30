"""Role decisions must follow the clause that names the failing run."""

from itertools import permutations
from unittest import TestCase

from stillbroken.planner._versions import version_from_text
from stillbroken.releases import attribute
from stillbroken.runner import release_info


def resolve(report, package="click"):
    prior, _ = version_from_text(report, package, {r["version"] for r in release_info(package)})
    return attribute(report, package, prior)


class ReleaseRoles(TestCase):
    def test_named_failure_and_control_in_either_order(self):
        cases = [
            ("click", "Click", "8.2.0", "8.1.8", "lost the diagnostic", "captured both"),
            ("jsonpath-ng", "jsonpath_ng", "1.8.0", "1.7.0", "raises a TypeError", "works"),
            ("pydash", "pydash", "8.0.5", "8.1.0", "throws a ValueError", "succeeds"),
            ("click", "Click", "9.7.5", "8.2.1", "fails", "works"),
            ("click", "Click", "7.1.2", "7.1.1", "throws", "passes"),
        ]
        for package, name, bad, ok, symptom, control in cases:
            for parts in permutations([f"{name} {bad} {symptom}", f"{name} {ok} {control}"]):
                for split in [". ", ".\n", ", but ", "; ", ", ", " and "]:
                    with self.subTest(parts=parts, split=split):
                        report = split.join(parts)
                        assessment = resolve(report, package)
                        self.assertEqual((assessment.status, assessment.version), ("clear", bad))
                        self.assertIn(assessment.excerpt, report)
                        self.assertIn(bad, assessment.excerpt)

    def test_version_membership_and_word_order_do_not_resolve_contested_failures(self):
        for a, b in permutations(("8.2.0", "8.1.8")):
            for text in (
                f"Production runs Click {a} and {b}. The logs from both are combined.",
                f"The CI matrix tests Click {a}, {b}. One run failed.",
                f"Click {a} / {b} failed. We no longer know which.",
                f"No identifying metadata. Click {a} ran in the pod. The other pod used Click {b}.",
                f"Click {a} and {b} both fail with the same error.",
                f"Click {a} failed yesterday. Click {b} also throws.",
                f"Click {a} and {b}, source unknown. This failure has no version.",
            ):
                with self.subTest(text=text):
                    result = resolve(text)
                    self.assertEqual(result.status, "ambiguous")
                    self.assertIsNone(result.version)
                    self.assertIn(result.excerpt, text)

    def test_unpinned_releases_can_also_be_competing_targets(self):
        for text in (
            "Click 7.1.1 and 7.1.2. The logs are combined.",
            "7.1.2 fails. Click 7.1.1 fails too.",
        ):
            self.assertEqual(resolve(text).status, "ambiguous")

    def test_runtime_metadata_links_and_unrelated_distributions(self):
        for sidecar in (
            "pytest==8.1.8 on CPython 3.12.0",
            "On Python 3.11.8, 3.12.0 and 3.13.0, pip 25.0.1",
            "Starlette==8.1.8. There was a different error in Flask 2.0.1.",
            "Click>=8.1.8, Python 3.12.4.",
            "See https://github.com/pallets/click/releases/tag/8.1.8",
            "The test failed on pytest 8.1.8 or 8.2.2.",
            "The older issue concerned jsonpath-ng 1.8.0.",
        ):
            for body in (f"{sidecar}\nClick 8.2.0 fails.", f"Click 8.2.0 fails.\n{sidecar}"):
                with self.subTest(body=body):
                    self.assertEqual(resolve(body).version, "8.2.0")

    def test_workspace_package_numbers_do_not_compete_with_bug_report(self):
        for unrelated in (
            "My exporter v8.2.0",
            "The 8.2.0 in the issue template is the version of our import tool.",
            "8.2.0 belongs to our app.",
            "pyright version: 8.2.0",
            "thing.__version__\n'8.2.0'",
            "app: 8.2.0",
            '[project]\nname = "demo"\nversion = "8.2.0"',
            "Successfully installed colorama-8.2.0 webui-8.0.1",
            "Falcon      8.2.0",
        ):
            for declaration in ("Click: 8.1.8", "print(click.__version__)\n8.1.8", "click==8.1.8"):
                with self.subTest(other=unrelated, declaration=declaration):
                    self.assertIsNone(resolve(unrelated).version)
                    self.assertEqual(resolve(declaration + "\n" + unrelated).version, "8.1.8")

    def test_release_fields_and_working_controls(self):
        for field in ("Reported version", "Affected version", "Current release", "Version", "- Version"):
            with self.subTest(field=field):
                self.assertEqual(resolve(f"{field}: 8.2.0\nClick 8.1.8 works.").version, "8.2.0")
        self.assertEqual(resolve("Release plan for 8.2.0\nClick 8.1.8 is already out").status, "none")
        self.assertEqual(resolve("Click 8.2.0 or 8.1.8. Not sure which version broke.").status, "ambiguous")
        self.assertEqual(
            resolve(
                "Click 8.2.0 or 8.1.8. Not sure which change broke it. Now breaking with 8.2.0."
            ).version,
            "8.2.0",
        )
        self.assertEqual(
            resolve("8.2.0 fails when a flag is set for our application. Click 8.1.8 worked.").version,
            "8.2.0",
        )

    def test_now_and_before_need_one_declared_destination(self):
        self.assertEqual(
            resolve("pip install click==8.2.0\nAnd now:\n\n  $ pip install click==7.1.1").version, "7.1.1"
        )
        self.assertEqual(
            resolve("With the upgrade to version 8.\nVersion 7.1.1:\nVersion 8.2.0:").version, "8.2.0"
        )
        for body in (
            "With the upgrade to version 8.\nVersion 8.1.8:\nVersion 8.2.0:",
            "With the upgrade to version 8.\nVersion 7.1.1:\nVersion 8.2.0:\nVersion 8.2.1:",
            "With the upgrade to version 8.\nClick 7.1.1 and 8.2.0. Mixed logs.",
        ):
            with self.subTest(body=body):
                self.assertIsNone(resolve(body).version)

    def test_pre_release_and_control_do_not_claim_a_stable_reported_release(self):
        for text in (
            "Python 3.12.6 and pytest 8.1.8",
            "Works with Click 8.1.8.",
            "Click 8.3.3rc1 fails!",
            "Click>=8.2.0",
            "Click==8.2.1.post4",
            "macOS 13.2.0, Python 3.11.0",
            "Click 8.2.0 is fine.",
        ):
            with self.subTest(text=text):
                self.assertEqual(resolve(text).status, "none")

    def test_upgrade_and_downgrade_direction_is_not_a_version_sort(self):
        for text in (
            "Click 8.1.8 → 8.2.0, the command stopped working.",
            "Upgrading Click from 8.1.8 to 8.2.0 broke the app.",
            "Click 8.2.0 fails again. Downgrading to 8.1.8 resolved it.",
            "I downgraded Click from 8.2.0 to 8.1.8 and it worked.",
            "Click 8.2.0 gives an error. Upgrading to 8.2.1 fixed it.",
            "I upgraded Click from 8.2.0 to 8.2.1 and now it works.",
            "Click 8.2.0 is broken. Switch to 8.2.1 as a workaround.",
            "Click version: `8.2.0`\nSample works on 8.1.8.",
            "Click 8.2.0, works on 8.1.8",
        ):
            with self.subTest(text=text):
                self.assertEqual(resolve(text).version, "8.2.0")
