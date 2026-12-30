"""Closed JSONPath examples and regression behavior on verified wheels."""

import ast
import unittest

from stillbroken.lab import jsonpath_cases as cases
from stillbroken.lab.engine import run
from stillbroken.lab.literals import literal, validate_value


class LiteralTests(unittest.TestCase):
    @staticmethod
    def read(source):
        return literal(ast.parse(source, mode="eval").body, {"count": 2})

    def test_quoted_names_and_constants(self):
        self.assertEqual(
            self.read('{"x":[+2, -1, count, true, false, null], "y": (None,)}'),
            {"x": [2, -1, 2, True, False, None], "y": (None,)},
        )

    def test_no_unbounded_or_computed_expressions(self):
        for item in [
            "value",
            "data.key",
            "file()",
            "5 * 'a'",
            "not False",
            "{'x':1,'x':2}",
            "{0:1}",
            "{**other}",
            "name[1]",
            "b'bytes'",
            "'\\0'",
            "f'{count}'",
            "1e999",
            "[item for item in items]",
            "10**2",
            "lambda:2",
            "{'__attr':2}",
        ]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.read(item)
        for item in [10**15, [0] * 257, "a" * 1025, float("nan"), {"a" * 129: 1}, "\udc00"]:
            with self.assertRaises(ValueError):
                validate_value(item)


class Examples(unittest.TestCase):
    def one(self, text):
        plans = cases.infer(text)
        self.assertTrue(plans)
        for plan in plans:
            cases.validate(plan["spec"])
            self.assertTrue(all(e in text for e in plan["evidence"]))
        return plans[0]["spec"]

    def test_chained_alias_and_json_text(self):
        text = """from jsonpath_ng.ext import parse as extended
payload = '[{"x":true}, {"x":null}]'
data = json.loads(payload)
p = "$[?(@.x == true)]"
result = extended(p).find(data)"""
        self.assertEqual(
            self.one(text),
            {
                "operation": "find",
                "parser": "extended",
                "path": "$[?(@.x == true)]",
                "data": [{"x": True}, {"x": None}],
            },
        )

    def test_doctest_and_unquoted_path(self):
        text = """from jsonpath_ng import parse
>>> body = {
    'items': [1, 2]
}
>>> path = $.items[0,1]
>>> expr = parse(path)
>>> expr.find(body)"""
        spec = self.one(text)
        self.assertEqual(
            (spec["parser"], spec["data"], spec["path"]), ("core", {"items": [1, 2]}, "$.items[0,1]")
        )

    def test_multiline_literal_and_working_example(self):
        text = """import jsonpath_ng as jp
>>> q = jp.parse('$[0].value')
>>> q.update_or_create({}, 2)
That works. My second attempt fails.
>>> q.update_or_create([
   {'value': 2}
], 5)
Traceback (most recent call last):"""
        self.assertEqual(
            self.one(text),
            {
                "operation": "update_or_create",
                "parser": "core",
                "path": "$[0].value",
                "data": [{"value": 2}],
                "value": 5,
            },
        )

    def test_rank_failing_block_above_complete_control(self):
        text = """from jsonpath_ng.ext import parse
These selectors give the expected results:
```python
parse('books[*].title').find({"books":[]})
parse('items[*].title').find({"items":[]})
```
These both yield parse errors:
```python
parse('books[?(@.title || @.price)]')
parse('items[?(@.title | @.price)]')
```"""
        plans = cases.infer(text)
        self.assertEqual([p["spec"]["operation"] for p in plans], ["parse", "parse", "find", "find"])
        self.assertIn("||", plans[0]["spec"]["path"])

    def test_chained_call_shows_parse_error_once(self):
        text = """Syntax error in the second form
parse('$.a').find({'a':2})  # works
parse('$.(').find({'a':2})  # fails"""
        plans = cases.infer(text)
        self.assertEqual([p["spec"]["path"] for p in plans], ["$.(", "$.a"])
        self.assertEqual(plans[0]["spec"]["operation"], "find")

    def test_parse_annotation_survives_later_find_calls(self):
        spec = self.one("""Parser error near token
p = parse('$.key')
p.find({'key':4})
p = parse('$.32')  # Exception: parse error
p.find({'32':4})""")
        self.assertEqual((spec["operation"], spec["path"]), ("find", "$.32"))

    def test_forwarded_syntax_only_proves_the_path(self):
        text = """Parse error at token 11
from jsonpath_ng import parse
def lookup(query, source):
    data = json.loads(source)
    expression = parse(query)
    return expression.find(data)
print(lookup("$.11.title", payload))"""
        self.assertEqual(self.one(text), {"parser": "core", "operation": "parse", "path": "$.11.title"})
        self.assertEqual(cases.infer(text.replace("parse(query)", "parse(normalize(query))")), [])
        self.assertEqual(cases.infer(text.replace("Parse error at token 11", "Not matching")), [])

    def test_fix_is_not_imported_into_original_setup(self):
        text = """Unexpected character in parser
`config_jsonpath = '$.items[?(@.id)]'`
Possible fix
from jsonpath_ng.ext import parse"""
        self.assertEqual(self.one(text)["parser"], "both")
        self.assertEqual(cases.infer("Benchmark performance\nparse('$.x').find({'x':1})"), [])

    def test_no_guessing_a_missing_parser(self):
        spec = self.one("The syntax error happens at `$.items[?(@.foo == 2)]`.")
        self.assertEqual(spec["parser"], "both")
        self.assertEqual(spec["operation"], "parse")
        self.assertNotIn("data", spec)

    def test_no_calls_on_documents_behind_a_file_or_custom_functions(self):
        for text in [
            "data = json.load(stream)\nparse('$.a').find(data)",
            "parse('$.a').find(make_data())",
            "data = {}\ndata = get()\nparse('$.a').find(data)",
            "parse(f'$.{name}').find({})",
            "parse('$.x').update({}, convert)",
            "parse('$.x').update({}, lambda x: 1)",
            "Support new paths\nA possible solution is parse('$.a').find({'a':1})",
            "The value should match `$.items[*]`",
            "parse('$.a').find(other_document)",
        ]:
            with self.subTest(text=text):
                self.assertEqual(cases.infer(text), [])

    def test_document_and_prose_queries(self):
        text = 'Missing rows in `$.rows[*].id`\nInput\n```json\n{"rows": [{"id":3}]}\n```\nExpected output\n```\n[3]\n```'
        self.assertEqual(self.one(text)["data"], {"rows": [{"id": 3}]})
        self.assertEqual(cases.infer(text + "\n```json\n{}\n```"), [])

    def test_literal_matrix_prefers_quoted_failure_over_a_prefix(self):
        text = """from jsonpath_ng import parse
data = {"a":1,"b":[{"x":2}]}
cases = (
    ("a,b", [1,2]),
    ("a,b.[*].x", [1,2]), # error
)
for path, expected in cases:
    actual = [m.value for m in parse(path).find(data)]"""
        spec = self.one(text)
        self.assertEqual((spec["path"], spec["data"]), ("a,b.[*].x", {"a": 1, "b": [{"x": 2}]}))
        self.assertEqual(cases.infer(text.replace("parse(path)", "parse(transform(path))")), [])
        self.assertEqual(cases.infer(text + '\ndata={"different":2}'), [])

    def test_one_path_table_forwarded_without_evaluating_helpers(self):
        text = """import jsonpath_ng
data = {'a': [7]}
def lookup(expr, data):
    return jsonpath_ng.parse(expr).find(data)
queries = {"one":"$.a[0]", "two":"$.a[1]"}
assert not lookup(queries["two"], data)"""
        self.assertEqual(self.one(text)["path"], "$.a[1]")
        self.assertEqual(
            cases.infer(text.replace("return jsonpath", "data = load(data)\n    return jsonpath")), []
        )

    def test_payloads_stay_with_their_own_attempt(self):
        text = """Input one
```json
{"key":{"has.dot":1}}
```
Attempted JSONPath: `key['has.dot']`
Input two
```json
{"key":{"has.dot":{"x":9}}}
```
Attempted JSONPath: `key['has.dot'].x`"""
        plans = cases.infer(text)
        self.assertEqual(len(plans), 2)
        self.assertEqual(plans[0]["spec"]["data"]["key"]["has.dot"], 1)
        self.assertEqual(plans[1]["spec"]["data"]["key"]["has.dot"], {"x": 9})

    def test_extended_debug_and_foreign_parser(self):
        text = "Parse error at token.\nfrom jsonpath_ng.ext import parse\nparse('field / 10', debug=True)"
        spec = self.one(text)
        self.assertIs(spec["debug"], True)
        self.assertEqual(run("jsonpath-ng", spec, ["1.4.3", "1.18.0"])["observed"], 2)
        self.assertEqual(cases.infer(text.replace("True", "get_value()")), [])
        self.assertEqual(cases.infer("from jsonpath_rw import parse\nparse('$.x').find({'x':1})"), [])

    def test_validate_bounds(self):
        good = {"path": "$.name", "operation": "find", "parser": "core", "data": {}}
        for patch in [
            {"operation": "eval"},
            {"operation": []},
            {"parser": False},
            {"data": (0,)},
            {"args": []},
            {"path": "$..*..*"},
            {"path": "$[?(@.key =~ 'x')]"},
            {"path": "$['__key']"},
            {"path": "$.key * 999"},
            {"path": "$[*].`sub(/a/,1)`"},
            {"data": {"__key": 0}},
            {"operation": "update_or_create", "path": "$[10000].x", "value": 1},
            {"operation": "update", "value": 3, "path": "$..*"},
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                cases.validate({**good, **patch})

    def test_node_shapes(self):
        spec = self.one("The parser returns a new Wildcard() node for `$[*]`.")
        self.assertEqual(spec["operation"], "nodes")
        rows = run("jsonpath-ng", spec, ["1.7.0", "1.18.0"])["releases"]
        self.assertEqual([r["result"]["value"]["core"]["nodes"][-1] for r in rows], ["Slice", "Wildcard"])

    def test_stable_rejection_and_changed_find(self):
        spec = self.one(
            "from jsonpath_ng.ext import parse\nparse('$[?(flag == true)]').find([{'flag': True},{'flag': None}])"
        )
        result = run("jsonpath-ng", spec, ["1.7.0", "1.18.0"])
        self.assertEqual([result[k] for k in ("observed", "distinct", "repeats")], [2, 2, 3])
        first, last = (r["result"]["value"]["extended"] for r in result["releases"])
        self.assertEqual(first, {"exception": "TypeError", "stage": "find"})
        self.assertEqual(last["matches"], [{"flag": True}])

    def test_path_rendering_not_counted_as_value_changes(self):
        spec = self.one(
            "import jsonpath_ng as jp\njp.parse('$.items[0].name').find({'items':[{'name':'a'}]})"
        )
        result = run("jsonpath-ng", spec, ["1.7.0", "1.8.0", "1.18.0"])
        self.assertEqual(result["observed"], 3)
        self.assertGreater(result["distinct"], 1)
        self.assertEqual(result["distinct_without_paths"], 1)

    def test_nonstring_markers_do_not_change_between_processes(self):
        spec = self.one("jsonpath_ng.parse('$[0].section').update_or_create({}, 1)")
        first = run("jsonpath-ng", spec, ["1.7.0"])
        self.assertEqual(first["observed"], 1)
        self.assertNotIn("object at", first["receipt"])
        self.assertEqual(first["digest"], run("jsonpath-ng", spec, ["1.7.0"])["digest"])
