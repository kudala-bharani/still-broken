"""Check a browser download from one of the five reviewed Python-Markdown reports.

Called by web/tests/portable.mjs. This is deliberately not a general Python
runner. Check the input, assertion and entire syntax tree before running
the generated test with each local wheel. No upstream programs are loaded.
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks import coverage_upstream as study  # noqa: E402
from benchmarks.coverage_score import require  # noqa: E402
from stillbroken.lab.contract import digest  # noqa: E402
from stillbroken.lab.pins import PINS, release_info  # noqa: E402
from stillbroken.runner._pins import verified, wheel_dir  # noqa: E402

# The operation and literals alone, without any surrounding narrative. These
# hashes are for the manually reviewed inputs from the original assertion audit.
INPUTS = {
    1712: "2f0dee8f9ad941ea66c8fa7a234479b329393c2973e9313b17666dc1c1ece65e",
    1694: "f7aff03b62193ffae38ad17d091cd66766798c17122af370c061356830188f6c",
    1668: "62d30a048a8720e3031010dbeea44d206fb6beb407336a402e1cf262c11698d7",
    1657: "8d6aaa41d9a82b667195c27c7f1cdd214fc1e785dc269693e2685c2047e6319e",
    1647: "548983fd7b19d4ef8cbaca26ac756c9c263320b09d49d1495c24573543fed3c4",
}
BOOT = """import runpy, sys
sys.path.append(sys.argv.pop(1))
runpy.run_path(sys.argv.pop(1), run_name="__main__")
"""


def check_source(spec, expected, code):
    if spec["operation"] == "convert":
        statement = (
            "converter = markdown.Markdown(extensions=[])\n        actual = converter.convert(source)"
        )
    elif spec["extensions"]:
        statement = "actual = markdown.markdown(source, extensions=['toc', 'attr_list'])"
    else:
        statement = "actual = markdown.markdown(source, extensions=[])"
    template = f'''
"""Check the final HTML with the Python-Markdown installed in this environment."""
import unittest
import markdown
class MarkdownRegression(unittest.TestCase):
    def test_rendered_html(self):
        source = {spec["source"]!r}
        expected = {expected!r}
        {statement}
        self.assertEqual(actual, expected)
if __name__ == "__main__":
    unittest.main()
'''
    require(ast.dump(ast.parse(code)) == ast.dump(ast.parse(template)), "Unexpected exported code.")


def validate(data):
    number, spec, expected = data["number"], data["spec"], data["expected"]
    require(number in INPUTS and digest(spec) == INPUTS[number], "Unreviewed inputs.")
    cases = study.check()["cases"]
    record = next(c["comparison"] for c in cases if c["repo"] == study.MARKDOWN and c["number"] == number)
    require(
        hashlib.sha256(expected.encode("utf-8")).hexdigest() == record["expected_sha256"],
        "Expected HTML differs from the merged assertion.",
    )
    source = data["code"].encode("utf-8")
    check_source(spec, expected, source)
    return record, source


def run(data):
    record, source = validate(data)
    versions = [r["version"] for r in release_info("markdown")]
    require(set(versions) == set(record["same"] + record["different"]), "Wrong Markdown versions.")
    counts = {"passed": 0, "different_html": 0, "exception": 0}
    with TemporaryDirectory(prefix="markdown-test-") as folder:
        root = Path(folder)
        test = root / "test_markdown.py"
        test.write_bytes(source)
        for version in versions:
            pin = PINS["markdown"][version]
            wheel = root / pin["filename"]
            wheel.write_bytes(verified(wheel_dir() / wheel.name, pin))
            result = subprocess.run(
                [sys.executable, "-IBS", "-X", "utf8", "-c", BOOT, str(wheel), str(test)],
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=10,
            )
            output = result.stdout
            if version in record["same"]:
                correct = result.returncode == 0 and output.strip().endswith(b"OK")
                counts["passed"] += 1
            elif data["number"] == 1712 and version == "3.11.3":
                correct = (
                    result.returncode == 1 and b"TypeError:" in output and b"FAILED (errors=1)" in output
                )
                counts["exception"] += 1
            else:
                correct = (
                    result.returncode == 1
                    and b"AssertionError:" in output
                    and b"FAILED (failures=1)" in output
                )
                counts["different_html"] += 1
            require(correct and b"Ran 1 test " in output, f"Unexpected result on {version}.")
    return counts


if __name__ == "__main__":
    packet = sys.stdin.buffer.read(16_385)
    require(len(packet) < 16_385, "Unexpected export size.")
    print(json.dumps(run(json.loads(packet))))
