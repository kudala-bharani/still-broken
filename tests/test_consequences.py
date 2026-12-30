"""Offline tests of the post-hoc replay, including the boundary between planning and execution."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks import consequences as audit


class ConsequencesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = audit.read(audit.SNAPSHOT)

    def test_check_rescores_every_case_without_network_planners_or_workers(self):
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("subprocess.run", side_effect=AssertionError),
            patch.object(audit.service, "investigate", side_effect=AssertionError),
            patch.object(audit.service, "analyze", side_effect=AssertionError),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(audit.main(["--check"]), 0)
        report = self.saved
        self.assertTrue(report["post_hoc"])
        self.assertEqual(
            (len(report["cases"]), len(report["plans"]), report["release_rows"]), (60, 28, 139)
        )
        keys = (
            "ready",
            "exact_plans",
            "upgrades",
            "exact_upgrades",
            "unsupported_upgrades",
            "clarify_upgrades",
            "altered_upgrades",
            "coincident_upgrades",
        )
        self.assertEqual(
            {m: tuple(s[k] for k in keys) for m, s in report["modes"].items()},
            {
                "guard": (24, 20, 15, 12, 2, 1, 0, 0),
                "local": (27, 19, 18, 11, 3, 3, 1, 1),
                "rules": (22, 18, 13, 10, 2, 0, 1, 1),
            },
        )
        self.assertNotRegex(
            json.dumps(report), r'duration_ms|created_at|/Users/|/home/|/tmp/|"draft"|"test"'
        )

    def test_same_candidate_does_not_establish_plan_agreement(self):
        cases, plans = self.saved["cases"], self.saved["plans"]
        for key, candidate in (("quoted-key", "1.9.1"), ("sample-distribution", None)):
            self.assertEqual(set(cases[key]), set(audit.MODES))
            for outcome in cases[key].values():
                self.assertEqual(outcome["match"], "unsupported")
                self.assertIsNone(outcome["action_matches"])
                self.assertEqual(plans[outcome["plan"]]["candidate"], candidate)
        negative = cases["negative-limit"]
        for mode, size in (("guard", 5), ("local", 1), ("rules", 1)):
            outcome = negative[mode]
            self.assertTrue(outcome["action_matches"])
            self.assertEqual(outcome["match"], "exact" if size == 5 else "altered")
            self.assertEqual(plans[outcome["plan"]]["params"]["size"], size)

    def test_replay_runs_each_distinct_bounded_request_once_and_checks_unlabeled_outputs(self):
        probes = {p["id"]: p for p in audit.catalog()}
        keys = {"probe_id", "params", "reported"}
        recorded = {audit.fingerprint({k: p[k] for k in keys}): p for p in self.saved["plans"]}
        dotted = self.saved["cases"]["quoted-key"]["local"]["plan"]

        def run(request):
            self.assertEqual(set(request), keys)
            plan = recorded[audit.fingerprint(request)]
            return audit.restore(request, probes[request["probe_id"]], plan, self.saved["python"])

        with patch.object(audit.service, "investigate", side_effect=run) as investigate:
            self.assertEqual(audit.load_results(replay=True), self.saved)
            self.assertEqual(investigate.call_count, 28)
            changed = deepcopy(self.saved["plans"][dotted])
            changed["releases"]["1.8.0"]["observed"]["key"] = "Different failure"
            recorded[audit.fingerprint({k: changed[k] for k in keys})] = changed
            with self.assertRaisesRegex(ValueError, "live release"):
                audit.load_results(replay=True)

    def test_archive_and_frozen_proposals_are_checked_before_replay(self):
        for field in ("count", "candidate", "observed", "input"):
            source = audit.RESULTS if field == "input" else audit.SNAPSHOT
            edited = audit.read(source)
            if field == "count":
                edited["modes"]["rules"]["upgrades"] += 1
            elif field == "candidate":
                edited["plans"][0]["candidate"] = "9.9.9"
            elif field == "observed":
                edited["plans"][0]["releases"]["8.3.0"]["observed"]["bare"] = "Different failure"
            else:
                edited["cases"][1]["results"]["local"]["params"]["command"] = "unexpected"
            read = audit.read
            with (
                self.subTest(field=field),
                patch.object(
                    audit, "read", side_effect=lambda path: edited if path == source else read(path)
                ),
                patch.object(audit.service, "investigate", side_effect=AssertionError),
                self.assertRaises(ValueError),
            ):
                audit.load_results(replay=True)

    def test_missing_wheels_preserve_existing_archive(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(audit, "SNAPSHOT", Path(tmp) / "output.json"),
            patch.dict(os.environ, STILLBROKEN_WHEELS=tmp),
            redirect_stderr(StringIO()),
        ):
            audit.SNAPSHOT.write_text("keep me", encoding="utf-8")
            with self.assertRaises(SystemExit) as exit_code:
                audit.main(["--write"])
            self.assertEqual(audit.SNAPSHOT.read_text(encoding="utf-8"), "keep me")
        self.assertEqual(exit_code.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
