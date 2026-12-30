"""Static API metadata and retrieval checks against invented local modules."""

import os
from pathlib import Path
import tempfile
from textwrap import dedent
import unittest

from workbench.index import scan


@unittest.skipUnless(hasattr(os, "O_NOFOLLOW") and os.scandir in os.supports_fd, "Requires POSIX dir_fd")
class RetrievalTests(unittest.TestCase):
    def project(self, files):
        with tempfile.TemporaryDirectory(prefix="stillbroken-rank-") as directory:
            for path, value in files.items():
                file = Path(directory) / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(dedent(value).lstrip("\n"), encoding="utf-8")
            return scan(Path(directory))

    def test_parameter_kinds_annotations_and_defaults(self):
        index = self.project(
            {
                "parser.py": '''
            async def parse(value: str, /, size=2, *flags, key, strict: bool = False, **extra) -> list[int]:
                """Read one record.

                >>> parse("abc", key=2)
                >>> parse(get_data(), key=2)
                """
                return []
            def end_only(x, y, /): pass
            def opts(*, width=None): pass
            def _internal(): pass
        '''
            }
        )
        parse, end_only, opts = index.symbols
        self.assertEqual(parse["name"], "parse")
        self.assertEqual(parse["kind"], "function")
        self.assertTrue(parse["async"])
        self.assertEqual((parse["line"], parse["end"]), (1, 7))
        self.assertEqual(parse["doc"], "Read one record.")
        self.assertEqual(parse["examples"], ["parse('abc', key=2)"])
        self.assertEqual(
            parse["signature"],
            "parse(value: str, /, size=2, *flags, key, strict: bool = False, **extra) -> list[int]",
        )
        self.assertEqual(
            [p["kind"] for p in parse["params"]],
            [
                "positional_only",
                "positional_or_keyword",
                "var_positional",
                "keyword_only",
                "keyword_only",
                "var_keyword",
            ],
        )
        self.assertEqual([p["required"] for p in parse["params"]], [True, False, False, True, False, False])
        self.assertEqual(parse["params"][4]["default"], "False")
        self.assertEqual(end_only["signature"], "end_only(x, y, /)")
        self.assertEqual(opts["signature"], "opts(*, width=None)")

    def test_overload_descriptor_constructor_and_method_handling(self):
        index = self.project(
            {
                "src/codec.py": """
            from typing import overload
            @overload
            def read(s: str) -> str: ...
            def read(s): return s
            class Reader:
                def __init__(self, encoding='utf-8', *, errors='raise'): pass
                @property
                def format(self): pass
                def _hidden(self): pass
                def parse(self, data): pass
                @classmethod
                def make(cls, data=None): pass
                @staticmethod
                def check(value): pass
            class Child(Reader): pass
            class _Secret:
                def exposed(self): pass
        """
            }
        )
        rows = {r["name"]: r for r in index.symbols}
        self.assertEqual(set(rows), {"read", "Reader", "parse", "make", "check", "Child"})
        self.assertEqual(rows["read"]["line"], 4)
        self.assertEqual(rows["Reader"]["signature"], "Reader(encoding='utf-8', *, errors='raise')")
        self.assertEqual(rows["parse"]["signature"], "parse(data)")
        self.assertEqual(rows["make"]["signature"], "make(data=None)")
        self.assertEqual(rows["check"]["signature"], "check(value)")
        for name, binding in (("parse", "instance"), ("make", "class"), ("check", "static")):
            self.assertEqual(rows[name]["owner"], "Reader")
            self.assertEqual(rows[name]["kind"], "method")
            self.assertEqual(rows[name]["binding"], binding)
        self.assertFalse(rows["Child"]["signature_known"])
        self.assertEqual(rows["Child"]["signature"], "Child(…)")

    def test_dataclass_constructor_flags_are_read_statically(self):
        index = self.project(
            {
                "orders.py": """
            from dataclasses import dataclass, field, KW_ONLY
            from typing import ClassVar
            @dataclass(frozen=True)
            class Order:
                total: int
                pending: bool = False
                shared: ClassVar[str] = 'usd'
                id: int = field(init=False)
                _: KW_ONLY
                notes: list = field(default_factory=list)
                kind: str = 'cash'
        """
            }
        )
        (row,) = index.symbols
        self.assertTrue(row["signature_known"])
        self.assertEqual(
            row["signature"],
            "Order(total: int, pending: bool = False, *, notes: list = <factory>, kind: str = 'cash')",
        )
        self.assertEqual(row["params"][2]["factory"], "list")
        self.assertFalse(row["params"][2]["required"])

    def test_relative_exports_star_alias_and_class_instance_call_links(self):
        index = self.project(
            {
                "src/books/__init__.py": "from .public import *",
                "src/books/public.py": "from .facade import *",
                "src/books/facade/__init__.py": """
                from .._reader import Reader as Engine, parse as read, other
                __all__ = ["Engine", "read"]
            """,
                "src/books/_reader.py": """
                def parse(data): pass
                def other(data): pass
                class Reader:
                    def __init__(self, kind): pass
                    def decode(self, value): pass
            """,
                "tests/test_decode.py": """
                import books as b
                from books import read as consume
                class TestRoundtrip:
                    def test_literal(self):
                        assert consume("simple")
                        assert consume(make_data())
                    def test_instance(self):
                        reader = b.Engine('json')
                        assert reader.decode([1, -2])
                        assert b.Engine("txt").decode("one")
            """,
            }
        )
        rows = {r["name"]: r for r in index.symbols}
        self.assertIn("books.read", rows["parse"]["aliases"])
        self.assertNotIn("books.other", rows["other"]["aliases"])
        self.assertIn("books.Engine.decode", rows["decode"]["aliases"])
        self.assertEqual(rows["parse"]["examples"], ["parse('simple')"])
        self.assertIn("decode([1, -2])", rows["decode"]["examples"])
        self.assertIn("decode('one')", rows["decode"]["examples"])
        result = index.search("books.Engine.decode([2]) yields an unexpected result")
        self.assertEqual(result["symbols"][0]["name"], "decode")
        test = result["tests"][0]
        self.assertEqual(test["name"], "TestRoundtrip.test_instance")
        self.assertEqual(test["calls"], ["books._reader.Reader", "books._reader.Reader.decode"])
        self.assertEqual(test["signals"]["linked_symbol"], "books._reader.Reader.decode")
        self.assertIn("reader.decode", index.source(test["path"], test["line"], test["end"]))

    def test_local_alias_wildcard_and_shadowing_in_tests(self):
        index = self.project(
            {
                "widgets.py": "def adapt(value): pass\nconvert = adapt",
                "tests/test_one.py": """
                from widgets import adapt
                def test_shadow(adapt):
                    assert adapt("from fixture")
                def test_local():
                    from widgets import adapt as fn
                    assert fn("local")
                def test_dynamic():
                    assert adapt(value())
                    assert adapt(*data)
                    assert adapt(**options)
                    assert adapt({"a": 1, **more})
            """,
                "tests/test_two.py": """
                from widgets import *
                def test_star():
                    assert convert({1: [2, None]})
            """,
            }
        )
        (row,) = index.symbols
        self.assertIn("widgets.convert", row["aliases"])
        self.assertEqual(row["examples"], ["adapt('local')", "adapt({1: [2, None]})"])
        tests = {r["name"]: r for r in index.search("test_shadow widgets.adapt")["tests"]}
        self.assertEqual(tests["test_shadow"]["calls"], [])
        self.assertEqual(tests["test_star"]["calls"], ["widgets.adapt"])
        self.assertEqual(tests["test_dynamic"]["calls"], ["widgets.adapt"])

    def test_qualified_references_and_aliases_beat_ambiguous_common_names(self):
        index = self.project(
            {
                "src/money/__init__.py": "from .exchange import convert",
                "src/money/exchange.py": "def convert(value): return value / 2",
                "src/weather.py": "def convert(value): return value - 273.15",
                "src/measurements.py": "def convert(value): return value * 100",
                "tests/test_exchange.py": """
                from money import convert as price
                def test_reciprocal():
                    assert price(4) == 2
            """,
                "tests/test_weather.py": """
                from weather import convert
                def test_convert():
                    assert convert(273.15) == 0
            """,
            }
        )
        for query in (
            "money.convert(10)",
            "from money import convert\nconvert(10)",
            "import money as m\nm.convert(10)",
            "money.exchange.convert",
        ):
            result = index.search(query, limit=1)
            self.assertEqual(result["symbols"][0]["module"], "money.exchange")
            self.assertEqual(result["symbols"][0]["signals"]["reference"], 1.0)
            self.assertEqual(result["tests"][0]["name"], "test_reciprocal")
        result = index.search("test_reciprocal fails")
        self.assertEqual(result["symbols"][0]["module"], "money.exchange")
        self.assertEqual(result["symbols"][0]["signals"]["linked_test"], "test_reciprocal")
        self.assertEqual(result, index.search("test_reciprocal fails"))

    def test_traceback_and_github_line_references_prefer_the_enclosing_method(self):
        index = self.project(
            {
                "src/bag/units.py": """
                class Unit:
                    def scale(self):
                        return 1
                    def divide(self):
                        return 1 / 0
            """,
                "src/other/units.py": "def scale(): return 2",
            }
        )
        for reference in (
            'File "/opt/site-packages/bag/units.py", line 5',
            "bag/units.py:5",
            "src/bag/units.py#L5",
            r"C:\site-packages\bag\units.py:5",
        ):
            row = index.search(reference, limit=1)["symbols"][0]
            self.assertEqual(row["name"], "divide")
            self.assertTrue(row["signals"]["line"])

    def test_dense_semantic_retrieval_adds_evidence_without_shared_terms(self):
        index = self.project(
            {
                "domain.py": '''
            def garage():
                """Car and truck repair for motor vehicles."""
            def nutrition():
                """Calculate daily food intake recommendations for a vegetarian diet."""
            def current_rate():
                """Calculate the foreign exchange between currencies and convert dollar prices."""
            def paint():
                """Draw a landscape using blue and green colors."""
            def visitor():
                """Read and write a web browser session cookie."""
            def compound():
                """Predict future investment value for bank deposits."""
        '''
            }
        )
        row = index.search("automobile", 1)["symbols"][0]
        self.assertEqual(row["name"], "garage")
        self.assertEqual(row["signals"]["bm25"], 0.0)
        self.assertGreater(row["signals"]["cosine"], 0.2)
        row = index.search("truck repairs", 1)["symbols"][0]
        self.assertEqual(row["name"], "garage")
        self.assertGreater(row["signals"]["bm25"], 0.0)

    def test_import_cycles_terminate_and_do_not_make_up_symbols(self):
        index = self.project(
            {
                "src/a.py": "from b import missing\nfrom b import *\ndef real(): pass",
                "src/b.py": "from a import missing\nfrom a import *",
                "test_a.py": "from b import missing\ndef test_failure(): missing()",
            }
        )
        self.assertEqual([s["name"] for s in index.symbols], ["real"])
        self.assertEqual(index.search("test_failure")["tests"][0]["calls"], [])
