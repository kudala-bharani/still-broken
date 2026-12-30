"""Compare first observations with literal HTML assertions in merged upstream tests.

No test files are imported or executed. Live verification reads only public,
pinned references from the recorded comparison and replays the original reader.
"""

from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import platform
import re

from . import coverage as audit, coverage_run as run, public_sources
from .coverage_previous import archived_measure
from .coverage_score import reproductions, require
from .evidence_data import BASE, ROOT, digest, load

PLAN = ROOT / "docs/coverage-upstream-plan.md"
PLAN_DIGEST = "8ee33781674e333b6f82d5b9d74e1df57c819adc2fad0d306d362efcb8b77152"
DATA = BASE / "coverage-upstream.json"
RECORD = "cc117105ffe8b8620e2982ccfc41d84cc5fe2d10c6316da7e975b4bd0ba7f4b8"
MARKDOWN = "Python-Markdown/markdown"
DATEUTIL = "dateutil/dateutil"
STAGES = {"expansion": "markdown", "transfer": "dates"}


def sample():
    rows = []
    for stage, group in STAGES.items():
        path = run.result_path(stage)
        require(digest(path) in PLAN.read_text(encoding="utf-8"), "Original study changed.")
        for row in load(path)["groups"][group]:
            if "example" in row and row["created_at"].startswith("2026-"):
                rows.append(row)
    require(len(rows) == 21 and digest(PLAN) == PLAN_DIGEST, "Source audit population changed.")
    return rows


def evidence(row):
    return {k: row[k] for k in ("repo", "number", "sha256")}


def literal_html(text, method, inputs):
    """Accept only the literal assertion form and configurations present in the five reviewed tests."""
    require(len(text) <= 100_000, "Unexpected test file size.")
    require(
        inputs.get("operation") in {"render", "convert"}
        and set(inputs) == {"source", "operation", "extensions"},
        "Unsupported assertion input.",
    )
    matches = []
    for cls in ast.parse(text).body:
        if not isinstance(cls, ast.ClassDef) or [ast.unparse(b) for b in cls.bases] != ["TestCase"]:
            continue
        config = [
            ast.unparse(node.value)
            for node in cls.body
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "default_kwargs" for t in node.targets)
        ]
        for test in cls.body:
            if not isinstance(test, ast.FunctionDef) or test.name != method:
                continue
            expected_config = (
                []
                if not inputs["extensions"]
                else ["{'extensions': [TocExtension(), AttrListExtension()]}"]
            )
            require(
                inputs["extensions"] in ([], ["toc", "attr_list"]) and config == expected_config,
                "Extension settings differ.",
            )
            for s in test.body:
                if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Call)):
                    continue
                call = s.value
                if ast.unparse(call.func) != "self.assertMarkdownRenders" or len(call.args) != 2:
                    continue
                src, out = call.args
                if not (isinstance(src, ast.Constant) and src.value == inputs["source"]):
                    continue
                require(
                    isinstance(out, ast.Constant)
                    and isinstance(out.value, str)
                    and all(k.arg == "expected_attrs" for k in call.keywords),
                    "Expected a literal HTML assertion.",
                )
                matches.append((out.value, call.lineno, call.end_lineno, bool(call.keywords)))
    require(len(matches) == 1, "Expected one matching assertion.")
    return matches[0]


def grade(row, description, observations, method, text):
    """Compare HTML only. A declared operation exception violates an HTML expectation."""
    item = row["example"]
    require(run.checksum(description) == item["input_sha256"], "Original check differs.")
    require(not item["failed"], "Incomplete run.")
    raw = {v: group["observation"] for group in observations for v in group["versions"]}
    require(
        set(raw) == set(item["observed"]) and sum(len(o["versions"]) for o in observations) == len(raw),
        "Unexpected release set.",
    )
    outputs = {v: raw[v] for v in item["observed"]}
    require(run.checksum(outputs) == item["readout_sha256"], "Original measurements differ.")
    expected, line, end, attributes = literal_html(text, method, description["inputs"])
    same, other = [], []
    for version, result in outputs.items():
        html = result.get("value", {}).get("html")
        require(isinstance(html, str) or "exception" in result, "Missing HTML readout.")
        (same if html == expected else other).append(version)
    observed = reproductions(item)
    return {
        "source_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "expected_sha256": hashlib.sha256(expected.encode()).hexdigest(),
        "line": line,
        "end": end,
        "also_attributes": attributes,
        "same": same,
        "different": other,
        "symptom": [v for v in outputs if v in observed],
    }


def validate(data):
    require(data["plan"] == PLAN_DIGEST, "Unexpected protocol.")
    for repo, n in [(MARKDOWN, 97), (DATEUTIL, 48)]:
        merged = data["merged"][repo]
        require(
            len(merged) == len(set(merged)) == n and all(type(i) is int and i > 0 for i in merged),
            "Unexpected merge inventory.",
        )
    for recorded, row in zip(data["cases"], sample(), strict=True):
        require(evidence(recorded) == evidence(row), "Wrong original issue.")
        pr = recorded["pr"]
        if pr is None:
            require(
                recorded["status"] == "unlinked" and "comparison" not in recorded, "Unsupported credit."
            )
            continue
        require(
            pr in data["merged"][row["repo"]]
            and re.fullmatch("[0-9a-f]{40}", recorded["commit"])
            and row["created_at"] <= recorded["merged_at"] <= "2026-12-28T22:10:51Z",
            "Invalid merged link.",
        )
        if recorded["status"] == "related":
            require("comparison" not in recorded, "Context is not a match.")
            continue
        require(
            recorded["status"] == "literal"
            and row["repo"] == MARKDOWN
            and re.fullmatch(r"tests/test_syntax/(inline|extensions)/test_[a-z_]+\.py", recorded["path"])
            and re.fullmatch("test[A-Za-z_]+", recorded["method"]),
            "Unexpected source reference.",
        )
        item = row["example"]
        group = recorded["comparison"]
        seen = item["observed"]
        require(not item["failed"] and len(seen) == 16, "Wrong measurement coverage.")
        require(
            all(re.fullmatch("[0-9a-f]{64}", group[k]) for k in ("source_sha256", "expected_sha256"))
            and 0 < group["line"] < group["end"],
            "Unpinned assertion.",
        )
        require(
            set(group["same"]).isdisjoint(group["different"])
            and set(group["same"] + group["different"]) == set(seen)
            and len(group["same"] + group["different"]) == len(seen),
            "Incomplete comparison.",
        )
        require(
            group["symptom"] == [v for v in seen if v in reproductions(item)], "Symptom grades changed."
        )
        for name in ("same", "different"):
            require(group[name] == [v for v in seen if v in group[name]], "Unexpected version order.")
    return data


def check():
    require(digest(DATA) == RECORD, "Recorded comparisons changed.")
    data = validate(load(DATA))
    groups = [r["comparison"] for r in data["cases"] if r["status"] == "literal"]
    print(
        f"Checked {len(data['cases'])} 2026 upstream proposals and {len(groups)} literal HTML comparisons."
    )
    return data


def replay(case):
    require(case["status"] == "literal", "Choose an issue with a directly comparable assertion.")
    runtime = load(run.lock_path("expansion"))["runtime"]
    require(platform.python_version() == runtime, f"Use CPython {runtime}.")
    row = next(r for r in sample() if evidence(r) == evidence(case))
    pr = public_sources._read(f"/repos/{MARKDOWN}/pulls/{case['pr']}")
    require(
        pr["merged"] and pr["merge_commit_sha"] == case["commit"] and pr["merged_at"] == case["merged_at"],
        "Merge information has changed.",
    )
    file = public_sources._read(f"/repos/{MARKDOWN}/contents/{case['path']}?ref={case['commit']}")
    require(file["encoding"] == "base64" and file["path"] == case["path"], "Unexpected source response.")
    raw = base64.b64decode("".join(file["content"].split()), validate=True)
    require(hashlib.sha256(raw).hexdigest() == case["comparison"]["source_sha256"], "Test source differs.")
    source = public_sources.fetch([row])[public_sources.identity(row)]
    inputs = {k: row[k] for k in audit.FIELDS}
    inputs.update(baseline=None, upgrade=None)
    [prediction], packets = archived_measure([(inputs, source)], "expansion")
    original = packets[prediction["example"]["key"]]
    actual = grade(row, original["check"], original["outcomes"], case["method"], raw.decode("utf-8"))
    require(actual == case["comparison"], "Comparison changed.")
    print(f"Replayed #{row['number']} against {case['method']} from merged PR #{case['pr']}.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--report", action="store_true")
    group.add_argument(
        "--replay",
        metavar="ISSUE",
        help="Re-read the test and issue, then measure locally. Use 'all' for all exact comparisons.",
    )
    args = cli.parse_args()
    report = check()
    if args.report:
        for row in report["cases"]:
            c = row.get("comparison")
            print(
                row["repo"],
                row["number"],
                row["status"],
                row["pr"] or "-",
                f"{len(c['same'])} expected, {len(c['different'])} other, {len(c['symptom'])} reviewed symptoms"
                if c
                else "",
            )
    if args.replay:
        chosen = [
            r
            for r in report["cases"]
            if r["status"] == "literal" and args.replay in ("all", str(r["number"]))
        ]
        require(chosen, "No directly comparable HTML assertion for that issue.")
        for case in chosen:
            replay(case)
