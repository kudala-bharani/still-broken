"""Invented packages only. The planner must never import them or run report code."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from workbench import bound_exports, contract, evidence, index

CLASS = """class Reader:
    def __init__(self, *, strict=False):
        self.strict = strict

    def read(self, value, /, *, scale=1):
        return value
"""
EXPORT = "_shared = Reader()\nread = _shared.read\n"
INIT = "from .decoder import read\n"
REPORT = "from booklet import read\nread('raw')"


def catalog(source=CLASS + EXPORT, init=INIT):
    # Discard the checkout before discovery. All lookups must use the snapshot.
    with tempfile.TemporaryDirectory() as folder:
        package = Path(folder) / "src" / "booklet"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text(init)
        (package / "decoder.py").write_text(source)
        return contract.Catalog(index.scan(Path(folder)))


class BoundExports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = catalog()

    def one(self, text, book=None):
        rows = bound_exports.examples(text, book or self.book)
        self.assertEqual(len(rows), 1, text)
        row = rows[0]
        self.assertIn(row["evidence"], text)
        self.assertIn(row["basis"], text)
        self.assertEqual(row["origin"], "default_instance")
        self.assertIn("default instance", row["mapping"])
        self.assertIn("fresh booklet.decoder.Reader()", row["mapping"])
        self.assertIn("state may differ", row["mapping"])
        return row

    def test_validated_fresh_instance_and_unmodified_catalog(self):
        before = self.book.snapshot.digest, set(self.book.roots), set(self.book.methods)
        text = """When I open a booklet this assertion fails.

```python
from booklet import read
assert read(('é', b'aa'), scale=2) == ['ok']
```"""
        with (
            patch("ast.parse", side_effect=AssertionError),
            patch("workbench.isolate.run", side_effect=AssertionError),
        ):
            row = self.one(text)
        self.assertEqual(row["line"], 5)
        self.assertEqual(row["evidence"], text.splitlines()[4])
        self.assertEqual(row["basis"], row["evidence"])
        self.assertIs(row["assertion"], True)
        self.assertEqual(row["expected"], {"status": "ok", "value": ["ok"]})
        spec = row["spec"]
        self.assertEqual(contract.call_text(spec), "booklet.decoder.Reader().read(('é', b'aa'), scale=2)")
        self.assertEqual(evidence.parse_call(contract.call_text(spec), self.book), spec)
        self.assertEqual(self.book.validate(spec)["path"], "src/booklet/decoder.py")
        self.assertEqual(before, (self.book.snapshot.digest, set(self.book.roots), set(self.book.methods)))
        with self.assertRaises(ValueError):
            self.book.resolve("booklet.read")
        self.assertNotIn("booklet.decoder", sys.modules)

    def test_explicit_imports_and_exact_qualified_names(self):
        for prelude, name in (
            ("from booklet import read as load", "load"),
            ("from booklet import decoder", "decoder.read"),
            ("from booklet import decoder as d", "d.read"),
            ("from booklet.decoder import read", "read"),
            ("import booklet", "booklet.read"),
            ("import booklet as b", "b.read"),
            ("import booklet.decoder", "booklet.decoder.read"),
            ("import booklet.decoder as decoder", "decoder.read"),
            ("", "booklet.read"),
            ("", "booklet.decoder.read"),
        ):
            with self.subTest(name=name, prelude=prelude):
                row = self.one(f"{prelude}\nassert None is {name}('raw')")
                self.assertEqual(row["expected"], {"status": "ok", "value": None})
                self.assertEqual(row["spec"]["method_args"], ["raw"])
                self.assertTrue(row["assertion"])

    def test_direct_constructor_and_public_submodule_without_reexport(self):
        book = catalog(CLASS + "read = Reader().read\n", "")
        self.assertEqual(bound_exports.examples(REPORT, book), [])
        row = self.one("from booklet import decoder as d\nprint(d.read('a'))", book)
        self.assertIsNone(row["expected"])
        self.assertFalse(row["assertion"])
        self.assertEqual(row["basis"], "")

    def test_classic_object_base_and_unrelated_declarations(self):
        for source in (
            "class Reader(object):\n    def read(self, value): return value\n",
            CLASS.replace("class Reader:", "class Reader(object):"),
        ):
            with self.subTest(source=source):
                row = self.one(REPORT, catalog(source + EXPORT))
                self.assertEqual(row["spec"]["args"], [])
                shadow = catalog("from app import Base as object\n" + source + EXPORT)
                self.assertEqual(bound_exports.examples(REPORT, shadow), [])
        other = """import re
pattern = re.compile("ab")
class InvalidData(ValueError): pass
async def unrelated(): pass
"""
        extra = """    def reset(self): pass
    @property
    def strict_mode(self): return self.strict
"""
        source = other + CLASS + extra + EXPORT + "reset = _shared.reset\n"
        self.one(REPORT, catalog(source, INIT + "__all__ = ('read',)"))
        self.assertEqual(bound_exports.examples(REPORT, catalog(source + "did_reset = reset()")), [])

    def test_intent_uses_the_report_function_and_preserves_quotes(self):
        text = "from booklet import read as load\nload(1) # should raise ValueError"
        with patch("workbench.intent.resolve", wraps=bound_exports.intent.resolve) as resolve:
            row = self.one(text)
        resolve.assert_called_once_with(text, "booklet.read(1)", 2)
        self.assertEqual(row["expected"], {"status": "exception", "exception": "ValueError"})
        self.assertEqual(row["basis"], "should raise ValueError")
        self.assertIs(row["assertion"], False)
        self.assertIsNone(self.one(REPORT + "  # got 42")["expected"])
        self.assertIsNone(self.one(REPORT + "  # expected 2 or 4")["expected"])
        self.assertIsNone(self.one(REPORT + "  # another('raw') should return 2")["expected"])

    def test_markdown_and_multiline_evidence(self):
        text = (
            "Repro\r\n\r\n```py\r\nfrom booklet import read\r\nassert read(\r\n    'hi'\r\n) == 'HI'\r\n```"
        )
        row = self.one(text)
        self.assertEqual(row["line"], 5)
        self.assertEqual(row["basis"], "assert read(\r\n    'hi'\r\n) == 'HI'")
        report = "```pycon\n>>> from booklet import read\n>>> read(0)\n```\nExpected 1."
        self.assertEqual(self.one(report)["expected"], {"status": "ok", "value": 1})

    def test_plain_report_with_title_and_expected_output(self):
        text = "Uppercase mismatch\n\n" + REPORT + "\nI expected 'RAW'."
        row = self.one(text)
        self.assertEqual(row["line"], 4)
        self.assertEqual(row["expected"], {"status": "ok", "value": "RAW"})

    def test_independent_examples_do_not_share_imports(self):
        text = (
            "```python\n"
            + REPORT
            + "\n```\n```python\nread(3)\n```\n```py\nassert booklet.read(4) == 5\n```"
        )
        rows = bound_exports.examples(text, self.book)
        self.assertEqual([r["line"] for r in rows], [3, 9])
        self.assertEqual([r["spec"]["method_args"] for r in rows], [["raw"], [4]])

    def test_no_guessing_shadowing_or_uncertain_flow(self):
        for report in (
            "read('booklet')",
            "decoder.read('booklet')",
            "from other import read\nread('booklet')",
            "from booklet import *\nread('a')",
            "from .booklet import read\nread('a')",
            "import booklet.read as r\nr('a')",
            "import booklet.read\nbooklet.read('a')",
            "import booklet.decoder.read\nbooklet.decoder.read('a')",
            "from booklet import read\nfrom other import read\nread(1)",
            "from other import read\n" + REPORT,
            "import booklet as b\nb = other\nb.read(1)",
            "import booklet\nbooklet.read = alternate\nbooklet.read(1)",
            "import booklet\nbooklet.decoder._shared.reset()\nbooklet.read('x')",
            REPORT + "\nread('second')",
            "from booklet import read\nif enabled:\n    read(1)",
            "if enabled:\n    from booklet import read\nread(1)",
            "def test_case(read):\n    from booklet import read\n    read(1)",
            "from booklet import read\nif bad syntax\nread(1)",
            "from booklet import read\nread(1)[0]",
            "from booklet import read\nassert read('x') is 3",
            'booklet.read("""raw\n>>> literal prompt""")',
            'booklet.read("hello\\\n   world")',
            "```text\n" + REPORT + "\n```",
            "> from booklet import read\n> read('abc')",
        ):
            with self.subTest(report=report):
                self.assertEqual(bound_exports.examples(report, self.book), [])

    def test_unsupported_inputs_and_signature_mismatches(self):
        for arg in (
            "",
            "'x', 1",
            "value=1",
            "'x', bad=1",
            "'x', scale=1, scale=2",
            "variable",
            "source()",
            "a := 1",
            "f'{x}'",
            "*[1]",
            "**{'value': 'x'}",
            "2 ** 10",
            "1e999",
            "9007199254740992",
            "{'$kind': 'bytes'}",
            "'\\ud800'",
        ):
            with self.subTest(arg=arg):
                self.assertEqual(bound_exports.examples(f"booklet.read({arg})", self.book), [])

    def test_mutation_aliasing_and_nondefault_construction(self):
        for binding in (
            "read = Reader(strict=True).read",
            "_shared = Reader(True)\nread = _shared.read",
            "read = factory().read",
            "_shared = Reader()\n_shared.strict = True\nread = _shared.read",
            "_shared = Reader()\n_shared.prepare()\nread = _shared.read",
            EXPORT + "copy = _shared",
            EXPORT + "register(_shared)",
            EXPORT + "read('warm up')",
            EXPORT + "read = other",
            EXPORT + "_shared = Reader()",
            EXPORT + "Reader = Replacement",
            EXPORT + "Reader.read = alternate",
            EXPORT + "if flag:\n    read = other",
            EXPORT + "from somewhere import *",
            "read = _shared.read\n_shared = Reader()",
            "read = getattr(Reader(), 'read')",
            "read = Reader().write",
        ):
            with self.subTest(binding=binding):
                self.assertEqual(bound_exports.examples(REPORT, catalog(CLASS + binding)), [])

    def test_reject_modified_descriptors_unknown_constructors_and_ambiguous_classes(self):
        for source in (
            CLASS.replace("strict=False", "strict"),
            CLASS.replace("class Reader:", "class Reader(Base):"),
            CLASS.replace("class Reader:", "class Reader(metaclass=Magic):"),
            "@decorate\n" + CLASS,
            CLASS.replace("def read", "@decorate\n    def read"),
            CLASS.replace("def read", "async def read"),
            CLASS.replace("def read", "@staticmethod\n    def read"),
            CLASS.replace("def __init__", "async def __init__"),
            CLASS.replace("self.strict = strict", "self.read = replaced"),
            CLASS.replace("self.strict = strict", "setattr(self, key, fn)"),
            CLASS.replace("self.strict = strict", "object.__setattr__(self, 'read', fn)"),
            CLASS.replace("self.strict = strict", "self.__class__ = Replacement"),
            CLASS + "    def __getattribute__(self, name): pass\n",
            CLASS + "    def __new__(cls): pass\n",
            CLASS + "    def read(self, value): pass\n",
            CLASS + CLASS,
        ):
            with self.subTest(source=source):
                self.assertEqual(bound_exports.examples(REPORT, catalog(source + EXPORT)), [])

    def test_requires_unambiguous_package_exports(self):
        for init in (
            "",
            "from .decoder import *",
            "from .decoder import read as other",
            "from .other import read",
            "from .decoder import other as read",
            INIT + "from .other import read",
            INIT + "read = replacement",
            INIT + "if flag:\n    read = another",
            INIT + "def __getattr__(name): pass",
            INIT + "__all__ = ['other']",
            INIT + "__all__ = list(globals())",
            INIT + "from .decoder import _shared\n_shared.strict = True",
            INIT + "def side_effect(value=read('other')): pass",
        ):
            with self.subTest(init=init):
                self.assertEqual(bound_exports.examples(REPORT, catalog(init=init)), [])
        shadow = catalog(init=INIT + "from .other import decoder")
        self.assertEqual(
            bound_exports.examples("from booklet import decoder\ndecoder.read('x')", shadow), []
        )

    def test_never_runs_embedded_code_and_bounds_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "marker"
            payload = f"open({str(marker)!r}, 'w')"
            self.assertEqual(bound_exports.examples(f"booklet.read({payload})", self.book), [])
            self.assertEqual(bound_exports.examples(REPORT, catalog(CLASS + EXPORT + payload)), [])
            self.assertFalse(marker.exists())
        self.assertEqual(bound_exports.examples("booklet.read('" + "x" * 1200 + "')", self.book), [])
        self.assertEqual(
            bound_exports.examples("booklet.read(" + "[" * 8000 + "1" + "]" * 8000 + ")", self.book), []
        )

    def test_cheap_rejection_and_worker_failures(self):
        with patch("subprocess.run", side_effect=AssertionError):
            for text in (
                None,
                "",
                "read(1)",
                "booklet.read",
                "booklet.write(3)",
                "other.read('x')",
                REPORT * 1100,
            ):
                self.assertEqual(bound_exports.examples(text, self.book), [])
        for failure in (subprocess.TimeoutExpired("parse", 3), OSError()):
            with patch("subprocess.run", side_effect=failure):
                self.assertEqual(bound_exports.examples(REPORT, self.book), [])
        for response in (b"{bad json", b"{}", b"[[0,1,null,null,null,null,[],{},null]]", b"x" * 160001):
            with patch("subprocess.run") as run:
                run.return_value.stdout = response
                self.assertEqual(bound_exports.examples(REPORT, self.book), [])


if __name__ == "__main__":
    unittest.main()
