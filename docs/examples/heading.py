"""Check the final HTML with the Python-Markdown installed in this environment."""
# Measurement receipt SHA-256 909b11250f31a37badf29ee62c68688c00fbdcf3a1fd99a593846fb42f7a5847
# Expected HTML from Python-Markdown 3.11.4

import unittest

import markdown


class MarkdownRegression(unittest.TestCase):
    def test_rendered_html(self):
        source = "# Release notes {: data-toc-label }"
        expected = '<h1 id="release-notes">Release notes</h1>'
        actual = markdown.markdown(
            source,
            extensions=["toc", "attr_list"],
        )
        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
