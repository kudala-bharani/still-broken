"""Offline checks for study G. No local study packets or GitHub access required."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks.followup import structured
from benchmarks.repository.sampling import screen


class StructuredLoaderTests(unittest.TestCase):
    def test_neutral_audit_preserves_shortfall_and_order(self):
        with patch.object(structured.inputs, "_stage", side_effect=AssertionError):
            rows = structured.rows()
        self.assertEqual([r["case"] for r in rows], [f"G{i:02d}" for i in range(1, 17)])
        self.assertEqual(len({r["repo"] for r in rows}), 10)
        self.assertEqual(len({r["base"] for r in rows}), 16)
        self.assertTrue(all(set(r) == structured.sampling.FIELDS | {"base", "case"} for r in rows))
        manifest = structured._pinned("manifest.json")
        self.assertEqual(manifest["selected"] + manifest["shortfall"], 24)
        self.assertEqual(sum(r["screened"] for r in manifest["repositories"]), 3107)

    def test_changed_plan_is_rejected_before_staging(self):
        plan = structured._pinned("precommit.json")
        plan["precise"]["manifest.json"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Prior sampling pins"):
            structured._exclusions(plan)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "manifest.json").write_bytes(b"{}")
            with patch.object(structured, "SAMPLING", base):
                with self.assertRaisesRegex(ValueError, "sampling artifact"):
                    structured.rows()

    def test_repository_order_and_identity(self):
        repos = structured._pinned("manifest.json")["repositories"]
        _, _, prior_ids = structured._exclusions(structured._pinned("precommit.json"))
        candidates = [r["canonical"] for r in repos]
        self.assertEqual(len(structured._order(candidates, repos, prior_ids)), 16)
        with self.assertRaisesRegex(ValueError, "candidate order"):
            structured._order(candidates[::-1], repos, prior_ids)
        repos[1]["repository_id"] = repos[0]["repository_id"]
        with self.assertRaisesRegex(ValueError, "candidate order"):
            structured._order(candidates, repos, prior_ids)

    def test_unexplained_early_stop_is_rejected(self):
        repos = structured._pinned("manifest.json")["repositories"]
        _, _, prior_ids = structured._exclusions(structured._pinned("precommit.json"))
        candidates = [r["canonical"] for r in repos]
        unfilled = next(r for r in repos if r["selected"] == 0 and r["screened"] > 1)
        filled = next(r for r in repos if r["selected"] == 2 and r["screened"] < r["returned"])
        unfilled["screened"] -= 1
        filled["screened"] += 1
        with self.assertRaisesRegex(ValueError, "stopping position"):
            structured._order(candidates, repos, prior_ids)

    def test_unpinned_archive_cannot_reach_stager(self):
        item = structured._pinned("bases.json")[0]
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(structured.inputs, "_stage", side_effect=AssertionError):
                with self.assertRaisesRegex(ValueError, "first parent"):
                    structured.download(Path(directory), item["repo"], "0" * 40)
                with self.assertRaisesRegex(ValueError, "repository and commit"):
                    structured.download(Path(directory), "../outside", item["base"])
                self.assertFalse(list(Path(directory).iterdir()))

    def test_report_loader_exposes_only_title_and_body_and_rejects_drift(self):
        report = {
            "repo": "sample/unit",
            "number": 1,
            "created_at": "2024-03-03T00:00:00Z",
            "title": "A formatting example",
            "body": "Space is lost.",
        }
        entry = {key: report[key] for key in ("repo", "number", "created_at")}
        entry.update(case="G01", skip=False, sha256=screen.fingerprint(report["title"], report["body"]))
        sealed = json.dumps([report]).encode()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "structured/private/runtime.json"
            path.parent.mkdir(parents=True)
            path.write_bytes(sealed)
            with (
                patch.object(structured, "rows", return_value=[entry]),
                patch.object(structured, "RUNTIME", sha256(sealed).hexdigest()),
            ):
                self.assertEqual(set(structured.reports(root)["G01"]), {"title", "body"})
                report["body"] += " Changed."
                path.write_text(json.dumps([report]))
                with self.assertRaisesRegex(ValueError, "Runtime packet changed"):
                    structured.reports(root)
                with self.assertRaisesRegex(ValueError, "Issue text changed"):
                    structured.reports(root, path)


if __name__ == "__main__":
    unittest.main()
