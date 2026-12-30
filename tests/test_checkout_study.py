"""The supplemental checkout diagnostic must never amend original scores."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from benchmarks.repository import checkout_study as audit


class CheckoutStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.card = audit.get(audit.CARD)

    def test_offline_audit_has_no_execution_or_private_dependencies(self):
        with (
            patch.object(audit, "_restore", side_effect=AssertionError),
            patch.object(audit.predicates, "run", side_effect=AssertionError),
        ):
            totals = audit.verify(self.card)
        self.assertEqual((totals["reports"], totals["proposals"], totals["strict_stable"]), (149, 62, 26))
        self.assertEqual((totals["import"], totals["runtime"], totals["eligible"]), (20, 2, 10))
        self.assertEqual(totals["changed_revisions"], 1)
        self.assertEqual(totals["fresh_workers"], 40)
        self.assertEqual((totals["assisted_stable"], totals["stable_with_prior_input_votes"]), (7, 5))

    def test_missing_or_ineligible_input_cannot_count(self):
        rows = deepcopy(self.card["cases"])
        rows["C09"]["assisted"][0] = "0" * 64
        with self.assertRaises(ValueError):
            audit.summarize(rows)
        del rows["C09"]
        with self.assertRaises(ValueError):
            audit.summarize(rows)

    def test_control_cannot_be_changed_or_reused_as_assisted(self):
        rows = deepcopy(self.card["cases"])
        prior = rows["A13"]["control"]
        rows["A13"]["exploratory"] = prior
        with self.assertRaises(ValueError):
            audit.summarize(rows)
        prior["receipt"] = "0" * 64
        with self.assertRaises(ValueError):
            audit.summarize(rows)

    def test_two_errors_are_not_a_stable_observation(self):
        item = deepcopy(self.card["cases"]["A17"]["exploratory"])
        self.assertEqual(item["readings"], ["runtime", "runtime"])
        self.assertFalse(audit._stable(item))
        item["statuses"] = ["ok", "ok"]
        with self.assertRaises(ValueError):
            audit._stable(item)

    def test_disagreement_drops_count_and_invalidates_summary(self):
        value = deepcopy(self.card)
        item = value["cases"]["A13"]["exploratory"]
        item["readings"][1] = "1" * 64
        self.assertEqual(audit.summarize(value["cases"])["assisted_stable"], 6)
        with self.assertRaises(ValueError):
            audit.verify(value)
        item["readings"].pop()
        with self.assertRaises(ValueError):
            audit.summarize(value["cases"])

    def test_private_proposal_digest_checked_before_checkout_or_run(self):
        _, cases = audit.population()
        info, arm, _ = cases["A13"]
        with (
            patch.object(audit, "_read", return_value={"plan": None}),
            patch.object(audit, "_checkout", side_effect=AssertionError),
            patch.object(audit.predicates, "run", side_effect=AssertionError),
            self.assertRaisesRegex(ValueError, "First proposal differs"),
        ):
            audit._restore(audit.ROOT, "A13", info, arm)

    def test_extra_raw_fields_are_rejected(self):
        rows = deepcopy(self.card["cases"])
        rows["A13"]["exploratory"]["value"] = "never publish this"
        with self.assertRaises(ValueError):
            audit.summarize(rows)
