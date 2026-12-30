"""Check denominators, type identities, seals and separation of secondary experiments."""

from __future__ import annotations

import unittest

from benchmarks.assistance import field, predict, score, transfer, transfer_score, recheck
from benchmarks.repository.trial import get
from workbench import contract


class AssistanceEvidenceTests(unittest.TestCase):
    def test_typed_expectation_does_not_conflate_empty_and_false_values(self):
        choices = ["None", "False", "0", "0.0", "[]", "()", "''", "'False'", "b''"]
        stamps = [score._typed({"kind": "value", "literal": s}) for s in choices]
        self.assertEqual(len(set(stamps)), len(stamps))
        self.assertNotIn(None, stamps)
        self.assertIsNone(score._typed(None))

    def test_first_round_accounts_for_all_decisions(self):
        sets = score.check()["sets"]
        self.assertEqual(set(sets), set(predict.SETS))
        self.assertEqual([sets[k]["n"] for k in ("synthetic", "reports")], [60, 14])
        for panel in sets.values():
            for name in predict.ARMS:
                arm = panel[name]
                self.assertEqual(arm["offered"], arm["exact"] + arm["wrong"])
                self.assertEqual(panel["n"], arm["offered"] + arm["missed"] + arm["blank"])
                self.assertEqual(sum(panel["paired"].values()), panel["n"])

    def test_transfer_seal_requires_exact_input_text_and_complete_arms(self):
        ledger = get(transfer_score.LEDGER)
        source = transfer.first.HERE / "pairs"
        table = transfer_score.summarize(ledger, source)
        self.assertEqual(table, get(transfer_score.REPORT))
        self.assertEqual(table["samples"], 80)
        self.assertEqual([table["totals"][m]["complete_pairs"] for m in transfer.ARMS], [8, 11, 11])
        changed = next(iter(ledger["records"]))
        ledger["records"][changed]["usage"]["calls"] = 7
        with self.assertRaisesRegex(ValueError, "decisions"):
            transfer_score.summarize(ledger, source)
        del ledger["records"][changed]
        with self.assertRaises(ValueError):
            transfer_score.summarize(ledger, source)

    def test_field_disagreements_are_explicit(self):
        result = field.check()
        self.assertEqual((result["n"], result["resolved"], result["positive"]), (28, 26, 6))
        for arm in result["totals"].values():
            self.assertEqual(
                arm["offered"], arm["exact"] + arm["wrong_value"] + arm["overreach"] + arm["unverified"]
            )
            self.assertEqual(arm["exact"] + arm["wrong_value"] + arm["missed"], result["positive"])
            self.assertEqual(arm["overreach"] + arm["blank"], result["resolved"] - result["positive"])
            self.assertEqual(arm["unresolved"], 2)
        self.assertEqual(
            (result["totals"]["local"]["exact"], result["totals"]["local"]["offered"]), (1, 14)
        )
        for paired in result["paired"].values():
            self.assertEqual(sum(paired.values()), result["resolved"])
        self.assertFalse(field.consensus([contract.fingerprint(None), None]))
        self.assertFalse(field.consensus(["unrepresentable"] * 2))
        self.assertTrue(field.consensus([None, None]))

    def test_an_edited_or_incomplete_comparison_is_rejected(self):
        ledger = get(field.RECORDS)
        del ledger["rows"][0]["arms"]["rules"]
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            field.summarize(ledger)
        ledger = get(field.RECORDS)
        ledger["rows"][0]["arms"]["local"]["calls"] = 2
        with self.assertRaisesRegex(ValueError, "inference"):
            field.summarize(ledger)
        with self.assertRaisesRegex(ValueError, "quotation"):
            score._quote({"quote": "Edited", "line": 1, "end": 1}, "Original")

    def test_characterizations_are_separate_from_original_predictions(self):
        table = recheck.check()
        self.assertEqual((table["reports"], table["offered"], table["fail_then_pass"]), (16, 12, 6))
        self.assertEqual(table["fail_then_pass"], table["same_receipt_as_characterization"])
        self.assertEqual(get(recheck.G / "public.json")["summary"]["arms"]["workbench"]["primary"], 0)
