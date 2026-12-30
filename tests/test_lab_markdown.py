"""Unpublished synthetic Markdown cases. Do not develop against the held-out queue."""

from __future__ import annotations

from unittest.mock import patch
import json
import unittest

from stillbroken.lab import engine, service
from stillbroken.lab.contract import validate
from stillbroken.lab.markdown_cases import EXTENSIONS

SOURCE = "Python-Markdown/markdown"


def read(text, **kwargs):
    return service.plan({"report": {"body": text, "repository": SOURCE, **kwargs}})


class InputReview(unittest.TestCase):
    def first(self, text):
        draft = read(text)
        self.assertEqual(draft["package"], "markdown")
        self.assertTrue(draft["candidates"])
        for candidate in draft["candidates"]:
            self.assertTrue(all(s in text for s in candidate["evidence"]))
            validate("markdown", candidate["spec"])
        return draft["candidates"][0]["spec"]

    def test_module_alias_and_arguments(self):
        report = """import markdown as mm
s = "A | B\\n---|---\\n1|2"
extensions=['markdown.extensions.tables']
print(mm.markdown(s, extensions=extensions, output_format='html5'))"""
        spec = self.first(report)
        self.assertEqual(
            spec,
            {
                "operation": "render",
                "source": "A | B\n---|---\n1|2",
                "extensions": ["tables"],
                "options": {"output_format": "html5"},
            },
        )
        self.assertEqual(read(report, repository=None)["package"], "markdown")

    def test_keyword_function_and_blocks(self):
        spec = self.first("""from markdown import markdown as convert
convert(text="*first*", extensions=("extra",))""")
        self.assertEqual(spec["source"], "*first*")
        self.assertEqual(spec["extensions"], ["extra"])
        self.assertEqual(self.first("`markdown.markdown('# header')`")["source"], "# header")

    def test_constructor_and_reuse(self):
        spec = self.first("""from markdown import Markdown
doc = Markdown(extensions=['toc'], extension_configs={'toc':{'permalink': True}})
doc.convert('# One')
doc.convert('# Two')""")
        self.assertEqual(spec["operation"], "convert")
        self.assertEqual((spec["prior"], spec["source"]), ("# One", "# Two"))
        self.assertTrue(spec["options"]["extension_configs"]["toc"]["permalink"])

    def test_reset_and_incomplete_conversions_do_not_reuse_an_unrelated_document(self):
        prefix = "md = Markdown(extensions=['footnotes'])\nmd.convert('first')\n"
        for middle in ["md.reset()", "md.convert(fetch())\nmd.reset()"]:
            spec = self.first(prefix + middle + "\nmd.convert('second') # fails")
            self.assertEqual(spec["source"], "second")
            self.assertNotIn("prior", spec)
        for middle in [
            "md.convert(reader())",
            "md.registerExtensions(get_ext())",
            "md = reload()",
            "md.convert('middle')",
        ]:
            draft = read(prefix + middle + "\nmd.convert('final') # fails")
            self.assertNotIn("final", [c["spec"]["source"] for c in draft["candidates"]])

    def test_one_labelled_document_can_fill_an_explicit_source_variable(self):
        block = "Input document\n```markdown\n# Example\n```\n"
        for call in [
            "markdown.markdown(text, extensions=['toc'])",
            "md = Markdown(extensions=['toc'])\nmd.convert(source=doc)",
        ]:
            example = self.first(block + call)
            self.assertEqual(example["source"], "# Example")
            self.assertEqual(example["extensions"], ["toc"])
        for change in ["text = open(path).read()\n", block, "text = fetch()\n"]:
            self.assertFalse(read(block + change + "markdown.markdown(text)")["candidates"])
        self.assertFalse(read("Actual output\n```md\n# Output\n```\nmarkdown.markdown(text)")["candidates"])

    def test_settings_are_preserved_or_the_document_is_skipped(self):
        text = "The table of contents renders incorrectly.\nextensions=['toc']\nextension_configs={'toc':{'permalink': True}}\nSource:\n```md\n# A\n```"
        self.assertEqual(self.first(text)["options"]["extension_configs"], {"toc": {"permalink": True}})
        for changed in [
            text.replace("True", "unknown"),
            text.replace("'permalink'", "'slugify'"),
            text.replace("'toc':", "2:"),
            text.replace("['toc']", "['third_party']"),
            text.replace("Source:", "The resulting HTML for the source example is:"),
        ]:
            self.assertFalse(read(changed)["candidates"])

    def test_user_output_is_not_selected_as_input(self):
        for text in (
            "The source produces this output:\n```\n<h3>Heading</h3>\n```",
            "The generated example is wrong\n```\n<p>**xyz**</p>\n```",
            "The result is wrong\n```md\n" + "[" * 18000 + "\n```",
            "markdown.markdown('hello',extension_configs={2:{}})",
            "from markdown import markdown as render\nrender = custom\nrender('# Title')",
        ):
            self.assertFalse(read(text)["candidates"])

    def test_mutations_and_rebindings_expire_literals(self):
        for text in (
            "from markdown2 import markdown\nmarkdown('# Title')",
            "from mistune import markdown\nmarkdown('# Title')",
            "import custom as markdown\nmarkdown.markdown('# Title')",
            "s='old'\ns += 'new'\nmarkdown.markdown(s)",
            "s='old'\ndel s\nmarkdown.markdown(s)",
            "s='old'\ns,x = 'new',1\nmarkdown.markdown(s)",
            "ext=[]\next.append('toc')\nmarkdown.markdown('# A', extensions=ext)",
            "ext=['toc']\next[0]='extra'\nmarkdown.markdown('# A', extensions=ext)",
            "m=Markdown()\nm.set_output_format('html')\nm.reset()\nm.convert('---')",
            "m=Markdown(extensions=['footnotes'],extension_configs={'footnotes':{'UNIQUE_IDS':True}})\nm.reset()\nm.convert('text')",
        ):
            with self.subTest(text=text):
                self.assertEqual(read(text)["candidates"], [])
        self.assertEqual(
            self.first('>>> markdown.markdown("""\n... # Top\n... """)')["source"], "\n# Top\n"
        )

    def test_configuration_beside_fenced_sources(self):
        intro = "Wrong output. Input:\n```md\n---\n```\n"
        self.assertFalse(read(intro + "extensions=read_extensions()")["candidates"])
        self.assertFalse(read(intro + "tab_length=width()")["candidates"])
        spec = self.first(intro + "output_format='html'\ntab_length=2")
        self.assertEqual(spec["options"], {"output_format": "html", "tab_length": 2})
        self.assertEqual(
            self.first(intro + "markdown_extensions:\n  - toc\n\n  - fenced_code")["extensions"],
            ["toc", "fenced_code"],
        )
        self.assertFalse(
            read(
                intro
                + "extensions=['markdown.extensions.toc']\nextension_configs={'toc':{'permalink':True}}"
            )["candidates"]
        )
        nested = """example = "markdown.markdown('quoted')"
markdown.markdown(example)"""
        self.assertEqual(
            [c["spec"]["source"] for c in read(nested)["candidates"]], ["markdown.markdown('quoted')"]
        )

    def test_explicit_configuration_must_use_the_declared_name(self):
        code = "markdown.markdown('# A',extensions=['markdown.extensions.toc'], extension_configs={'toc':{'permalink':True}})"
        self.assertFalse(read(code)["candidates"])
        spec = self.first(code.replace("'toc':", "'markdown.extensions.toc':"))
        self.assertEqual(spec["options"]["extension_configs"], {"toc": {"permalink": True}})

    def test_instance_with_literal_source(self):
        spec = self.first("""import markdown
>>> markdown.Markdown(extensions=['footnotes']).convert('Text[^1]')""")
        self.assertEqual(spec, {"source": "Text[^1]", "extensions": ["footnotes"], "operation": "convert"})

    def test_prompts_and_statement_evidence(self):
        for prompt, continuation in [(">>> ", "... "), ("In [7]: ", "   ...: ")]:
            text = f'{prompt}source = """\n{continuation}  * verbatim\n{continuation}"""\nmarkdown.markdown(source)'
            self.assertEqual(self.first(text)["source"], "\n  * verbatim\n")
        plain = '_text = """\n... this is the document\nWe would like to learn\n"""\nmarkdown(_text)'
        self.assertEqual(
            self.first(plain)["source"], "\n... this is the document\nWe would like to learn\n"
        )

    def test_prose_cues_precede_the_document(self):
        text = "Would not be rendered correctly\n```\n## Name\n```\nAny way to resolve this?\nWorking version\n```\n# Name\n```"
        self.assertEqual(self.first(text)["source"], "## Name")
        text = "Python-Markdown (with toc) renders unexpected identifiers\n**Input**:\n```\n# Top\n```"
        self.assertEqual(self.first(text)["extensions"], ["toc"])
        self.assertEqual(
            self.first("If I write this:\n\n`**hi**`\n\nThe result is wrong")["source"], "**hi**"
        )
        self.assertFalse(
            read("I would like to add this feature for output\n```md\n# Demo\n```")["candidates"]
        )

    def test_fence_attributes_with_and_without_command_line_choices(self):
        text = "attr_list breaks code\n````md\n``` {.test}\na\n```\n````"
        self.assertEqual(self.first(text)["extensions"], ["fenced_code", "attr_list"])
        self.assertEqual(
            self.first(text + "\nmarkdown_py -x attr_list input.md")["extensions"], ["attr_list"]
        )

    def test_explicit_failure_beats_working_control(self):
        spec = self.first("""markdown.markdown('**ok**') # works
markdown.markdown('**oops') # fails""")
        self.assertEqual(spec["source"], "**oops")

    def test_bundled_constructors_require_an_explicit_origin(self):
        src = """import markdown
from markdown.extensions.tables import TableExtension as T
from markdown.extensions import attr_list, toc
markdown.markdown('# A',extensions=[T(use_align_attribute=True), attr_list.AttrListExtension(), toc.TocExtension()])"""
        spec = self.first(src)
        self.assertEqual(spec["extensions"], ["tables", "attr_list", "toc"])
        self.assertEqual(spec["options"]["extension_configs"]["tables"], {"use_align_attribute": True})
        for variant in [
            src.replace("markdown.extensions.tables", "another.tables"),
            src.replace("T(use_align_attribute=True)", "T(formatter=f)"),
            src.replace("T(use_align_attribute=True)", "T(False)"),
            src.replace("toc.TocExtension()", "toc.OtherExtension()"),
        ]:
            with self.subTest(text=variant):
                self.assertFalse(read(variant)["candidates"])

    def test_explicit_cli_settings_precede_inference(self):
        report = "The TOC links are broken. Source:\n```md\n# Heading\n```\npython -m markdown example.md > output.html"
        self.assertEqual(self.first(report)["extensions"], [])
        self.assertEqual(
            self.first(report.replace("example.md", "-x toc example.md"))["extensions"], ["toc"]
        )
        self.assertFalse(read(report.replace("example.md", "-x third_party file"))["candidates"])

    def test_small_extension_list_is_data_only(self):
        text = "The table of contents link is wrong. Input:\n```md\n## Hello\n```\n```yaml\nmarkdown_extensions:\n- attr_list\n- toc:\n    permalink: true\n```"
        spec = self.first(text)
        self.assertEqual(spec["extensions"], ["attr_list", "toc"])
        self.assertEqual(spec["operation"], "convert")
        self.assertEqual(spec["options"]["extension_configs"], {"toc": {"permalink": True}})
        for token in ["!!name", "!include config", "!!foo &myConfig", "*", "foo: value"]:
            with self.subTest(token=token):
                self.assertFalse(read(text.replace("true", token))["candidates"])

    def test_inline_document_and_line_separator(self):
        self.assertEqual(self.first("`\\__init__` renders as `<p>init</p>`")["source"], "\\__init__")
        self.assertEqual(self.first("markdown('hello\\u2028world')")["source"], "hello\u2028world")

    def test_slug_helpers_do_not_authorize_extensible_callbacks(self):
        spec = self.first(
            "from markdown.extensions.toc import slugify_unicode\nslugify_unicode('È un test','-')"
        )
        self.assertEqual(spec, {"operation": "slugify_unicode", "source": "È un test", "separator": "-"})
        result = engine.run("markdown", spec, ["3.4.4", "3.11.5"])
        self.assertEqual(
            [r["result"]["value"]["slug"] for r in result["releases"]], ["è-un-test", "è-un-test"]
        )
        for change in [{"operation": "other"}, {"separator": "foo"}, {"options": {}}]:
            with self.assertRaises(ValueError):
                validate("markdown", {**spec, **change})
        self.assertFalse(read("from elsewhere import slugify\nslugify('x','-')")["candidates"])

    def test_abbreviation_definition_is_part_of_the_input(self):
        text = (
            "Abbreviation expanded incorrectly\n```\n*[ABC]: Alpha Beta\n```\nSource:\n```md\nTest ABC\n```"
        )
        item = self.first(text)
        self.assertEqual(item["extensions"], ["abbr"])
        self.assertEqual(item["source"], "*[ABC]: Alpha Beta\n\nTest ABC")

    def test_only_a_unique_explicit_html_expectation_is_compared(self):
        prefix = "Wrong HTML rendering\nInput:\n```md\n**A**\n```\n"
        target = "Expected HTML:\n```html\n<p><strong>A</strong></p>\n```\n"
        data = {"report": {"repository": SOURCE, "body": prefix + target}}
        sample = service.plan(data)["candidates"][0]
        self.assertEqual(sample["expected"]["value"], {"html": "<p><strong>A</strong></p>"})
        result = service.investigate(
            {**data, "id": sample["id"], "versions": ["3.4.4", "3.11.5"], "confirmed": True}
        )
        self.assertEqual(result["matching"], ["3.4.4", "3.11.5"])
        for suffix in [
            target + target,
            target.replace("Expected", "Actual"),
            target.replace(">A<", ">...<"),
        ]:
            self.assertNotIn("expected", read(prefix + suffix)["candidates"][0])

    def test_transport_newlines_do_not_hide_or_change_the_html_expectation(self):
        example = "Wrong output\nInput:\n```md\nA\n\nB\n```\nExpected HTML:\n```html\n<p>A</p>\n<p>B</p>\n```\n".replace(
            "\n", "\r\n"
        )
        candidate = read(example)["candidates"][0]
        self.assertEqual(candidate["expected"]["value"], {"html": "<p>A</p>\n<p>B</p>"})
        self.assertIn(candidate["expected"]["evidence"], example)

    def test_document_not_html_or_expected_output(self):
        text = """Tables gives wrong alignment.
Input:
```markdown
A | B
--- | :---:
1 | 2
```
Expected:
```
<table>...</table>
```
Actual output:
```html
<table><tbody></tbody></table>
```"""
        for example in (text, text.replace("\n", "\r\n")):
            spec = self.first(example)
            self.assertTrue(spec["source"].startswith("A | B"))
            self.assertEqual(spec["extensions"], ["tables"])
            self.assertEqual(len(read(example)["candidates"]), 1)

    def test_nested_fences_and_whitespace(self):
        spec = self.first("Wrong fenced code rendering\n````md\n```python\nx = 1\n```\n````")
        self.assertEqual(spec["source"], "```python\nx = 1\n```")
        self.assertEqual(spec["extensions"], ["fenced_code"])
        self.assertEqual(
            self.first("Rendering fails. Input\n\n    # Heading\n\n        code")["source"],
            "# Heading\n\n    code",
        )

    def test_external_file_and_dynamic_arguments_never_run(self):
        for text in [
            "markdown.markdown(open('abc').read())",
            "markdown.markdown(load())",
            "markdown.markdown(f'{value}')",
            "markdown.markdown('*x*',extensions=['my_app.ext'])",
            "markdown.markdown('hello',extensions=[MyExtension()])",
            "markdown.markdown('hello', output='example.html')",
            "markdown.markdown('hello', **config)",
            "markdown.markdown('hello', extensions='extra')",
            "markdown.markdownFromFile(input='doc.md',output='index.html')",
            "data='x'\ndata = reader()\nmarkdown.markdown(data)",
            "Feature request: add new parser\nmarkdown.markdown('**example**')",
            "The document is missing. See the attached file.",
            "The expected output is\n```\n<p>one</p>\n```",
            "This fails in pymdownx.test\n```markdown\n# Title\n```",
        ]:
            with self.subTest(text=text), patch.object(engine, "run", side_effect=AssertionError):
                self.assertEqual(read(text)["candidates"], [])

    def test_no_foreign_rendering_settings(self):
        base = {"operation": "render", "extensions": [], "source": "*hi*"}
        for patch_data in [
            {"source": "<script>ignored</script>"},
            {"source": " "},
            {"source": 112},
            {"source": "\x02token\x03"},
            {"source": "| " * 121},
            {"source": "> " * 16 + "word"},
            {"extensions": ["__main__"]},
            {"extensions": ["extra", "extra"]},
            {"extensions": [[]]},
            {"extensions": ["toc"], "options": {"extension_configs": {"toc": {"slugify": "run"}}}},
            {
                "extensions": ["tables"],
                "options": {"extension_configs": {"tables": {"use_align_attribute": 1}}},
            },
            {"extensions": ["toc"], "options": {"extension_configs": {"toc": {"permalink": "<div>"}}}},
            {"extensions": ["toc"], "options": {"extension_configs": {"toc": {"toc_depth": "3-8"}}}},
            {"options": {"output_format": "html<script>"}},
            {"options": {"tab_length": 0}},
            {"options": {"extension_configs": {"extra": {}}}},
            {"options": {"extensions": []}},
            {"prior": "prior"},
            {"reset": True},
            {"operation": []},
        ]:
            with self.subTest(patch=patch_data), self.assertRaises(ValueError):
                validate("markdown", {**base, **patch_data})

    def test_package_specific_version(self):
        self.assertEqual(
            read("Python-Markdown 3.10 fails to render the input")["reported"]["version"], "3.10"
        )
        self.assertIsNone(read("Python 3.12 on Linux")["reported"]["version"])

    def test_receipt_revalidation(self):
        inputs = {"report": {"package": "markdown", "body": "markdown.markdown('a **b**')"}}
        item = service.plan(inputs)["candidates"][0]
        result = service.investigate(
            {**inputs, "confirmed": True, "versions": ["3.4.4", "3.11.5"], "id": item["id"]}
        )
        self.assertEqual(result["observed"], 2)
        self.assertEqual(result["releases"][0]["result"]["value"]["html"], "<p>a <strong>b</strong></p>")
        self.assertTrue(engine.replay(result["receipt"])["comparison"]["matches"])
        self.assertNotIn("report", json.loads(result["receipt"]))

    def test_all_builtins_and_control_on_earliest_and_latest_wheels(self):
        builtins = list(EXTENSIONS)
        for group in (builtins[:9], builtins[9:]):
            spec = {"operation": "convert", "source": "# Title\n\nA | B\n--|--\nx | y", "extensions": group}
            result = engine.run("markdown", spec, ["3.4.4", "3.11.5"])
            self.assertEqual(result["observed"], 2)
            for row in result["releases"]:
                self.assertIn("html", row["result"]["value"])
