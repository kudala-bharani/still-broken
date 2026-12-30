"""Direct lookup is a UI convenience independent of the frozen report scorer."""

from unittest import TestCase
from unittest.mock import patch

from scripts.index_tests import definitions
from stillbroken import project
from stillbroken.related import rank, related
from stillbroken.retrieval import CURRENT, MODES, index, rank as frozen_rank


def local_project(source: bytes, *paths: str) -> project.Project:
    tests = [row for path in paths for row in definitions(source, path, "")]
    return project.build({"tests": tests, "skipped": 0})


class RelatedTests(TestCase):
    def test_pasted_id_is_resolved_from_the_index_without_ranking(self):
        path = "tests/test_arguments.py"
        name = "test_nargs_envvar"
        node = f"{path}::{name}"
        with patch("stillbroken.related.rank", side_effect=AssertionError("unexpected ranking")):
            precise = related({"package": "click", "report": {"body": f" \n{node}\t"}})
            shared = related({"package": "click", "report": {"title": name}})
        for method in MODES:
            (hit,) = precise["results"][method]
            self.assertEqual(hit["node"], node)
            self.assertEqual(hit["matches"], [name])
            self.assertIsNone(hit["dense_rank"])
            self.assertIsNone(hit["keyword_rank"])
            blob = f"https://github.com/pallets/click/blob/{precise['ref']}"
            self.assertEqual(hit["url"], f"{blob}/{path}#L{hit['line']}-L{hit['end']}")
            self.assertEqual(
                [h["path"] for h in shared["results"][method]],
                [path, "tests/test_options.py"],
            )

    def test_local_class_qualified_name_and_first_definition_per_module(self):
        source = b"""class TestCart:
    def test_price(self): pass
class TestProduct:
    def test_price(self): pass
"""
        paths = [f"catalog tests/test_{letter}.py" for letter in "abcd"]
        checkout = local_project(source, *paths)

        def lookup(query):
            return related({"package": "project", "report": {"body": query}}, project=checkout)["results"]

        with patch("stillbroken.related.rank", side_effect=AssertionError("unexpected ranking")):
            bare = lookup("test_price")
            qualified = lookup("TestProduct::test_price")
            full = lookup(f"{paths[-1]}::TestCart::test_price")
        for method in MODES:
            self.assertEqual([h["path"] for h in bare[method]], paths[:3])
            self.assertEqual([h["line"] for h in bare[method]], [2, 2, 2])
            self.assertEqual([h["line"] for h in qualified[method]], [4, 4, 4])
            (hit,) = full[method]
            self.assertEqual(hit["path"], paths[-1])
            self.assertIsNone(hit["url"])

    def test_embedded_identifier_is_still_filtered_by_the_report_scorer(self):
        report = {"title": "test_nargs_envvar", "body": "Hidden shell completion"}
        with patch("stillbroken.related.rank", wraps=rank) as scorer:
            actual = related({"package": "click", "report": report})
            scorer.assert_called_once()
        expected = related({"package": "click", "report": {"body": report["body"]}})
        self.assertEqual(actual, expected)

    def test_stopword_only_checkout_can_still_resolve_its_own_test(self):
        checkout = local_project(b"def test_get(): pass\n", "test_get.py")
        self.assertEqual(checkout.index.avg_size, 0)
        with patch("stillbroken.related.rank", side_effect=AssertionError("unexpected ranking")):
            data = related({"package": "project", "report": {"body": "read a value"}}, project=checkout)
            direct = related({"package": "project", "report": {"body": "test_get"}}, project=checkout)
        self.assertEqual(data["results"], {method: [] for method in MODES})
        for method in MODES:
            (hit,) = direct["results"][method]
            self.assertEqual(hit["node"], "test_get.py::test_get")

    def test_group_keeps_exact_frozen_order_and_only_same_file_contributors(self):
        additional = 0
        for package, version in CURRENT.items():
            idx = index(package, version)
            for text in (
                "shell completion hidden commands",
                "round decimals",
                "JSONPath regex filter",
                "trailing characters in command names",
                "tests/test_user.py",
            ):
                actual, original = rank(idx, text, ""), frozen_rank(idx, text, "")
                for method in MODES:
                    with self.subTest(pkg=package, prompt=text, mode=method):
                        groups = actual[method]
                        self.assertEqual([g[0] for g in groups], original[method][:3])
                        for group in groups:
                            self.assertTrue(1 <= len(group) <= 3)
                            self.assertEqual(len({r.test["name"] for r in group}), len(group))
                            self.assertEqual({r.test["path"] for r in group}, {group[0].test["path"]})
                            additional += len(group) - 1
        self.assertGreater(additional, 0)

    def test_local_additional_matches_never_export_local_paths_or_body_strings(self):
        checkout = local_project(
            b"def test_cart(): pass\ndef test_cart_price(): print('private-text')\ndef test_cart_id(): pass",
            "tests/test_cart.py",
        )
        data = related({"package": "project", "report": {"body": "cart price"}}, project=checkout)
        hit = data["results"]["keyword"][0]
        self.assertEqual(len(hit["also"]), 2)
        for pointer in [hit, *hit["also"]]:
            self.assertIsNone(pointer["url"])
            self.assertEqual(pointer["path"], "tests/test_cart.py")
            self.assertNotIn("private-text", str(pointer))
