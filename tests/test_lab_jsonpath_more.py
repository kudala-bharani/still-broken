"""Additional bounded JSONPath lookups and rejection of ambiguous fragments."""

import unittest

from stillbroken.lab import jsonpath_cases as cases
from stillbroken.lab.engine import inspect_receipt, run
from stillbroken.lab.service import plan


_INDEX = """```python
from jsonpath_ng.ext import parse
selector = "$.outer.rows[-1].kind"
for row in parse(selector).find(payload):
    print(row.value)
```
```json
"key-1": {
    "kind": "B",
    "other": [
```
KeyError: -1"""

_ROWS = """Missing field in filter
Results for $.store.books[*]
```json
{"title":"A","tag":"new"}
{"title":"B"}
```
query(f"$.{a}.{b}[?!(@.tag)]")"""

_CONFIG = """The .find() call mutates nested dictionaries.
query: "$.outer.rows[?(@.kind=='A')]"
Before:
```json
{"outer":{"rows":{"key":{"kind":"B"}}}}
```
After:
`{"outer":{"rows":[{"kind":"B"}]}}`"""


class MoreLookups(unittest.TestCase):
    def candidate(self, text):
        plans = plan({"package": "jsonpath-ng", "report": {"body": text}})["candidates"]
        self.assertTrue(plans)
        for item in plans:
            self.assertTrue(all(piece in text for piece in item["evidence"]))
            cases.validate(item["spec"])
        return plans[0]

    def compare(self, spec, versions, branch="extended"):
        result = run("jsonpath-ng", spec, versions)
        self.assertEqual(result["observed"], len(versions))
        self.assertEqual(inspect_receipt(result["receipt"])["spec"], spec)
        return [row["result"]["value"][branch] for row in result["releases"]]

    def test_auto_id_setting_and_control_isolation(self):
        # The worker control uses $.items[1]. Leaking this setting would break it.
        text = """from jsonpath_ng import jsonpath, parse
expr = parse('root.box.items')
jsonpath.auto_id_field = "items"
expr.find({'root': {'box': {'items':'alpha'}}})"""
        item = self.candidate(text)
        self.assertEqual(item["spec"]["auto_id_field"], "items")
        self.assertIn("auto_id_field", item["limit"])
        results = self.compare(item["spec"], ["1.4.3", "1.18.0"], "core")
        self.assertTrue(all(row["matches"] == ["root.alpha"] for row in results))
        reset = text.replace("expr.find", "jsonpath.auto_id_field = None\nexpr.find")
        self.assertNotIn("auto_id_field", self.candidate(reset)["spec"])

    def test_doubled_quotes_and_legacy_spelling_are_visible(self):
        text = """jsonpath_rw.auto_id_field = "sku"
parse(''inventory.sku'').find({'inventory': {'sku':'k'}})"""
        item = self.candidate(text)
        self.assertEqual(item["spec"]["path"], "inventory.sku")
        self.assertEqual(item["spec"]["parser"], "both")
        self.assertIn("module spelling", item["limit"])
        self.assertIn("doubled quotes", item["limit"])
        plain = self.candidate(text.splitlines()[-1])
        self.assertNotIn("auto_id_field", plain["spec"])
        self.assertIn("doubled quotes", plain["limit"])
        self.assertEqual(cases.infer("import jsonpath_rw\n" + text), [])
        self.assertEqual(cases.infer(text.replace("inventory.sku", "inventory.get()")), [])
        self.assertEqual(cases.infer("Syntax error\n" + text), [])

    def test_auto_id_scope_and_rejected_inputs(self):
        text = "jsonpath.auto_id_field = 'uid'\nparse('obj.uid').find({})"
        spec = self.candidate(text)["spec"]
        self.assertEqual(cases.infer(text.replace("'uid'", "lookup()")), [])
        separate = "```\n" + text.replace("\n", "\n```\n```\n") + "\n```"
        self.assertNotIn("auto_id_field", self.candidate(separate)["spec"])
        for field in (True, None, "*", "__id", "a" * 65, ["id"], "a.b"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                cases.validate({**spec, "auto_id_field": field})
        for patch in ({"path": "$..uid"}, {"path": "$[?(@.uid)]"}, {"operation": "update", "value": 1}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                cases.validate({**spec, **patch})

    def test_one_shown_mapping_entry_is_sufficient_for_the_index_error(self):
        item = self.candidate(_INDEX.replace("\n", "\r\n"))
        spec = item["spec"]
        self.assertEqual(spec["data"], {"outer": {"rows": {"key-1": {"kind": "B"}}}})
        self.assertEqual(spec["path"], "$.outer.rows[-1].kind")
        self.assertIn("first shown", item["limit"])
        first, last = self.compare(spec, ["1.8.0", "1.10.0"])
        self.assertEqual(first, {"stage": "find", "exception": "KeyError"})
        self.assertEqual(last["matches"], [])
        zero = self.candidate(_INDEX.replace("[-1]", ".[0]").replace("KeyError: -1", "KeyError: 0"))
        self.assertEqual(zero["spec"]["data"], spec["data"])

    def test_mapping_requires_a_literal_member_and_matching_failure(self):
        for change in (
            ("KeyError: -1", "KeyError: 0"),
            ("KeyError: -1", ""),
            ('"kind":', '"other":'),
            ("[-1]", "[2]"),
            ("find(payload)", "find(load(payload))"),
            ('"B"', "compute()"),
            ("```json", "Expected output\n```json"),
            ('"key-1"', '"__reserved"'),
        ):
            with self.subTest(change=change):
                self.assertEqual(cases.infer(_INDEX.replace(*change)), [])

    def test_template_is_skipped_and_filter_tested_on_exact_rows(self):
        item = self.candidate(_ROWS)
        spec = item["spec"]
        self.assertEqual(spec["path"], "$[?!(@.tag)]")
        self.assertEqual(spec["data"], [{"title": "A", "tag": "new"}, {"title": "B"}])
        self.assertIn("root array", item["limit"])
        first, last = self.compare(spec, ["1.6.0", "1.18.0"])
        self.assertEqual(first["stage"], "parse")
        self.assertEqual(last["matches"], [{"title": "B"}])
        direct = _ROWS.replace('f"$.{a}.{b}', '"$.store.books')
        self.assertEqual(self.candidate(direct)["spec"], spec)

    def test_different_null_checks_keep_their_exact_operators(self):
        text = _ROWS + '\nsecond = query(f"$.{a}.{b}[?(@.tag==null)]")\nquery(f"$.{a}.{b}[?(@.tag!=null)]")'
        proposals = cases.infer(text)
        self.assertEqual(
            [item["spec"]["path"] for item in proposals],
            ["$[?!(@.tag)]", "$[?(@.tag==null)]", "$[?(@.tag!=null)]"],
        )
        self.assertEqual(len({item["summary"] for item in proposals}), 3)

    def test_ambiguous_or_computed_rows_are_declined(self):
        for change in (
            ("{a}", "{get()}"),
            ("{a}.{b}", "{a}"),
            ('f"$.{a}.{b}', '"$.other.rows'),
            ("@.tag", "@.other"),
            ("@.tag", "@.tag =~ 'x'"),
            ('"new"', "compute()"),
            ("query(", "# query("),
            ('query(f"', 'query(prefix + f"'),
            (']")', ']" + suffix)'),
        ):
            with self.subTest(change=change):
                self.assertEqual(cases.infer(_ROWS.replace(*change)), [])
        self.assertEqual(cases.infer(_ROWS + "\n" + _ROWS), [])

    def test_single_configured_find_checks_mutation_even_without_matches(self):
        item = self.candidate(_CONFIG)
        self.assertEqual(item["spec"]["data"], {"outer": {"rows": {"key": {"kind": "B"}}}})
        first, last = self.compare(item["spec"], ["1.7.0", "1.8.0"])
        self.assertEqual(first, {"matches": [], "paths": []})
        self.assertEqual(last["input_after"], {"outer": {"rows": [{"kind": "B"}]}})

    def test_only_complete_rows_before_a_trailing_ellipsis(self):
        text = _CONFIG.replace('{"key":{"kind":"B"}}', '[{"kind":"B"},\n  ...\n]')
        item = self.candidate(text)
        self.assertEqual(item["spec"]["data"], {"outer": {"rows": [{"kind": "B"}]}})
        self.assertIn("ellipsis", item["limit"])
        for change in (
            ("Before:", "Expected:"),
            ("...", '..., {"kind":"D"}'),
            ("kind=='A'", "kind =~ 'a'"),
            ("$.outer.rows", "$.other.rows"),
            ("```json", "```json\nunknown()"),
            ('"B"', '"B", "kind":"C"'),
            (".find()", ".update()"),
        ):
            with self.subTest(change=change):
                self.assertEqual(cases.infer(text.replace(*change)), [])
        self.assertEqual(cases.infer(text + '\nquery: "$.other"'), [])
