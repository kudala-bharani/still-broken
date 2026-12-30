"""Live validation of examples that cannot be reproduced by a fresh literal call."""

from collections import Counter
import copy
import subprocess
import unittest
from unittest.mock import patch

from workbench import index, paired_planner, state_guard

LOOM = b"""class Box:
    def __init__(self, start):
        self.start = start

    def read(self):
        return self.start

def size(rows):
    return len(rows)
"""


def proposal(line, call="loom.Box(0).read()"):
    return dict(
        line=line, call=call, expected={"status": "ok", "value": 0}, symbol={"name": "loom.Box.read"}
    )


def answer(line):
    return dict(plan=proposal(line), alternatives=[], events=[], reason=None, question=None)


class StateGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skipped = Counter()
        files = index._plan("sample", {"loom.py": len(LOOM)}, skipped)
        cls.snapshot = index._snapshot("sample", files, {"loom.py": LOOM}, skipped)

    def test_hook_between_constructor_and_read(self):
        report = {
            "body": "```py\nimport loom\nbox = loom.Box(0)\ninitialize_counter(box)\nassert box.read() == 0\n```"
        }
        original = paired_planner.investigate(self.snapshot, report)
        self.assertEqual(original["plan"]["call"], "loom.Box(0).read()")
        self.assertEqual(original["plan"]["expected"], {"status": "ok", "value": 0})
        before = copy.deepcopy(original)
        with patch("ast.parse", side_effect=AssertionError("host parser")):
            value = state_guard.protect(original, report)
        self.assertEqual(original, before)
        self.assertIsNone(value["plan"])
        self.assertEqual(value["alternatives"], [])
        self.assertEqual(value["reason"], "context")
        self.assertIn("standalone", value["question"])
        self.assertNotIn("draft", value)
        self.assertNotIn("suggestion", value)
        self.assertEqual(value["events"][-1], dict(stage="abstain", detail=value["question"]))
        self.assertFalse({"validate", "evidence", "review"} & {e["stage"] for e in value["events"]})

    def test_dropped_observation_does_not_turn_setup_into_a_test(self):
        for final in (
            "box.reset()\nassert box.read() == 0",
            "initialize_counter(box)\nwith pytest.raises(ValueError):\n    box.read()",
        ):
            with self.subTest(final=final):
                report = {"body": f"```py\nimport loom\nbox = loom.Box(0)\n{final}\n```"}
                original = paired_planner.investigate(self.snapshot, report)
                self.assertEqual(original["plan"]["call"], "loom.Box(0)")
                self.assertIsNone(state_guard.protect(original, report)["plan"])

    def test_mutable_argument_hidden_in_a_container(self):
        report = {"title": "Row count", "body": "rows = [0]\nmutate([rows])\nassert loom.size(rows) == 1"}
        original = paired_planner.investigate(self.snapshot, report)
        self.assertEqual(original["plan"]["call"], "loom.size([0])")
        self.assertIsNone(state_guard.protect(original, report)["plan"])

    def test_constructor_itself_can_consume_fresh_arguments(self):
        report = {"body": "```py\nrows = [0]\nbox = loom.Box(rows)\nassert box.read() == [0]\n```"}
        original = paired_planner.investigate(self.snapshot, report)
        self.assertEqual(original["plan"]["call"], "loom.Box([0]).read()")
        self.assertIs(state_guard.protect(original, report), original)

    def test_replacement_not_the_original_constructor_supplies_the_method(self):
        report = {
            "title": "Unexpected result",
            "body": (
                "An example\n\n```py\nimport loom\nrows = {'x': 5}\nobj = loom.Box(rows)\n"
                "obj = from_cache()\ncount = obj.read()\n```\n\nI expected `2`."
            ),
        }
        original = paired_planner.investigate(self.snapshot, report)
        self.assertEqual(original["plan"]["line"], 8)
        self.assertEqual(original["plan"]["call"], "loom.Box({'x': 5})")
        guarded = state_guard.protect(original, report)
        self.assertIsNone(guarded["plan"])
        self.assertIn("changed", guarded["question"])

    def test_replaced_receiver_and_aliases_at_either_citation(self):
        for tail in (
            "current = lookup()\nanswer = current.read()",
            "current: Item = cache.fetch()\nalias = current\nprint(alias.read())",
            "current = other\nassert current.read() == 0",
            "current = lookup()\ncurrent = other\nprint(current.read())",
            "current = loom.Box(2)\nprint(current.read())",
        ):
            report = {"body": "current = loom.Box(0)\n" + tail}
            for line in (1, report["body"].count("\n") + 1):
                with self.subTest(tail=tail, line=line):
                    self.assertIsNone(state_guard.protect(answer(line), report)["plan"])

    def test_missing_argument_is_not_the_string_spelling_its_name(self):
        for start, text in (
            ("import loom", "item = loom.Box(data)"),
            ("from loom import Box as Crate", "item = Crate(data)"),
            ("import loom", "item = loom.Box(start=data)"),
            ("import loom", "item = loom.Box({'key': [data]})"),
            ("alias = data", "item = loom.Box(alias)"),
        ):
            report = {
                "title": "Unexpected result",
                "body": f"An example\n\n```py\n{start}\n{text}\ncount = item.read()\n```",
            }
            for line in (7, 8):
                with self.subTest(line=line, text=text):
                    original = answer(line)
                    original["plan"]["call"] = "loom.Box('data').read()"
                    with patch("ast.parse", side_effect=AssertionError("No host parsing")):
                        guarded = state_guard.protect(original, report)
                    self.assertIsNone(guarded["plan"])
                    self.assertIn("input", guarded["question"])
                    self.assertEqual(guarded["reason"], "context")

    def test_missing_values_in_direct_calls_and_method_arguments(self):
        for body, call in (
            ("n = loom.size(rows)", "loom.size('rows')"),
            ("n = loom.size([rows])", "loom.size(['rows'])"),
            ("loom.Box(0).read(key)", "loom.Box(0).read('key')"),
            ("item = loom.Box(0)\nitem.read(key=missing)", "loom.Box(0).read(key='missing')"),
        ):
            with self.subTest(body=body):
                original = answer(body.count("\n") + 1)
                original["plan"] = dict(line=original["plan"]["line"], call=call, expected=None)
                self.assertIsNone(state_guard.protect(original, {"body": body})["plan"])

    def test_keep_real_strings_and_independent_observations(self):
        for body, call, line in (
            ("item = loom.Box('data')\nitem.read()", "loom.Box('data').read()", 1),
            ("data = 'data'\nitem = loom.Box(data)\nitem.read()", "loom.Box('data').read()", 3),
            ("data = 'data'\nalias = data\nitem = loom.Box(alias)", "loom.Box('data')", 3),
            ("item = loom.Box(0)\nitem = lookup()\nother.read()", "loom.Box(0)", 1),
            ("item = loom.Box(0)\nsaved = item\nitem = lookup()\nsaved.read()", "loom.Box(0).read()", 1),
            ("item = loom.Box(0)\nitem = lookup()\nitem.read()", "loom.lookup().read()", 3),
            ("item = loom.Box(0)\nitem = loom.Box(1)\nitem.read()", "loom.Box(1).read()", 3),
            (
                "item = loom.Box(0)\nassert item.read() == 0\nitem = lookup()\nitem.read()",
                "loom.Box(0).read()",
                2,
            ),
            (
                "other = loom.Box(data)\nitem = loom.Box('data')\nitem.read()",
                "loom.Box('data').read()",
                3,
            ),
            ("helper(data); item = loom.Box('data')", "loom.Box('data').read()", 1),
            ("item = loom.Box(0)\nitem = lookup()\n```py\nitem.read()\n```", "loom.Box(0)", 1),
        ):
            with self.subTest(body=body):
                original = answer(line)
                original["plan"]["call"] = call
                self.assertIs(state_guard.protect(original, {"body": body}), original)

    def check_last(self, body, *, blocked):
        original = answer(body.count("\n") + 1)
        value = state_guard.protect(original, {"body": body})
        if blocked:
            self.assertIsNone(value["plan"])
            self.assertIn("changed", value["question"])
        else:
            self.assertIs(value, original)

    def test_mutations_and_escape_through_another_name(self):
        for step in (
            "configure(item)",
            "result = plugin.initialize(target=item)",
            "unrelated = helper({'key': item})",
            "holder = [item]\nconfigure(holder)",
            "holder = {}\nholder['current'] = item\nconfigure(holder)",
            "ctx.current = item\nconfigure(ctx)",
            "def setup():\n    configure(item)\nsetup()",
            "setup = lambda: configure(item)\nsetup()",
            "item.reset()",
            "item.field = 1",
            "item.data[0] += 1",
            "item[0] = 1",
            "del item.field",
            "del item[0]",
            "item += [1]",
            "item = item.update()",
            "configure(item)\ncopy = box",
            "if enabled:\n    configure(item)",
        ):
            with self.subTest(step=step):
                body = f"box: Box = loom.Box(0)\nother = box\nitem = other\n{step}\nassert box.read() == 0"
                self.check_last(body, blocked=True)

    def test_ordinary_function_arguments_and_derived_values(self):
        for body in (
            "rows = [1]\nmutate(rows)\nassert loom.size(rows) == 0",
            "rows = [1]\nitems = rows\nitems.clear()\nassert loom.size(rows) == 0",
            "rows = {'x': 1}\ndel rows['x']\nassert loom.size(rows) == 0",
            "rows = ([1],)\nmutate(rows)\nassert loom.size(rows) == 0",
            "rows = [1]\nmutate(rows)\nbox = loom.Box(rows)\nassert box.read() == 0",
            "rows = [1]\nbox = loom.Box(rows)\nmutate(rows)\nassert box.read() == 0",
            "box = loom.Box(0)\nmutate(box)\nresult = box.read()\nassert result == 0",
            "box = loom.Box(0); mutate(box); assert box.read() == 0",
            "box = loom.Box(0)\nmutate(\n    box\n)\nassert box.read() == 0",
            "def test_box():\n    box = loom.Box(0)\n    mutate(box)\n    assert box.read() == 0",
            ">>> box = loom.Box(0)\n>>> mutate(box)\n>>> assert box.read() == 0",
        ):
            with self.subTest(body=body):
                self.check_last(body, blocked=True)

    def test_unrelated_steps_are_not_mutations(self):
        for step in (
            "raise SystemExit('report syntax must never run')",
            "mutate(other)",
            "mutate('box')",
            "log(len(box))",
            "# mutate(box)",
            "print(box)",
            "item = box\nitem = loom.Box(2)\nmutate(item)",
            "mutate(box)\nbox = loom.Box(0)",
            "def later():\n    mutate(box)",
            "later = lambda: mutate(box)",
            "def later(box):\n    mutate(box)\nlater(other)",
            "def later():\n    box = other\n    mutate(box)\nlater()",
        ):
            with self.subTest(step=step):
                self.check_last(f"box = loom.Box(0)\n{step}\nassert box.read() == 0", blocked=False)

    def test_independent_fragments_and_outputs(self):
        for body in (
            "box = loom.Box(0)\nmutate(box)\nassert loom.Box(0).read() == 0",
            "box = loom.Box(0)\nmutate(box)\nother(box); assert loom.Box(0).read() == 0",
            "box = loom.Box(0)\nmutate(box)\nassert loom.size([]) == 0",
            "value = 0\nmutate(value)\nassert loom.Box(value).read() == 0",
            ">>> box = loom.Box(0)\nmutate(box)\n>>> assert box.read() == 0",
            "In [1]: box = loom.Box(0)\nmutate(box)\nIn [2]: assert box.read() == 0",
            "```py\nbox = loom.Box(0)\nmutate(box)\n```\n\n```py\nassert box.read() == 0",
            "box = loom.Box(0)\nmutate(box)\n\nAnother independent example:\nassert box.read() == 0",
            "box = loom.Box(0)\n<!-- mutate(box) -->\nassert box.read() == 0",
        ):
            with self.subTest(body=body):
                self.check_last(body, blocked=False)

    def test_title_is_not_setup_for_the_body(self):
        report = {"title": "box = loom.Box(0); mutate(box)", "body": "assert box.read() == 0"}
        original = answer(3)
        self.assertIs(state_guard.protect(original, report), original)

    def test_later_calls_do_not_reject_an_earlier_observation(self):
        report = {"body": "box = loom.Box(0)  # should raise here\nbox.unwrap()\nbox.read()"}
        original = answer(1)
        original["plan"] = dict(line=1, call="loom.Box(0)", expected=None)
        self.assertIs(state_guard.protect(original, report), original)

    def test_filter_only_the_unsafe_alternative(self):
        report = {
            "body": "box = loom.Box(0)\nmutate(box)\nassert box.read() == 0\nassert loom.size([]) == 0"
        }
        original = answer(4)
        original["plan"]["call"] = "loom.size([])"
        original["alternatives"] = [proposal(3)]
        value = state_guard.protect(original, report)
        self.assertEqual(value["plan"], original["plan"])
        self.assertEqual(value["alternatives"], [])
        self.assertEqual(len(original["alternatives"]), 1)

    def test_keep_an_independent_alternative_without_choosing_it(self):
        report = {
            "body": "box = loom.Box(0)\nmutate(box)\nassert box.read() == 0\nassert loom.size([]) == 0"
        }
        original = paired_planner.investigate(self.snapshot, report)
        self.assertIsNone(original["plan"])
        self.assertEqual(len(original["alternatives"]), 2)
        value = state_guard.protect(original, report)
        self.assertIsNone(value["plan"])
        self.assertEqual([row["call"] for row in value["alternatives"]], ["loom.size([])"])

    def test_rejecting_a_primary_does_not_substitute_an_alternative(self):
        report = {
            "body": "box = loom.Box(0)\nmutate(box)\nassert box.read() == 0\nassert loom.size([]) == 0"
        }
        original = answer(3)
        original["alternatives"] = [proposal(4, "loom.size([])")]
        value = state_guard.protect(original, report)
        self.assertIsNone(value["plan"])
        self.assertEqual(value["alternatives"], [])

    def test_parser_failure_never_approves_a_guess(self):
        report = {"body": "box = loom.Box(0)\nmutate(box)\nassert box.read() == 0"}
        original = answer(3)
        original.update(draft={"test": "unsafe"}, suggestion={"call": "unsafe"})
        with patch.object(
            state_guard.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 3)
        ):
            value = state_guard.protect(original, report)
        self.assertIsNone(value["plan"])
        self.assertIn("verify", value["question"])
        self.assertNotIn("draft", value)
        self.assertNotIn("suggestion", value)


if __name__ == "__main__":
    unittest.main()
