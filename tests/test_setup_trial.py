from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from benchmarks.grounding import setup_trial as trial
from benchmarks.grounding.study import HERE, load


class RecoveryAudit(TestCase):
    def test_exploration_separate_and_case_count(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("Offline only")):
            result = trial.summary()
        self.assertEqual((result["cases"], result["configurations"]), (17, 21))
        self.assertEqual(result["supported_configurations"], 12)
        self.assertEqual(
            result["supported_cases"], ["G05", "H03", "H04", "H08", "H27", "I12", "I13", "J11", "J20"]
        )
        self.assertEqual(result["version_sensitive"], ["J20"])
        self.assertEqual(
            dict(result["results"]), dict(changed_to_expected=12, inconclusive=6, different=2, missed=1)
        )
        for row in trial.audit():
            if row["case"] in ("H19", "H20"):
                self.assertFalse(row["supported"])

    def test_cannot_change_the_input_or_grant_strict_credit(self):
        data = load(trial.PATH)[0]
        root = HERE / "paired" / data["case"][0]
        case = next(r for r in load(root / "cases.json") if r["case"] == data["case"])
        row = next(
            r for r in load(root / "records.json") if r["case"] == data["case"] and r["arm"] == "repo-v8"
        )
        for change in (
            dict(arm="repo-v7"),
            dict(proposal="0" * 16),
            dict(verdict="changed_to_expected"),
            dict(receipt=None),
            dict(decision="0" * 64),
        ):
            with self.subTest(tuple(change)), self.assertRaises(ValueError):
                trial._audit(data, dict(row, **change), case)

        for key in (
            "schema",
            "backend",
            "test",
            "original_digest",
            "digest",
            "expected",
            "verdict",
            "wrong_call",
            "different_dependency",
        ):
            item = deepcopy(data)
            receipt = item["receipt"]
            measured = receipt["measurement"]
            setup = receipt["compatibility"]["base"]
            if key == "schema":
                receipt["schema"] = "still-broken.repository/1"
            elif key == "wrong_call":
                measured["spec"]["function"] = "other_method"
            elif key == "verdict":
                measured["verdict"] = "missed"
            elif key == "different_dependency":
                setup["wheels"][0]["sha256"] = "0" * 64
            elif key in ("backend", "test"):
                measured["snapshots"][0][key] = "pass" if key == "test" else "docker"
            elif key == "expected":
                measured["expected"] = {"status": "ok", "value": "other"}
            else:
                setup[key] = "0" * 64
            measured["sha256"] = trial._hash(measured)
            receipt["sha256"] = trial._hash(receipt)
            with self.subTest(key), self.assertRaises(ValueError):
                trial._audit(item, row, case)
