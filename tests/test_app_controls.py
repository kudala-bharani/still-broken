"""Check both application arms on all 290 development controls."""

from unittest import TestCase

from benchmarks.grounding import app_controls as app
from benchmarks.grounding.study import digest, load

PINS = {
    "confirmation-literal.json": "8904ed2357bb5b2208a2952ce38644d21ddcafd712857d461d5e9288ad6630eb",
    "confirmation-model.json": "0e569465d8b550bdb174cc3f576feb4fbbf4a8a9d78ab145bbe30efe71a016d7",
    "development-literal.json": "542a0e94fd6a8c8a117fc75db1f86f4a89629142e987bfb9a46218962e7e0beb",
    "development-model.json": "7498418346a93b4932dc618ce3fa0031316d0038596d595042adc0b624d62b77",
    "replication-literal.json": "cc5d5b2928a3816f641211308795e656a9937867ef6632aa53ad4ecf4ea3daf5",
    "replication-model.json": "7f1c4cec35486edb7e1e7a85c729105769d6ca7dbf45c62622d716ad54826b3f",
    "unseen-literal.json": "41c8c11d504614c9bfc98d5cf082b44460b9f547095501e3108df26754b2d61a",
    "unseen-model.json": "5c17adb2892c9e9cd5536d037f843cca1eaaa578004444b311849fce488d56e0",
}


class ApplicationControlTests(TestCase):
    def test_exact_predictions(self):
        self.assertEqual({p.name: digest(p) for p in app.HOME.glob("*.json")}, PINS)
        for mode, all_correct in (("literal", [8, 13, 7, 17]), ("model", [34, 26, 22, 26])):
            for name, correct, positives, declined in zip(
                app.previous.SAMPLES, all_correct, [40, 30, 40, 30], [50, 30, 39, 30], strict=True
            ):
                with self.subTest(mode=mode, sample=name):
                    actual = app.run(name, mode)
                    expected = dict(correct=correct, missed=positives - correct, declined=declined)
                    if name == "unseen":
                        expected["unsupported"] = 1
                    if name == "confirmation":
                        expected["both"] = correct
                    self.assertEqual(actual, expected)

    def test_no_dropped_repeated_or_reordered_inputs(self):
        rows = load(app.HOME / "confirmation-literal.json")
        for damaged in (rows[1:], rows + [rows[-1]], [rows[0]] + rows[:-1], rows[::-1]):
            with self.assertRaises(ValueError):
                app.score("confirmation", "literal", damaged)

    def test_bad_proposals_are_not_abstentions(self):
        rows = load(app.HOME / "unseen-model.json")
        for changes in (
            {"call": None, "expected": "42"},
            {"expected": ""},
            {"calls": 5},
            {"calls": False},
            {"errors": 1},
            {"extra": "field"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                app.score("unseen", "model", [dict(rows[0], **changes)] + rows[1:])
        with self.assertRaises(ValueError):
            app.score("unseen", "literal", rows)

    def test_unsupported_prediction_is_visible_in_both_arms(self):
        refs, _ = app.previous.reference("unseen")
        for mode in ("literal", "model"):
            rows = load(app.HOME / f"unseen-{mode}.json")
            predictions = [
                item["id"]
                for item, ref in zip(rows, refs, strict=True)
                if not ref["positives"] and item["expected"]
            ]
            self.assertEqual(predictions, ["hc-014"])
