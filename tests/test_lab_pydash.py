"""The pydash reader proposes inert literals and the worker validates them again."""

from __future__ import annotations

import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from stillbroken.lab import pydash_cases as cases
from stillbroken.lab.contract import encode
from stillbroken.lab.unavailable import Unavailable
from stillbroken.runner._pins import wheel_dir


def call(name, *args, **kwargs):
    return {"function": name, "args": list(args), "kwargs": kwargs}


class ReaderTests(unittest.TestCase):
    def checked(self, text, count=1):
        proposals = cases.infer(text)
        self.assertEqual(len(proposals), count)
        for item in proposals:
            self.assertTrue(item["summary"] and item["limit"])
            evidence = item["evidence"] + ([item["expected"]["evidence"]] if "expected" in item else [])
            self.assertTrue(all(q and q in text for q in evidence))
            self.assertLessEqual(sum(map(len, evidence)), 1536)
            self.assertLessEqual(len(encode(item["spec"])), 4096)
            cases.validate(json.loads(encode(item["spec"])))
        return proposals

    def test_imports_aliases_multiline_and_keywords(self):
        report = """An option is ignored.
```python
import pydash as lib
pairs = {
    'z': 6,
    'a': 2,
}
assert lib.includes(pairs, 6, from_index=-1) is False
from pydash.strings import number_format as nf
nf(1234, order_separator="::")
# Actual: '1::234'
# Expected: '1234'
```"""
        contains, fmt = self.checked(report, 2)
        self.assertEqual(contains["spec"], call("includes", {"z": 6, "a": 2}, 6, from_index=-1))
        self.assertEqual(list(contains["spec"]["args"][0]), ["z", "a"])
        self.assertIs(contains["expected"]["value"], False)
        self.assertEqual(fmt["spec"], call("number_format", 1234, order_separator="::"))
        self.assertEqual(fmt["expected"]["value"], "1234")

    def test_identity_proposal_uses_only_the_reported_existing_container(self):
        report = (
            "from pydash.objects import merge as combine\n"
            "base = {'record': {'active': False}}\n"
            "copy = combine({}, base)\n"
            "copy['record']['active'] = True\n"
            "assert base['record']['active'] == copy['record']['active']"
        )
        row = self.checked(report)[0]
        self.assertEqual(
            row["spec"],
            {**call("merge", {}, {"record": {"active": False}}), "observe": {"shared_key": "record"}},
        )
        self.assertNotIn("expected", row)
        self.assertIn("copy['record']['active'] = True", row["evidence"])
        self.assertIn("identity", row["limit"])
        self.assertNotIn("copy", str(row["spec"]))
        self.assertNotIn("True", str(row["spec"]))
        plain = self.checked(report.split("copy['record']")[0])[0]
        self.assertNotIn("observe", plain["spec"])

    def test_identity_checks_work_in_both_directions_and_repl(self):
        setup = ">>> source = {'values': [1, 2]}\n>>> dest = pydash.merge({}, source)\n"
        row = self.checked(setup + ">>> assert source['values'] is not dest['values']")[0]
        self.assertIs(row["expected"]["value"], False)
        self.assertEqual(row["spec"]["observe"], {"shared_key": "values"})
        row = self.checked(setup + ">>> assert dest['values'] is source['values']")[0]
        self.assertIs(row["expected"]["value"], True)
        row = self.checked(setup + ">>> source['values'][0] = 5\n>>> assert dest['values'][0] == 1")[0]
        self.assertEqual(row["spec"]["observe"], {"shared_key": "values"})
        self.assertNotIn("expected", row)

    def test_interactive_comparisons_supply_no_asserted_target(self):
        setup = ">>> src = {'entry': [5]}\n>>> out = pydash.defaults_deep({}, src)\n"
        for comparison in (
            ">>> out['entry'] is src['entry']",
            ">>> print(src['entry'] is not out['entry'])",
        ):
            with self.subTest(comparison=comparison):
                row = self.checked(setup + comparison)[0]
                self.assertEqual(row["spec"]["observe"], {"shared_key": "entry"})
                self.assertNotIn("expected", row)

    def test_post_merge_mutation_invalidates_dependent_inputs(self):
        setup = (
            "src = {'entry': [5]}\nout = pydash.merge({}, src)\n"
            "out['entry'][0] = 6\nassert src['entry'][0] == 5\n"
            "pydash.get(src, 'entry[0]')"
        )
        self.assertEqual(self.checked(setup)[0]["spec"]["observe"], {"shared_key": "entry"})

    def test_declines_unsupported_ownership_instead_of_returning_an_unrelated_copy(self):
        setup = "src = {'node': {'k': 3}, 'label': 'test'}\ncopy = pydash.merge({}, src)\n"
        cases_to_decline = (
            "assert copy['missing'] is src['missing']",
            "assert copy['node'] is src['label']",
            "assert copy['node'] is unknown['node']",
            "assert copy['_hidden'] is src['_hidden']",
            "assert copy['node.k'] is src['node.k']",
            "assert copy['label'] is src['label']",
            "assert copy['node']['k'] is src['node']['k']",
            "assert copy.node is src.node",
            "copy['node']['k'] = action()\nassert src['node']['k'] == 3",
            "copy['node'].update({'k': 2})\nassert src['node']['k'] == 3",
            "copy['node']['k'] = 2\nassert src['node']['k'] == 17",
            "copy['node']['k'] = 2\nassert src['bad']['k'] == 3",
            "copy['node']['new'] = 2\nassert src['node']['new'] == 2",
            "copy['node']['k'] = 3\nassert src['node']['k'] == 3",
        )
        for check in cases_to_decline:
            with self.subTest(check=check):
                self.assertEqual(cases.infer(setup + check), [])

    def test_list_selections_and_legacy_variadic_identity(self):
        rows = self.checked(
            "```javascript\n_.pick([5,6], 1)\n```\n"
            "from pydash import objects as obj\n"
            "obj.pick([5,6], 0)\n"
            "obj.invert([5,6])\n"
            "obj.omit([5,6], lambda item, *others: item)\n"
            "obj.omit_by([0,5], lambda n: n)",
            4,
        )
        self.assertEqual(rows[0]["spec"], call("pick", [5, 6], 0))
        self.assertEqual(rows[1]["spec"], call("invert", [5, 6]))
        self.assertEqual(rows[2]["spec"], call("omit", [5, 6], {"$fn": "first_arg"}))
        self.assertIn("selector", rows[2]["limit"])
        self.assertEqual(rows[3]["spec"], call("omit_by", [0, 5], {"$fn": "identity"}))
        for line in (
            "pydash.pairs([4,5])",
            "pydash.omit([1], lambda x,*args: args[0])",
            "pydash.omit([1], lambda x,*args: x+1)",
            "pydash.pick([2], True)",
            "pydash.pick([2], 1)",
            "pydash.pick([2], -1)",
            "pydash.pick([2], range(1))",
            "pydash.omit([1], '0')",
            "pydash.pick([2], 'node.k')",
            "pydash.invert(['_hidden'])",
        ):
            with self.subTest(line=line):
                self.assertEqual(cases.infer(line), [])

    def test_an_optional_feature_illustration_is_not_a_bug_reproduction(self):
        note = "Should we discuss this behavior?\npydash.slugify('two words')\nMaybe adding an optional parameter would help."
        self.assertFalse(cases.infer(note))
        self.checked("Regression with spaces\n" + note)

    def test_only_direct_literal_expectations(self):
        rows = self.checked(
            'import pydash as p\nassert p.substr_right("a.b", ".") == "b"\n'
            'p.prune("abc def", 3)  # expected: "abc"\n'
            "p.floor(0.51, 2) # actual: 0.5\n"
            "assert p.ceil(1.09, 2) == compute_answer()",
            4,
        )
        self.assertEqual([r.get("expected", {}).get("value") for r in rows], ["b", "abc", None, None])

    def test_importable_prose_and_binding_order(self):
        example = "from __future__ import annotations\nfirst = 2\nlast = 6\nCalling pydash.chunk([last, first], 1) gives two groups."
        plan = self.checked(example)[0]
        self.assertEqual(plan["spec"], call("chunk", [6, 2], 1))
        self.assertEqual(plan["evidence"][:2], ["last = 6", "first = 2"])

    def test_read_only_container_and_tuple_shapes_survive_serialization(self):
        plans = self.checked(
            "from types import MappingProxyType as Frozen\n"
            "scores = Frozen({'a': {'x': 3}, 'b': {'x': 2}})\n"
            "assert pydash.order_by(scores, ['x']) == [{'x': 2}, {'x': 3}]\n"
            "pydash.index_of(range(1, 9, 2), 3)\n"
            "pydash.zip_with((4, 5), [6, 7])\n# expected: [(4, 6), (5, 7)]",
            3,
        )
        self.assertEqual([p["spec"]["args"][0]["$kind"] for p in plans], ["proxy", "range", "tuple"])
        self.assertEqual(plans[2]["expected"]["value"][0], {"$kind": "tuple", "data": [4, 6]})

    def test_callback_shapes_are_labels_only(self):
        plans = self.checked(
            "from pydash import is_equal_with, reduce_right\n"
            "fallback = lambda a, b: None\n"
            "is_equal_with({}, {}, fallback)\n"
            "reduce_right({'a':'x','b':'y'}, lambda acc, item: acc + item, '')\n"
            "def compare(a, b):\n    raise RuntimeError('missing comparator')\n"
            "pydash.is_match_with([2], [2], compare)",
            3,
        )
        self.assertEqual(
            [p["spec"]["args"][i]["$fn"] for p, i in zip(plans, (2, 1, 2))], ["fallback", "plus", "raise"]
        )
        for p in plans:
            self.assertNotIn("lambda", str(p["spec"]))
            self.assertNotIn("RuntimeError", str(p["spec"]))

    def test_small_named_callbacks_and_containers(self):
        candidates = self.checked(
            """import pydash as lib
from types import SimpleNamespace
item = SimpleNamespace(temperature=8)
def normalize(v, *unused):
    return v * 3 if isinstance(v, int) else None
lib.clone_deep_with(item, normalize)
def adjust(val, *, step):
    return val + step
increase = lib.partial_right(adjust, step=4)
lib.map_([2, 3], increase)
class Reverse:
    def __bool__(self):
        return False
    def __call__(self, a, b):
        return b - a
comparison = Reverse()
lib.sort([5, 2, 4], comparator=comparison)
""",
            3,
        )
        clone, mapping, ordering = [p["spec"] for p in candidates]
        self.assertEqual(clone["args"][0], {"$kind": "namespace", "data": {"temperature": 8}})
        self.assertEqual(clone["args"][1], {"$fn": "scale_int", "factor": 3})
        self.assertEqual(mapping["args"][1], {"$fn": "partial_add", "increment": 4, "right": True})
        self.assertEqual(ordering["kwargs"]["comparator"], {"$fn": "false_descending"})
        for p in candidates:
            for word in ("def ", "lambda", "class ", "return "):
                self.assertNotIn(word, str(p["spec"]))

    def test_builtin_and_dash_aliases_are_not_implicit(self):
        plans = self.checked(
            "from pydash import _ as lib\nlib.map(['b', 'aa'], len)\n"
            "lib.filter([0, 1, 2], lambda v: v % 2 == 0)\n"
            "import pydash as pd; pd.floor(1.09, 2)",
            3,
        )
        self.assertEqual([p["spec"]["function"] for p in plans], ["map_", "filter_", "floor"])
        self.assertEqual(cases.infer("import pydash as p\np.map([1], bool)"), [])
        self.assertEqual(cases.infer("from pydash import _\nlen = custom\n_.map([1], len)"), [])

    def test_four_distinct_in_source_order(self):
        rows = self.checked(
            "import pydash as p\n" + "\n".join(f"p.chunk([2, 3], {k})" for k in (1, 1, 3, 2, 6, 4)), 4
        )
        self.assertEqual([x["spec"]["args"][1] for x in rows], [1, 3, 2, 6])

    def test_submodule_ownership_and_console_aliases(self):
        proposals = self.checked(
            "In [1]: import pydash.numerical as math_ops\n"
            "In [2]: print(math_ops.multiply(multiplier=0, multiplicand=7) == 0)\n"
            "In [3]: from other import multiply\n"
            "In [4]: multiply(3, 5)\n"
            ">>> from pydash import objects as fields\n"
            ">>> fields.get({'f': {'ok': True}}, 'f.ok')\n"
            ">>> import pydash as lib\n"
            ">>> lib.collections.order_by([{'rank': None}], ['rank'])\n"
            ">>> lib.collections.multiply(9, 5)\n"
            ">>> lib.py_.map([4, 7], abs)",
            4,
        )
        self.assertEqual(proposals[0]["spec"], call("multiply", multiplier=0, multiplicand=7))
        self.assertEqual(proposals[1]["spec"], call("get", {"f": {"ok": True}}, "f.ok"))
        self.assertEqual(proposals[2]["spec"], call("order_by", [{"rank": None}], ["rank"]))
        self.assertEqual(proposals[3]["spec"]["function"], "map_")

    def test_missing_field_takes_precedence_over_satisfied_control(self):
        report = (
            "This is fine:\n```py\nfrom pydash.objects import (\n get as read,\n)\n"
            "data = {'Outer': [{'key': 3}]}\nread(data, 'Outer[0].key', False)\n```\n"
            "However, this one fails:\n```py\nread(data, 'outer[0].key', False)\n```"
        )
        broken, control = self.checked(report, 2)
        self.assertEqual(broken["spec"]["args"][1], "outer[0].key")
        self.assertEqual(control["spec"]["args"][1], "Outer[0].key")
        self.assertIn("data = {'Outer': [{'key': 3}]}", broken["evidence"])

    def test_nested_exception_case_precedes_scalar_control(self):
        nested, scalar = self.checked(
            "def compare(left, right):\n    raise RuntimeError('broken')\n"
            "pydash.is_match_with(4, 4, compare)\n"
            "pydash.is_match_with([4], [4], compare)",
            2,
        )
        self.assertEqual(nested["spec"]["args"][0], [4])
        self.assertIn("RuntimeError", nested["summary"])
        self.assertEqual(scalar["spec"]["args"][0], 4)

    def test_repl_traceback_lifts_failure_above_other_examples(self):
        rows = self.checked(
            ">>> py_.order_by([{'key': 1}], ['key'])\n[{'key': 1}]\n"
            ">>> py_.order_by([{'key': 1}], 'key')\nTraceback (most recent call last):\n"
            "TypeError: unexpected key\n"
            ">>> py_.order_by([{'val': 1}], ['val'])\n[{'val': 1}]",
            3,
        )
        self.assertEqual(rows[0]["spec"]["args"][1], "key")

    def test_partial_control_is_included_only_with_its_own_assertion(self):
        report = (
            "def add(v, *, delta):\n    return v + delta\n"
            "f = pydash.partial(add, delta=4)\n"
            "assert f(3) == 7\n"
            "pydash.map_(collection=[5], iteratee=f)"
        )
        row = self.checked(report)[0]
        self.assertEqual(row["spec"]["observe"], {"direct": 3})
        self.assertIn("assert f(3) == 7", row["evidence"])
        self.assertNotIn("expected", row)
        self.assertNotIn("observe", self.checked(report.replace("assert f", "assert g"))[0]["spec"])

    def test_original_list_and_direct_return_have_distinct_semantics(self):
        original, direct = self.checked(
            "numbers = [True, 1]\n"
            "pydash.pull_all_by(numbers, [1], type)\n# expected [True]\n"
            "assert pydash.pull_all_by([1, True], [1], type) == [True]",
            2,
        )
        self.assertEqual(original["spec"]["observe"], "array")
        self.assertEqual(original["expected"]["value"], [True])
        self.assertNotIn("observe", direct["spec"])

    def test_mapping_view_default_factory_and_path_representations(self):
        proposals = self.checked(
            "from collections import defaultdict as table\n"
            "values = table(dict)\n"
            "py_.get(values, 8, 'absent')\n"
            "data = {'a': [3]}\n"
            "pydash.get(data, ('a', 0))\npydash.get(data, ['a', 0])\n"
            "pydash.find(data.values(), bool)",
            4,
        )
        read, pair, sequence, view = [p["spec"] for p in proposals]
        self.assertEqual(read["observe"], "mapping")
        self.assertEqual(read["args"][0], {"$kind": "defaultdict", "factory": "dict", "data": {}})
        self.assertEqual(pair["args"][1], {"$kind": "tuple", "data": ["a", 0]})
        self.assertEqual(sequence["args"][1], ["a", 0])
        self.assertEqual(view["args"][0], {"$kind": "dict_values", "data": {"a": [3]}})

    def test_known_constructors_and_controlled_callbacks(self):
        rows = self.checked(
            "pydash.pick({'f': lambda: 2}, 'f')\n"
            "pydash.clone_deep_with('abc', lambda s: None)\n"
            "pydash.conforms({'label.x': lambda value: value == 4})({'label.x': 4})\n"
            "pydash.pick_by({'name.x': 'hi'}, lambda v, k: True)",
            4,
        )
        self.assertEqual(rows[0]["spec"]["args"][0]["f"], {"$fn": "constant", "value": 2})
        self.assertEqual(rows[1]["spec"]["args"][1], {"$fn": "none"})
        self.assertEqual(rows[2]["spec"]["args"][0]["label.x"], {"$fn": "equals", "value": 4})
        self.assertEqual(rows[3]["spec"]["args"][1], {"$fn": "true"})

    def test_bounded_iterators_and_nonreflective_projections(self):
        rows = self.checked(
            "pydash.take_while((v for v in [2, 4, 1]), lambda x: x % 2 == 0)\n"
            "pydash.find(iter([4, 3, 2]), lambda x: x == 3)\n"
            "pydash.group_by([{'x': 2}], lambda v: v['x'])\n"
            "pydash.map_([{'flag': True}], lambda v: v.get('flag'))",
            4,
        )
        self.assertEqual(rows[0]["spec"]["args"][0]["$kind"], "generator")
        self.assertEqual(rows[1]["spec"]["args"][0]["$kind"], "iterator")
        self.assertEqual(rows[2]["spec"]["args"][1], {"$fn": "item", "key": "x"})
        self.assertEqual(rows[3]["spec"]["args"][1], {"$fn": "get", "key": "flag"})

    def test_fenced_and_repeated_expectations(self):
        report = (
            "```python\npydash.omit({'outer': {'key': 2}}, 'outer.key')\n```\n"
            '### expected\n```json\n{"outer": {}}\n```\n'
            "pydash.pick_by({'a': 1, 'b': 0})\n"
            "Expected behaviour: `pydash.pick_by({'a': 1, 'b': 0})` will return `{'a': 1}`"
        )
        omit, pick = self.checked(report, 2)
        self.assertEqual(omit["expected"]["value"], {"outer": {}})
        self.assertEqual(pick["expected"]["value"], {"a": 1})

    def test_declines_shadowed_names_and_workaround_only_examples(self):
        for report in (
            "items = [1, 2]\nalias = items\nalias.pop()\npydash.chunk(items, 2)",
            "import pydash as py\nimport other as py\npy.objects.get({'ok': 1}, 'ok')",
            "import pydash.objects as obj\nobj.slugify('test')",
            "from pydash.strings import get\nget({'ok': True}, 'ok')",
            "from datetime import date as py_\npy_.slugify('hi')",
            "As a workaround:\n```py\npydash.chunk([3], 1)\n```",
            "This works:\n```py\npydash.chunk([3], 1)\n```\nHowever:\npydash.chunk(unknown)",
            "pydash.chunk([3]) # works\npydash.chunk(items)",
            "It would be very useful to support more keywords\npydash.max_([], default=3)",
            "```sh\npydash.chunk([1], 2)\n```",
            "pydash.pick({'f':lambda: print(1)}, 'f')",
            "pydash.find(iter([1]), lambda v: v.compute())",
            "pydash.filter_((x+1 for x in [1,2]), bool)",
            "pydash.get(defaultdict(custom), 'x')",
            "pydash.map_([{}], lambda x: x.get('_hidden'))",
            "pydash.omit({'k':{}}, 'k.missing')",
            "pydash.merge({}, {'meta.value': 1})",
            "pydash.set_({}, 'field.key', 'text')",
        ):
            with self.subTest(report=report):
                self.assertEqual(cases.infer(report), [])

    def test_expectation_for_a_comparison_is_not_a_raw_return_target(self):
        row = self.checked("print(py_.multiply(1, 2) == 2) # expected True")[0]
        self.assertNotIn("expected", row)

    def test_implicit_dash_is_limited_to_python_and_public_modules(self):
        examples = self.checked(
            ">>> _.merge({'x': [1]}, {'x': [3]})\n"
            ">>> py_.order_by([{'size': 8}], 'size')\n"
            "```objects.defaults_deep({'b': {}}, {'b': {'size': 2}})```\n"
            ">>> py_.get({'a': [{'v': 42}]}, 'a.0.v', 0)",
            4,
        )
        self.assertEqual(
            [p["spec"]["function"] for p in examples], ["merge", "order_by", "defaults_deep", "get"]
        )
        self.assertEqual(examples[1]["spec"]["args"][1], "size")
        self.assertEqual(self.checked("pydash.merge(None, {'x': 4})")[0]["spec"]["args"][0], None)
        self.assertEqual(self.checked("concat(None, [2])")[0]["spec"]["args"], [None, [2]])
        for source in (
            "_.merge({}, {'a': 1})",
            "Lodash comparison\n>>> _.merge({}, {'a': 1})",
            ">>> import other as _\n>>> _.merge({}, {'a': 1})",
            ">>> from other import objects\n>>> objects.defaults_deep({}, {'a': 1})",
        ):
            self.assertFalse(cases.infer(source))

    def test_explicit_list_merge_adapter_only(self):
        report = (
            "from pydash import difference, merge_with\n"
            "def combine(a, b):\n"
            "    if isinstance(a, list) and isinstance(b, list):\n"
            "        return difference(a + b)\n"
            "merge_with({'a': {'b': [3]}}, {'a': {'b': [7]}}, combine)"
        )
        self.assertEqual(self.checked(report)[0]["spec"]["args"][-1], {"$fn": "difference_concat"})
        for fn in ("exec", "unknown", "set_", "sum"):
            self.assertFalse(cases.infer(report.replace("return difference", "return " + fn)))

    def test_declines_untrusted_or_incomplete_expressions(self):
        examples = [
            "import lodash as _\n_.chunk([1], 2)",
            "pydash.chunk(items, 1)",
            "items = load()\npydash.chunk(items)",
            "items = [1]\nitems.append(3)\npydash.chunk(items)",
            "items = [1]\nitems[0] = 5\npydash.chunk(items)",
            "items = [1]\nitems += [3]\npydash.chunk(items)",
            "items = [1]\nitems = changed()\npydash.chunk(items)",
            "pydash.chunk([1] * 5, 2)",
            "pydash.chunk([1], 10**10000)",
            "pydash.chunk([1], True)",
            "pydash.prune(f'{data}', 4)",
            'pydash.get({"public": 1}, "__class__")',
            'pydash.pick({"a":{}}, "a.b")',
            'pydash.set_({}, "a", 1)',
            'pydash.words("x", "unsafe")',
            'pydash.replace_start("x", "y", "z", escape=False)',
            "pydash.map_([1], lambda x: open(x))",
            "def f(x, *, n):\n    return x + n * 100\npydash.map_([1], pydash.partial(f, n=2))",
            "def f(x, *, n):\n    return x + n\npydash.map_([1], pydash.partial(f, delta=2))",
            "pydash.sort([5, 2], comparator=Unknown())",
            "from types import SimpleNamespace\nx = SimpleNamespace(_key=1)\npydash.clone_with(x, unknown)",
            'pydash.map_([1], {"$fn":"length"})',
            "pydash.sort_by([1], obj.attr)",
            "pydash.chunk(*items)",
            "pydash.includes([1], 1, **opts)",
            "pydash.chunk([1], size=2, size=3)",
            "pydash.chunk([1], 1, size=2)",
            "pydash.chunk(range(0, 5000))",
            "pydash.chunk(range(0, 5, 0))",
            "import pydash as lib\nlib = unrelated\nlib.chunk([1])",
            "pydash.chunk(" + "[" * 1000 + "2" + "]" * 1000 + ")",
            "pydash.chunk([1], " + "(" * 130 + "1" + ")" * 130 + ")",
            "Type annotations for lists\npydash.to_list({})",
            "Security report\npydash.chunk([2], 1)",
            "```js\npydash.chunk([1])\n```",
            "from math import ceil\nceil(1.1, 2)",
            "python code not provided",
        ]
        for example in examples:
            with self.subTest(text=example[:50]):
                self.assertEqual(cases.infer(example), [])


class SchemaTests(unittest.TestCase):
    def test_identity_is_distinct_from_equality_and_does_not_modify_inputs(self):
        value = {"entry": {"x": 5}}
        spec = {**call("merge", {}, value), "observe": {"shared_key": "entry"}}
        before = encode(spec)
        for implementation, shared in (
            (lambda target, source: dict(source), True),
            (lambda target, source: {"entry": dict(source["entry"])}, False),
        ):
            with patch.dict(sys.modules, {"pydash": SimpleNamespace(merge=implementation)}):
                self.assertIs(cases.measure(spec), shared)
                self.assertEqual(encode(spec), before)

    def test_unavailable_methods_and_missing_identity_targets_are_not_observations(self):
        spec = {**call("merge", {}, {"entry": {"x": 5}}), "observe": {"shared_key": "entry"}}
        for package in (
            SimpleNamespace(),
            SimpleNamespace(merge=lambda *args: {}),
            SimpleNamespace(merge=lambda *args: {"entry": 8}),
        ):
            with patch.dict(sys.modules, {"pydash": package}), self.assertRaises(Unavailable):
                cases.measure(spec)
        with (
            patch.dict(sys.modules, {"pydash": SimpleNamespace(map_=Mock())}),
            self.assertRaises(Unavailable),
        ):
            cases.measure(call("map_", [1], {"$fn": "partial_add", "increment": 1, "right": False}))

    def test_worker_enforces_identity_and_index_boundaries(self):
        base = call("merge", {}, {"key": {"value": 1}})
        unsafe = [
            {**base, "observe": {"shared_key": k}}
            for k in ("missing", "key.value", "_key", "key[0]", "key/value", ["key"], 1, None)
        ]
        unsafe.extend(
            [
                {**base, "observe": {"shared_key": "key", "write": "value"}},
                {**call("merge", None, {"key": []}), "observe": {"shared_key": "key"}},
                {**call("merge", {}, {"key": 0}), "observe": {"shared_key": "key"}},
                {**call("merge", {}, {"key": []}, {}), "observe": {"shared_key": "key"}},
                {**call("pick", {"key": []}, "key"), "observe": {"shared_key": "key"}},
                call("pick", [1], 1000),
                call("pick", {"x": 1}, 0),
                call("omit", [1], "x"),
                call("omit", {"x": 1}, {"$fn": "first_arg"}),
                call("omit", [2], {"$fn": "unknown"}),
                call("omit", [1], {"$fn": "first_arg"}, 0),
                call("omit_by", [1], None),
                call("invert", {"name": "__hidden"}),
                call("invert", {"field": {"$kind": "range", "data": [1]}}),
                call("invert_by", ["x"], {"$fn": "first_arg"}),
                call("pairs", [3]),
            ]
        )
        fake = Mock()
        with patch.dict(sys.modules, {"pydash": fake}):
            for spec in unsafe:
                with self.subTest(spec=spec), self.assertRaises(ValueError):
                    cases.measure(spec)
        self.assertFalse(fake.mock_calls)

    def test_registry_covers_only_known_public_module_symbols(self):
        from stillbroken.lab.pydash_inputs import _ORIGIN

        self.assertEqual(set(cases._SIGNATURES), set(_ORIGIN))

    def test_worker_observes_original_state_without_trusting_the_return(self):
        def remove_item(array, values, key):
            array.pop(0)
            return []

        def read_item(obj, path):
            return obj[path]

        package = SimpleNamespace(pull_all_by=remove_item, get=read_item)
        pull = call("pull_all_by", [1, True], [1], {"$fn": "type"})
        read = call("get", {"$kind": "defaultdict", "data": {}, "factory": "list"}, 2)
        with patch.dict(sys.modules, {"pydash": package}):
            self.assertEqual(cases.measure(pull), [])
            self.assertEqual(cases.measure({**pull, "observe": "array"}), [True])
            self.assertEqual(
                cases.measure({**read, "observe": "mapping"}),
                {"returned": [], "after": {"$kind": "mapping", "data": [[2, []]]}},
            )
        self.assertEqual(pull["args"][0], [1, True])
        self.assertEqual(read["args"][0]["data"], {})

    def test_worker_rejects_unreviewed_tags_paths_and_modes(self):
        malicious = [
            call("pick", {"k": {"$fn": "constant", "value": {"k": 1}}}, "k"),
            call("pick", {"k": {"$fn": "getattr", "value": "name"}}, "k"),
            call("conforms", {"k": {"$fn": "equals", "value": 1, "data": "x"}}, {"k": 1}),
            call("get", {"$kind": "defaultdict", "factory": "open", "data": {}}, "k"),
            call("get", {"$kind": "defaultdict", "factory": "dict", "data": {"_secret": "x"}}, "k"),
            call("merge", {"$kind": "proxy", "data": {}}, {"k": 1}),
            call("merge", {}, {"outer": {"inner.bad": 1}}),
            call("merge", {}, {"outer": [{"$fn": "constant", "value": 1}]}),
            call("merge_with", {}, {}, {"$fn": "difference_concat", "x": 1}),
            call("defaults_deep", {}, {"name": [{"_hidden": 1}]}),
            call("omit", {"a": [1]}, "a.0"),
            call("pick_by", {"x.y": 1, "x": 2}, {"$fn": "true"}),
            call("multiply", "x", 100_000_000_000),
            call("multiply", [1], 100_000_000_000),
            call("map_", ["huge"], {"$fn": "square"}),
            call("map_", [1], {"$fn": "item", "key": "__class__"}),
            call("map_", [[]], {"$fn": "get", "key": "name"}),
            call("map_", [], {"$fn": "get", "key": "a.b"}),
            call("find", {"$kind": "generator", "data": [1, 2], "code": "extra"}),
            call("to_number", "1", precision=100_000),
            call("slugify", "ok", separator="*"),
            {**call("get", {}, "name"), "observe": "mapping"},
            {**call("chunk", [1], 2), "observe": "array"},
            {**call("map_", [1], {"$fn": "identity"}), "observe": {"direct": 1}},
            {
                **call("map_", [1], {"$fn": "partial_add", "increment": 1, "right": True}),
                "observe": {"direct": "x"},
            },
        ]
        for path in (
            "a._k",
            "a[1000000]",
            "a..b",
            r"a\.b",
            "a[0].__dict__",
            "a.5000",
            "a[0]k",
            "_",
            ["a", -1],
        ):
            malicious.append(call("get", {"a": {}}, path))
        fake = Mock()
        with patch.dict(sys.modules, {"pydash": fake}):
            for spec in malicious:
                with self.subTest(spec=spec), self.assertRaises(ValueError):
                    cases.measure(spec)
        self.assertFalse(fake.mock_calls)

    def test_worker_rejects_modified_specs_without_a_lookup(self):
        fake = Mock()
        invalid = [
            None,
            {},
            {**call("chunk", [1]), "source": "bad"},
            call("invoke", {}, "name"),
            call("getattr", "x"),
            call("__dict__"),
            call("chunk", {"$kind": "range", "data": [999999]}),
            call("chunk", {"$kind": "other", "data": []}),
            call("chunk", ["x" * 513]),
            call("prune", "a", 1000000),
            call("ratio", 1),
            call("floor", float("nan")),
            call("ceil", 2, 4096),
            call("number_format", 5, scale=-1),
            call("pick", {"x": 1}, "__class__"),
            call("get", {"_private": 2}, "safe"),
            call("pick_by", {"a.b": 3}),
            call("map_", [1], {"$fn": "unknown"}),
            call("map_", [1], {"$fn": "type"}),
            call("filter_", ["text"], {"$fn": "even"}),
            call("find", {"label": 2}, {"$fn": "even"}),
            call("map_", [1], {"$fn": "partial_add", "right": True, "increment": 1_000_000}),
            call("map_", [1], {"$fn": "partial_add", "right": 0, "increment": 2}),
            call("map_", [1], {"$fn": "partial_add", "right": False, "increment": 2, "source": "f"}),
            call(
                "clone_with",
                {"$kind": "namespace", "data": {"_unsafe": 1}},
                {"$fn": "scale_int", "factor": 1},
            ),
            call("sort", [1], comparator={"$fn": "false_descending", "code": "anything"}),
            call("order_by", [{"a": 1}], ["a/../b"]),
            call("zip_with", [1], [2], iteratee={}),
            call("includes", collection=[1], target=True, __unknown=2),
            call("chunk", ["🐍" * 512, "🌳" * 512]),
            call("chunk", [[]] * 260),
        ]
        with patch.dict(sys.modules, {"pydash": fake}):
            for spec in invalid:
                with self.subTest(spec=str(spec)[:60]), self.assertRaises(ValueError):
                    cases.measure(spec)
        self.assertEqual(fake.mock_calls, [])

    def test_worker_failure_is_not_a_library_observation(self):
        spec = call("chunk", [1])
        for bad in (float("inf"), float("nan"), object(), "X" * 8200, {99: True}, "\ud800"):
            package = SimpleNamespace(chunk=Mock(return_value=bad))
            with patch.dict(sys.modules, {"pydash": package}), self.assertRaises(OverflowError):
                cases.measure(spec)
        with patch.dict(sys.modules, {"pydash": SimpleNamespace()}), self.assertRaises(ImportError):
            cases.measure(spec)
        failing = SimpleNamespace(chunk=Mock(side_effect=ValueError("operation")))
        with patch.dict(sys.modules, {"pydash": failing}), self.assertRaisesRegex(ValueError, "operation"):
            cases.measure(spec)

    def test_input_is_fresh_for_each_invocation(self):
        spec = call("pull_all_by", [2, 5], [2], {"$fn": "type"})
        before = encode(spec)

        def operation(array, values, key):
            array.pop()
            return array

        with patch.dict(sys.modules, {"pydash": SimpleNamespace(pull_all_by=operation)}):
            self.assertEqual(cases.measure(spec), [2])
            self.assertEqual(cases.measure(spec), [2])
        self.assertEqual(before, encode(spec))


@unittest.skipUnless(wheel_dir().exists(), "Local wheel cache is unavailable.")
class WheelTests(unittest.TestCase):
    def test_list_and_identity_measurements_and_preserved_iterator_inputs(self):
        from stillbroken.lab.engine import run

        for report, expected in (
            ("pydash.pick([4, 7], 1)", {"$kind": "mapping", "data": [[1, 7]]}),
            ("pydash.invert([9, 8])", {"$kind": "mapping", "data": [[9, 0], [8, 1]]}),
            ("pydash.invert([9, '9'])", {"$kind": "mapping", "data": [[9, 0], ["9", 1]]}),
            ("pydash.omit([2, 4], lambda v, *extra:v)", {"$kind": "mapping", "data": [[0, 2], [1, 4]]}),
            ("pydash.invert_by(['ab','cd'], len)", {"$kind": "mapping", "data": [[2, [0, 1]]]}),
            ("pydash.omit_by([0,1],lambda v:v)", {"$kind": "mapping", "data": [[0, 0]]}),
            ("pydash.reduce_(iter([2,4]),lambda a,b:a+b,0)", 6),
            ("pydash.reduce_right((x for x in [1,2,3]),lambda a,b:a+b,0)", 6),
            (
                "source={'a':{}}\nresult=pydash.merge({},source)\nassert result['a'] is not source['a']",
                False,
            ),
        ):
            with self.subTest(report=report):
                spec = cases.infer(report)[0]["spec"]
                result = run("pydash", spec, ["8.1.0"])
                self.assertEqual(result["releases"][0]["result"], {"value": expected})

    @unittest.skipUnless(
        any(wheel_dir().glob("pydash-5.0.1-*.whl")), "The historical wheel is unavailable."
    )
    def test_version_changes_and_typed_mapping_outputs(self):
        from stillbroken.lab.engine import run

        for spec, old, new in [
            (call("multiply", 0, 2), 2, 0),
            (
                call("to_dict", ["ab", "xy"]),
                {"a": "b", "x": "y"},
                {"$kind": "mapping", "data": [[0, "ab"], [1, "xy"]]},
            ),
            (call("slugify", "It's Fine"), "it's-fine", "its-fine"),
        ]:
            with self.subTest(spec=spec):
                output = run("pydash", spec, ["5.0.1", "8.1.0"])
                self.assertEqual(
                    [r["result"] for r in output["releases"]], [{"value": old}, {"value": new}]
                )

    def test_direct_and_mapped_partial_are_measured_separately(self):
        from stillbroken.lab.engine import run

        report = (
            "def add(n, *, amount):\n    return n + amount\n"
            "f = pydash.partial(add, amount=5)\nassert f(2) == 7\npydash.map_([4], f)"
        )
        spec = cases.infer(report)[0]["spec"]
        result = run("pydash", spec, ["8.0.4", "8.0.5"])
        self.assertEqual(
            [r["result"] for r in result["releases"]],
            [
                {"value": {"direct": {"value": 7}, "mapped": {"value": [9]}}},
                {"value": {"direct": {"value": 7}, "mapped": {"exception": "TypeError"}}},
            ],
        )

    def test_controlled_collection_and_mapping_shapes(self):
        from stillbroken.lab.engine import run

        for source, expected in (
            ("pydash.map_([{'k': 5}], lambda row: row['k'])", [5]),
            ("pydash.get({'k': [2]}, 'k[0]')", 2),
            ("pydash.pick({'key':lambda:3}, 'key')", {"key": {"$kind": "constant", "value": 3}}),
            ("pydash.conforms({'b':lambda v:v==9})({'b':9})", True),
            ("pydash.omit({'k':{'n':4}}, 'k.n')", {"k": {}}),
        ):
            with self.subTest(report=source):
                spec = cases.infer(source)[0]["spec"]
                result = run("pydash", spec, ["8.1.0"])
                self.assertEqual(result["releases"][0]["result"], {"value": expected})

    def test_all_pins_and_return_type_changes(self):
        from stillbroken.lab.engine import run

        result = run("pydash", call("to_list", {"z": 1, "a": 2}), ["8.0.4", "8.0.5", "8.0.6", "8.1.0"])
        self.assertEqual(result["observed"], len(result["releases"]))
        for row in result["releases"]:
            with self.subTest(version=row["version"]):
                self.assertIsNone(row["error"])
                value = row["result"]["value"]
                if row["version"] in ("8.0.4", "8.0.5", "8.0.6"):
                    self.assertEqual(value, {"$kind": "dict_values", "data": [1, 2]})
                elif row["version"] == "8.1.0":
                    self.assertEqual(value, [1, 2])

    def test_partial_keyword_behavior_changes(self):
        from stillbroken.lab.engine import run

        p = cases.infer(
            "import pydash as p\ndef shift(x, *, offset):\n    return x + offset\n"
            "p.map_([4, 8], p.partial(shift, offset=1))"
        )[0]
        result = run("pydash", p["spec"], ["8.0.4", "8.0.5", "8.1.0"])
        self.assertEqual(
            [r["result"] for r in result["releases"]],
            [{"value": [5, 9]}, {"exception": "TypeError"}, {"exception": "TypeError"}],
        )
