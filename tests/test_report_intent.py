"""Report-derived expectations are typed, local and independent of observations."""

import subprocess
import unittest
from unittest.mock import patch

from workbench import contract, intent


def ok(value):
    return {"status": "ok", "value": value}


def raises(name):
    return {"status": "exception", "exception": name}


class IntentTests(unittest.TestCase):
    def check(self, report, expected, call="lib.pick(1)", line=1, proposed=None):
        item, basis = intent.resolve(report, call, line, proposed)
        if expected is None:
            self.assertEqual((item, basis), (None, ""))
            return
        contract.validate_expected(item, optional=False)
        self.assertTrue(contract.matches(item, expected), (item, expected))
        self.assertTrue(0 < len(basis.strip()) <= len(basis) <= 600)
        self.assertIn(basis, report)
        return basis

    def test_direction_and_punctuation(self):
        for phrase, value in (
            ("Expected: 12.", 12),
            ("I got -3 instead of 12.", 12),
            ("I expected 12 rather than -3.", 12),
            ("I would expect -12.0, but got 4.", -12.0),
            ("The result should be -12, actually 0.", -12),
            ("I want a result of 2.", 2),
            ("Expected: 1.2e-5", 1.2e-5),
            ("I expect the text 'no value'.", "no value"),
            ("I expect an empty string.", ""),
            ("Expected an empty list.", []),
            ("Expected: false", False),
            ("Expected: null", None),
        ):
            with self.subTest(phrase=phrase):
                self.check("pick(1)\n" + phrase, ok(value), proposed=ok(-3))

    def test_model_never_supplies_or_disambiguates_a_value(self):
        for text in (
            "Actual: 3",
            "Returns 3.",
            "I did not expect 3.",
            "I didn't expect 3.",
            "I don’t expect 3.",
            "I don't think that the function should return 3.",
            "Previously expected 3.",
            "If enabled, expected 3.",
            "Maybe it should return 3.",
            "Should not be 3.",
            "Expected 3 or 5.",
            "Expected 3 and 5.",
            "Expected 'a' 'b'.",
            "Expected `3` `5`.",
            "Expected 3. Or 5.",
            "Expected 3.\nOr maybe 5.",
            "I expected 3 or expected 5.",
            "Expected 3, but 5 is actually correct.",
            "Expected:\n3\n5",
            "Expected 3 if the key is absent.",
            "Expected 3/5.",
            "Expected 3.0.1.",
            "Expected 3 + 1.",
            "Expected 3% of the total.",
            "I expected 3 to precede 4.",
            "Should return 3?",
            "It should be an integer.",
            "I would expect no warning.",
            "I expected 3.\nExpected: 3.0",
            "Expected: True\nExpected: 1",
            "ValueError: expected 3, got 2",
            "Actual output: expected 3",
            "The log says expected 3.",
            "The output was:\n   expected 3.",
            'message = """\nexpected 3\n"""',
            "The log says 'expected 3'.",
            "The log says “expected 3”.",
            "The log contains `expected 3`.",
            "> Expected: 3",
            "```text\nExpected: 3\n```",
            "Observed output:\n```\nExpected: 3\n```",
        ):
            with self.subTest(text=text):
                self.check("pick(1)\n" + text, None, proposed=ok(3))

    def test_typed_literals_do_not_collapse_to_json_lookalikes(self):
        values = [
            ("1", 1),
            ("1.0", 1.0),
            ("True", True),
            ("None", None),
            ("'1'", "1"),
            ("'True'", "True"),
            ("b'\\x00A'", {"$kind": "bytes", "hex": "0041"}),
            ("()", {"$kind": "tuple", "items": []}),
            ("(1,)", {"$kind": "tuple", "items": [1]}),
            ("['a\\t', False]", ["a\t", False]),
            ('{"x": [true, false, null]}', {"x": [True, False, None]}),
            ("{'a': (1, 2)}", {"a": {"$kind": "tuple", "items": [1, 2]}}),
        ]
        for token, value in values:
            with self.subTest(token=token):
                self.check("pick(1)  # got 'other', expected `" + token + "`", ok(value))

    def test_explicit_assertions_and_exception_contexts(self):
        for report, expected in (
            ("assert pick(1) is False", ok(False)),
            ("assert 2 == pick(1)", ok(2)),
            ("self.assertEqual(pick(1), [2])", ok([2])),
            ("assert pick(1) is 1", None),
            ("assert pick(1)", None),
            ("assert pick(1) != 7", None),
            ("assert print(pick(1)) is None", None),
            ("print(pick(1) == 3)", None),
            ("pick(1) == 3", None),
            ("pick(1) # got 2; expected ValueError", raises("ValueError")),
            ("pick(1) # should raise `BadInput`", raises("BadInput")),
            ("pick(1) # should return 'ValueError'", ok("ValueError")),
            ("pick(1) # should return ValueError", None),
            ("pick(1) # actual ValueError", None),
            ("pick(1) # should not raise ValueError", None),
            ("pick(1) # Raises: TypeError", None),
        ):
            with self.subTest(report=report):
                self.check(report, expected)
        self.check("with pytest.raises(ValueError):\n    pick(1)", raises("ValueError"), line=2)
        self.check("with pytest.raises(ValueError):\n    other()\n    pick(1)", None, line=3)

    def test_short_public_alias_and_projected_call(self):
        report = """```python
from lib import Box as B
box = B([3, 2])
box.select("x")[0]  # got "0"; expected "3"
```"""
        self.check(report, ok("3"), "lib.Box([3, 2]).select('x')[0]", 4)
        for call in (
            "lib.Box([3,2]).select('x')",
            "lib.Box([3,2]).select('x')[1]",
            "lib.Box([3,2]).select('y')[0]",
            "lib.Box([2,3]).select('x')[0]",
        ):
            with self.subTest(call=call):
                self.check(report, None, call, 4)

    def test_multiple_inline_observations_keep_their_own_intent(self):
        report = """```python
pick(1)   # [] ; expected [1]
pick(2)   # expected: 'two'
pick(3)   # expected ValueError
```"""
        self.check(report, ok([1]), line=2)
        self.check(report, ok("two"), "lib.pick(2)", 3)
        self.check(report, raises("ValueError"), "lib.pick(3)", 4)
        self.check(report, None, "lib.pick(True)", 2)
        self.check(report, None, "lib.pick(1)", 3)
        self.check("pick(1) # expected 2\npick(1) # expected 3", None)

    def test_named_inline_examples(self):
        report = "`pick(1)` should return 4. `pick(2)` should return 5."
        self.check(report, ok(4))
        self.check(report, ok(5), "lib.pick(2)")
        self.check(report, None, "lib.pick(3)")
        bare = report.replace("`", "")
        self.check(bare, ok(4))
        self.check(bare, ok(5), "lib.pick(2)")
        self.check(bare, None, "lib.pick(3)")
        self.check("I expect `pick(1)` to return 'done'.", ok("done"))
        self.check("Expected 8 for `pick(1)`.", ok(8))
        self.check("pick(1)\nExpected 8 for `pick(2)`.", None)
        both = "Both `pick(1)` and `pick(2)` should return 7."
        self.check(both, ok(7))
        self.check(both, ok(7), "lib.pick(2)")
        self.check(both, None, "lib.pick(3)")

    def test_preserves_exact_crlf_evidence_and_multiline_json(self):
        report = "pick(1)\r\n## Expected output\r\n\r\n```json\r\n[\r\n  1,\r\n  null\r\n]\r\n```\r\n## Actual\r\n```\r\n[2]\r\n```"
        basis = self.check(report, ok([1, None]))
        self.assertIn("Expected output\r\n", basis)
        self.assertNotIn("Actual", basis)

    def test_each_separate_example_owns_its_following_result(self):
        report = "pick(1)\nExpected: 'first'\npick(2)\nExpected: 'second'"
        self.check(report, ok("first"))
        self.check(report, ok("second"), "lib.pick(2)", 3)
        ambiguous = "pick(1)\npick(2)\nExpected: 'unspecified'"
        self.check(ambiguous, None)
        self.check(ambiguous, None, "lib.pick(2)", 2)
        self.check("pick(1)\nExpected:\n4.", ok(4))

    def test_aligns_only_complete_ordered_output_blocks(self):
        report = """```python
src = "first"
print(load(src)["a"])
print(load("second")["b"])
```

### Expected (1.8.0)
```
{"key": 6}
{"key": 8}
```

### Actual
```
{"key": 2}
{"key": 4}
```"""
        self.check(report, ok({"key": 6}), "lib.load('first')['a']", 3)
        self.check(report, ok({"key": 8}), "lib.load('second')['b']", 4)
        self.check(report, None, "lib.load('second')", 4)
        self.check(report, None, "lib.load('first')['b']", 3)
        self.check(report.replace('{"key": 6}\n', ""), None, "lib.load('second')['b']", 4)
        self.check(report.replace('{"key": 6}', "unknown"), None, "lib.load('second')['b']", 4)
        self.check(report.replace("Expected (1.8.0)", "Output"), None, "lib.load('second')['b']", 4)

    def test_explicit_group_and_projection_controls(self):
        group = "pick(1)\npick(2)\nBoth should return `None`."
        self.check(group, ok(None))
        self.check(group, ok(None), "lib.pick(2)", 2)
        self.check(group.replace("Both should return", "Expected"), None)
        text = """```python
b = Box(1)
print(b[0:4])
print(b[0:8])
```
### Expected
Each of these slices should raise `IndexError`. See both examples."""
        self.check(text, raises("IndexError"), "lib.Box(1)[0:4]", 3)
        self.check(text, None, "lib.Box(1)", 3)
        self.check(text, None, "lib.Box(1)", 2)

    def test_hash_equality_is_bound_to_the_named_comparison(self):
        text = """```python
a = Key("1")
b = Key("01")
print(a == b)  # True
print(hash(a) == hash(b))  # False
```
### Expected
`hash(a) == hash(b)` whenever `a == b`."""
        call = "hash(lib.Key('1')) == hash(lib.Key('01'))"
        self.check(text, ok(True), call, 5)
        self.check(text.replace("Expected", "Actual"), None, call, 5)
        self.check(text, None, "lib.Key('1') == lib.Key('01')", 4)
        self.check(text, None, "hash(lib.Key('1'))", 5)

    def test_presentation_and_other_observations_are_not_the_raw_return(self):
        self.check("values = pick(1)\nprint([s.strip() for s in values])\n# expected: ['ok']", None)
        self.check("print(str(pick(1))) # expected '1'", None)
        self.check("print(str(pick(1))) # expected '1'", ok("1"), "str(lib.pick(1))")
        self.check("print(str(pick(1))) # expected 1", None, "str(lib.pick(1))")
        self.check("list(pick(1)) # expected (1,)", None, "list(lib.pick(1))")
        self.check("len(pick(1)) # expected True", None, "len(lib.pick(1))")
        self.check("len(pick(1)) # expected 1", ok(1), "len(lib.pick(1))")
        self.check("print(pick(1)[0]) # expected 7", None)
        self.check("pick(1)\nI expected the count of zero. The docs specify 0 if necessary.", None)
        self.check("pick(1)\nI expected no warnings.", None, proposed=ok(0))

    def test_domain_proposals_apply_only_to_the_explicit_argument_type(self):
        report = "pick(True)\nProposal: reject booleans with `TypeError`."
        self.check(report, raises("TypeError"), "lib.pick(True)")
        self.check(report.replace("True", "1"), None)
        self.check(
            "pick(1.5)\nProposal: validate in `pick()` and raise a clear `TypeError` for non-integer inputs.",
            raises("TypeError"),
            "lib.pick(1.5)",
        )

    def test_inputs_and_strings_are_never_desired_cues(self):
        for text, call in [
            ("pick('expected 5')", "lib.pick('expected 5')"),
            ('pick("expected 5") # got 7', "lib.pick('expected 5')"),
            ("pick(1) # the error says 'expected 5'", "lib.pick(1)"),
            ("`pick('expected 5')` is broken", "lib.pick('expected 5')"),
            ("pick(1)\nmsg = 'expected 5'", "lib.pick(1)"),
            ("pick(1)\nprint('expected 5')", "lib.pick(1)"),
            ("pick(1)\n```python\nother(2)\n```\nExpected: 5", "lib.pick(1)"),
        ]:
            with self.subTest(text=text):
                self.check(text, None, call, proposed=ok(5))

    def test_rejects_expressions_unsupported_values_and_invalid_requests(self):
        for token in (
            "compute()",
            "[3] * 20",
            "1e999",
            "2**54",
            "9007199254740992",
            "{'x': 1, 'x': 2}",
            "{'$kind':'tuple','items':[]}",
            "{1, 2}",
            "3; run()",
            "['x' for x in seq]",
            "'x' + 'y'",
            "[" * 20 + "]" * 20,
            "'" + "a" * 600 + "'",
        ):
            with self.subTest(token=token[:40]):
                self.check("pick(1) # expected " + token, None)
        for line in (False, 0, -1, 3, None):
            self.check("pick(1) # expected 3", None, line=line)
        self.check("pick(1) # expected 3" + " " * 32000, None)
        self.check("pick(1) # expected 3", None, call="not an expression")
        with patch.object(intent.subprocess, "run", side_effect=subprocess.TimeoutExpired("parser", 3)):
            self.check("pick(1) # expected 3", None)


if __name__ == "__main__":
    unittest.main()
