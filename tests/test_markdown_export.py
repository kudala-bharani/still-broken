"""The example in the guide must stay usable without a network connection."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scripts import check_markdown_export as portable
from stillbroken.lab.engine import inspect_receipt

FIXTURE = Path(__file__).resolve().parents[1] / "docs" / "examples"


class MarkdownTestExport(TestCase):
    def setUp(self):
        self.receipt = inspect_receipt((FIXTURE / "heading.json").read_text(encoding="utf-8"))
        self.code = (FIXTURE / "heading.py").read_bytes()
        self.spec = self.receipt["spec"]
        self.expected = '<h1 id="release-notes">Release notes</h1>'

    def test_example_test_and_receipt_agree(self):
        self.assertIn(self.receipt["digest"].encode("ascii"), self.code)
        self.assertEqual(self.spec["extensions"], ["toc", "attr_list"])
        self.assertEqual(len(self.receipt["releases"]), 16)
        for row in self.receipt["releases"]:
            if row["version"] == "3.11.3":
                self.assertEqual(row["result"], {"exception": "TypeError"})
            else:
                self.assertEqual(row["result"], {"value": {"html": self.expected}})
        portable.check_source(self.spec, self.expected, self.code)

    def test_verifier_requires_an_exact_assertion_and_only_the_reviewed_calls(self):
        for edited in (
            self.code.replace(b"self.assertEqual", b"self.assertNotEqual"),
            self.code.replace(b"Release notes", b"Other text", 1),
            self.code.replace(b"attr_list", b"other"),
            self.code + b"\nprint('extra call')\n",
        ):
            with self.subTest(change=edited), self.assertRaises(ValueError):
                portable.check_source(self.spec, self.expected, edited)

    def test_demo_cannot_be_substituted_for_live_issue(self):
        payload = {
            "number": 1712,
            "spec": self.spec,
            "expected": self.expected,
            "code": self.code.decode("utf-8"),
        }
        with (
            patch.object(portable.subprocess, "run") as worker,
            self.assertRaisesRegex(ValueError, "Unreviewed inputs"),
        ):
            portable.run(payload)
        worker.assert_not_called()
