"""An oversized source must not quietly delete a difficult case from the trial."""

from contextlib import redirect_stdout
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from benchmarks.grounding import next_trial, stage_limited as limits, study


class SourceFailure(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(redirect_stdout(io.StringIO()))
        self.project = Mock()
        self.project.out = Path(directory)
        self.project.rows = [dict(case=f"X{i:02}", repo="example/module", base=str(i) * 40) for i in (1, 2)]
        self.project.decision.side_effect = lambda case, arm: self.project.out / f"{case}-{arm}.json"
        self.project.staged.return_value = {
            "snapshot": "a" * 64,
            "files": 1,
            "stats": {"truncated": False},
        }

    def test_bounded_archives_count_against_all_arms(self):
        with patch.object(
            limits.archives,
            "download",
            side_effect=[Path("source"), ValueError("Unsupported Python tree.")],
        ):
            info = limits.stage(self.project, workers=1)
        self.assertEqual(info["X02"]["snapshot"], limits.ABSENT)
        self.assertTrue(info["X02"]["stats"]["truncated"])
        self.assertEqual(study.load(self.project.out / "base-index.json"), info)
        for arm in next_trial.ARMS:
            self.assertFalse(self.project.decision("X01", arm).exists())
            item = study.load(self.project.decision("X02", arm))
            self.assertEqual(item["status"], "source_error")
            self.assertEqual(item["arm"], arm)
            self.assertIsNone(item["plan"])
            self.assertEqual(item["usage"], {})
        self.assertEqual(self.project.staged.call_count, 1)

    def test_unexpected_errors_are_never_converted_to_misses(self):
        for err in [
            ValueError("Invalid archive entry."),
            ValueError("Unexpected archive revision."),
            TimeoutError(),
        ]:
            with self.subTest(error=err), patch.object(limits.archives, "download", side_effect=err):
                with self.assertRaises(type(err)):
                    limits.stage(self.project, workers=1)
                self.assertFalse(any(self.project.out.iterdir()))

    def test_no_replacement_for_a_successful_parent(self):
        with patch.object(limits.archives, "download", return_value=Path("source")):
            limits.stage(self.project, workers=1)
        later = {row["case"]: {"merge": "b" * 40} for row in self.project.rows}
        with patch.object(
            limits.archives, "download", side_effect=ValueError("Archive exceeds size limit.")
        ):
            with self.assertRaisesRegex(ValueError, "exceeds"):
                limits.stage(self.project, later=later, workers=1)
        self.assertFalse((self.project.out / "target-index.json").exists())
        self.assertFalse(self.project.decision.called)

    def test_seal_refuses_overwriting_old_choices(self):
        path = self.project.decision("X01", next_trial.ARMS[0])
        study.write(path, {"keep": True})
        with patch.object(
            limits.archives, "download", side_effect=ValueError("Archive exceeds size limit.")
        ):
            with self.assertRaisesRegex(ValueError, "sealed"):
                limits.stage(self.project, workers=1)
        self.assertEqual(study.load(path), {"keep": True})
