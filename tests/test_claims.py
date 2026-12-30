"""Report-only claims use fresh examples and never see execution or a fix."""

from collections import Counter
from copy import deepcopy
import os
import subprocess
import unittest
from unittest.mock import patch

from workbench import contract, guided, index, isolate, projections

SOURCE = b"""def parse(value):
    return value

def dumps(value):
    return value.strip()

def fetch(value, *, codec='utf8'):
    return [value]

def read(value):
    return value
"""
ROUND = "codec.dumps(codec.parse('  deer  '))"
LOSSLESS = "The round-trip should preserve the original string."
LOOP = """```python
import codec
for code in [
    # (one) spacing
    "hello",
    # (two) missing entry
    "other",
]:
    print(codec.fetch(code, codec='ascii')[0])
```

Expected result:

- (one) `hello`: keep input spacing
- (two) `ValueError`
"""
COPY = """```python
import copy
import codec
sample = codec.parse('cake')
copy.deepcopy(sample)
```

## What should happen
The dictionary should be copied without changing the recipe.
"""
TYPE = """```py
import codec
from codec import Account
entries = [
    'amy',
    'tom',
]
for item in entries:
    user = codec.read(item)
    print(type(user).__name__, '(expected: Account)' if not isinstance(user, Account) else '')
```
"""


def snap(src):
    counters = Counter()
    files = {"codec.py": src}
    plan = index._plan("codec", {"codec.py": len(src)}, counters)
    return index._snapshot("codec", plan, files, counters)


class Claims(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = snap(SOURCE)
        cls.catalog = contract.Catalog(cls.project)

    def draft(self, text, call=ROUND, slot=2, expected=None):
        line = (
            next(i for i, s in enumerate(text.splitlines(), 1) if slot in s)
            if isinstance(slot, str)
            else slot
        )
        row = {
            "spec": projections.parse_call(call, self.catalog),
            "basis": "",
            "line": line,
            "evidence": text.splitlines()[line - 1],
            "expected": expected,
            "origin": "model",
            "call": call,
        }
        before = deepcopy(row)
        with patch.object(isolate, "run", side_effect=AssertionError("No measurements during planning")):
            result = guided.refine(row, text, self.catalog)
        self.assertEqual(before, row)
        self.assertIn(result["basis"], text.replace("\r\n", "\n"))
        self.assertEqual(projections.parse_call(result["call"], self.catalog), result["spec"])
        return result

    def test_explicit_round_trip(self):
        body = LOSSLESS + "\n>>> " + ROUND + "\n'deer'\n"
        draft = self.draft(body)
        self.assertEqual(draft["expected"], {"status": "ok", "value": "  deer  "})
        self.assertEqual(draft["basis"], LOSSLESS)
        self.assertIn("Confirm", draft["mapping"])
        view = guided.investigate(self.project, {"body": body})
        self.assertEqual(view["plan"]["expected"], draft["expected"])
        self.assertEqual(view["version"], "repo-v4")
        self.assertEqual(view["events"][-1]["stage"], "review")
        self.assertTrue(any(e["stage"] == "mapping" for e in view["events"]))

    def test_preservation_is_not_a_default(self):
        for heading in (
            "Unexpected result",
            "It's lossy.",
            LOSSLESS + " Is this intentional?",
            LOSSLESS + " The return value should be normalized.",
            LOSSLESS + " Or preserve nothing?",
            "Should this round trip be lossless?",
            "A lossless round trip may change whitespace.",
        ):
            with self.subTest(heading=heading):
                self.assertIsNone(self.draft(heading + "\n" + ROUND)["expected"])
        for after in ("\n" + ROUND, "\nExpected result:\n'hello'", "\nExpected: something else"):
            self.assertIsNone(self.draft(LOSSLESS + "\n" + ROUND + after)["expected"])
        self.assertIsNone(self.draft(LOSSLESS + "\n" + ROUND.replace("deer", "other"))["expected"])

    def test_final_result_does_not_belong_to_intermediate_step(self):
        expected = {"status": "ok", "value": "final"}
        body = "data = codec.parse('sample')\nanswer = codec.dumps(data)\nprint(answer)"
        row = self.draft(body, "codec.parse('sample')", 1, expected)
        self.assertIsNone(row["expected"])
        self.assertIn("intermediate", row["mapping"])
        for other in ("print(data)", "nextval = codec.parse('other')", "data = codec.parse(4)"):
            self.assertEqual(
                self.draft(body.splitlines()[0] + "\n" + other, "codec.parse('sample')", 1, expected)[
                    "expected"
                ],
                expected,
            )

    def test_grouped_inputs_keep_their_own_observation(self):
        call = "codec.fetch('hello', codec='ascii')"
        first = self.draft(LOOP, call, '"hello"')
        self.assertEqual(first["call"], call + "[0]")
        self.assertEqual(first["expected"], {"status": "ok", "value": "hello"})
        second = self.draft(LOOP, call.replace("hello", "other"), '"other"')
        self.assertIsNone(second["expected"])
        self.assertEqual(second["call"], "codec.fetch('other', codec='ascii')[0]")
        for variant in (
            LOOP.replace("`hello`", "`other`"),
            LOOP.replace("spacing\n-", "spacing or fail\n-"),
            LOOP + "- (one) `something`\n",
            LOOP.replace("# (two)", "# (one)"),
        ):
            self.assertIsNone(self.draft(variant, call, '"hello"')["expected"])

    def test_refuse_a_sibling_or_complex_loop(self):
        call = "codec.fetch('hello', codec='ascii')"
        for variant, slot in (
            (LOOP, '"other"'),
            (LOOP.replace("other", "hello"), '"hello"'),
            (LOOP.replace("ascii", "latin1"), '"hello"'),
            (LOOP.replace("print(", "code = edit(code)\n    print("), '"hello"'),
            (LOOP.replace("print(", "print = log\n    print("), '"hello"'),
            (LOOP.replace("import codec", "from vendor import *"), '"hello"'),
            (LOOP.replace("[0]", "[1]"), '"hello"'),
            (LOOP.replace("fetch(code,", "fetch('hello',"), '"hello"'),
        ):
            with self.subTest(variant=variant):
                self.assertEqual(self.draft(variant, call, slot)["call"], call)
        typed = LOOP.replace('"hello"', "True")
        self.assertEqual(
            self.draft(typed, call.replace("'hello'", "1"), "True")["call"], call.replace("'hello'", "1")
        )

    def test_copy_is_a_partial_contract(self):
        call = "codec.parse('cake')"
        found = self.draft(COPY, call, "sample =")
        self.assertEqual(found["call"], "type(copy.deepcopy(codec.parse('cake'))).__name__")
        self.assertEqual(found["expected"], {"status": "ok", "value": "dict"})
        self.assertIn("nested", found["mapping"])
        for variant in (
            COPY.replace("import copy", "import vendor as copy"),
            COPY.replace("import copy", "from other import *\nimport copy"),
            COPY.replace("deepcopy(sample)", "deepcopy(other)"),
            COPY.replace("copy.deepcopy(sample)", "sample.clear()\ncopy.deepcopy(sample)"),
            COPY.replace("import copy", "import copy\ncopy = fake"),
        ):
            self.assertEqual(self.draft(variant, call, "sample =")["call"], call)
        uncertain = self.draft(COPY.replace("The dictionary", "Maybe the dictionary"), call, "sample =")
        self.assertIsNone(uncertain["expected"])

    def test_printed_class_needs_a_matching_explicit_expectation(self):
        call = "codec.read('amy')"
        found = self.draft(TYPE, call, "'amy'")
        self.assertEqual(found["call"], "type(codec.read('amy')).__name__")
        self.assertEqual(found["expected"], {"status": "ok", "value": "Account"})
        for variant in (
            TYPE.replace("expected: Account", "expected: Other"),
            TYPE.replace("type(user)", "type(item)"),
            TYPE.replace("not isinstance", "isinstance"),
            TYPE.replace("isinstance(user", "isinstance(friend"),
            TYPE.replace("user = codec.read(item)", "user = other(item)"),
        ):
            self.assertEqual(self.draft(variant, call, "'amy'")["call"], call)

    def test_labelled_json_and_printed_text(self):
        call = "codec.read(3)"
        report = call + "\n\n## Expected output\n```json\n[true, 2]\n```"
        item = self.draft(report, call, 1)
        self.assertEqual(item["expected"], {"status": "ok", "value": [True, 2]})
        printed = f"print({call})\n## Expected output\n```text\n003\n```"
        item = self.draft(printed, call, 1)
        self.assertEqual(item["expected"], {"status": "ok", "value": "003"})
        self.assertEqual(item["call"], "str(codec.read(3))")
        for example in (report, printed):
            for bad in (
                example.replace("Expected", "Observed"),
                example.replace("Expected", "Actual"),
                example + "\n## Expected output\n```json\n0\n```",
            ):
                self.assertIsNone(self.draft(bad, call, 1)["expected"])

    def test_disposable_reader_fails_conservatively(self):
        body = LOSSLESS + "\n" + ROUND
        from workbench import bindings

        source = bindings.inspect(body)
        row = {"expected": None, "line": 2, "basis": ""}
        for output in (
            b"{}",
            b'{"method":"identity","basis":"not in input","expected":{"status":"ok","value":1}}',
            b'{"method":"invented","basis":"round","expected":null}',
            b"NaN",
        ):
            proc = subprocess.CompletedProcess([], 0, stdout=output)
            with patch.object(guided.subprocess, "run", return_value=proc):
                self.assertIsNone(guided._read(body, source, ROUND, row))
        with patch.object(guided.subprocess, "run", side_effect=subprocess.TimeoutExpired("", 3)):
            self.assertIsNone(guided._read(body, source, ROUND, row))

    @unittest.skipUnless(
        os.getenv("STILLBROKEN_TEST_BOX") in ("macos", "docker", "podman"), "Choose an isolated runner"
    )
    def test_approved_round_trip_test_is_replayed(self):
        fixed = snap(SOURCE.replace(b"value.strip()", b"value"))
        plan = guided.investigate(self.project, {"body": LOSSLESS + "\n" + ROUND})["plan"]
        result = projections.run(
            self.project, fixed, plan["spec"], plan["expected"], backend=os.environ["STILLBROKEN_TEST_BOX"]
        )
        self.assertEqual(result["verdict"], "changed_to_expected")
        self.assertTrue(result["test"]["verified"])
