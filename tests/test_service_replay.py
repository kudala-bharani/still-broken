"""Current UI input path against stored v9 primary checks, including blanks."""

from unittest import TestCase
from unittest.mock import patch

from benchmarks.grounding import service_replay as replay
from benchmarks.grounding.study import load
from workbench import service


class ServiceReplayTests(TestCase):
    def test_all_primary_inputs_accounted_for(self):
        self.assertEqual(
            replay.audit(),
            {
                "repo-v9": dict(test=51, call=16, declined=9, unavailable=2),
                "without-model": dict(test=30, call=12, declined=34, unavailable=2),
            },
        )

    def test_detects_draft_preview_and_model_changes(self):
        row = next(r for r in load(replay.ARCHIVE)["rows"] if r.get("artifact"))
        ref = {**row, "turns": row["calls"]}
        self.assertEqual(replay.compare(row, ref), "test")
        for change in (
            dict(case="x"),
            dict(arm="x"),
            dict(artifact=None),
            dict(errors=1),
            dict(proposal="x"),
            dict(preview=False),
            dict(calls=5),
            dict(extra="x"),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replay.compare(dict(row, **change), ref)

    def test_service_never_checks_outcome_or_contacts_model_in_literal_mode(self):
        with (
            patch.object(service.isolate, "available", return_value={"available": False}),
            patch.object(service, "execute", side_effect=AssertionError("Unexpected execution")),
            patch.object(service.model, "LocalModel", side_effect=AssertionError("Unexpected inference")),
        ):
            parent = service.Service(service.open_project(), with_model=False)
            self.addCleanup(parent.close)
            result = replay.exercise(
                parent,
                parent.project.base,
                {"title": "Midnight", "body": "assert shiftlog.elapsed_minutes('23:45', '00:15') == 30"},
                "X01",
                "without-model",
            )
            self.assertEqual(result["calls"], 0)
            self.assertTrue(result["artifact"])
            self.assertTrue(result["preview"])
