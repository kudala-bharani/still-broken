"""Post-hoc audit of the test functions returned in the historical Click study.

Normal operation reads only bundled metadata. The opt-in Git check reads object
contents at fixed IDs, never the working tree, and never runs upstream code.
"""

from __future__ import annotations

import argparse
import ast
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from stillbroken.retrieval import MODES, index, rank

from . import location
from .evaluate import fingerprint
from .location_score import HISTORICAL, METHODS

ARCHIVE = Path(__file__).with_name("location-audit.json")
DIGEST = "d81a8838c510fb2471b58065fd185c7be8b0c6b599c3d6ff756a967698844681"


def _node(test: dict) -> str:
    return f"{test['path']}::{test['name']}"


def _functions(source: str) -> dict[str, str]:
    """Compare syntax within a definition. Ignore line offsets and ordinary comments."""
    out = {}

    def visit(scope, prefix):
        for item in scope.body:
            if isinstance(item, ast.ClassDef):
                visit(item, prefix + item.name + "::")
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                name = prefix + item.name
                if name in out:
                    raise ValueError("Duplicate test names in the same scope.")
                out[name] = ast.dump(item, include_attributes=False)

    visit(ast.parse(source), "")
    return out


def _labels(path: str, before: dict, after: dict, known: set[str]) -> tuple[list[str], list[str]]:
    # Hash names unavailable to the historical index. They cannot be returned
    # by the system. Retain their count and allow Git verification.
    changed, missing = [], []
    for name, tree in after.items():
        if before.get(name) == tree:
            continue
        node = path + "::" + name
        if node in known:
            changed.append(node)
        else:
            missing.append(hashlib.sha256(node.encode()).hexdigest())
    return sorted(changed), sorted(missing)


def _git(checkout: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="",
    )
    result = subprocess.run(
        [
            "git",
            "--no-pager",
            "-C",
            str(checkout),
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "core.fsmonitor=false",
            "-c",
            "credential.helper=",
            *args,
        ],
        capture_output=True,
        env=env,
        timeout=20,
    )
    if result.returncode:
        raise ValueError(
            "Supply a Click checkout with 8.1.8, the recorded merge commits and their parents."
        )
    return result.stdout.decode("utf-8")


def checkout_labels(checkout: Path, base: dict) -> dict[int, dict]:
    """Reconstruct the labels for every issue from local Git objects."""
    if not (checkout / ".git").exists() and not (checkout / "objects").is_dir():
        raise ValueError("Supply the root of a Click Git checkout.")

    @cache
    def tree(commit: str):
        files = {}
        for record in _git(checkout, "ls-tree", "-z", commit, "--", "tests/").split("\0"):
            if not record:
                continue
            metadata, name = record.split("\t", 1)
            if re.fullmatch(r"tests/[^/]+\.py", name):
                mode, kind, oid = metadata.split()
                if kind != "blob" or not mode.startswith("100"):
                    raise ValueError("Expected a regular test file.")
                files[name] = (mode, oid)
        return files

    @cache
    def tests(blob: str):
        return _functions(_git(checkout, "cat-file", "blob", blob))

    idx = index("click", HISTORICAL)
    known = {_node(d.test) for d in idx.docs}
    original = tree(idx.ref)
    for doc in idx.docs:
        test = doc.test
        if test["path"] not in original or test["name"] not in tests(original[test["path"]][1]):
            raise ValueError("An indexed test is absent from the historical tree.")

    results = {}
    for issue in base["rows"]:
        commit = issue["commit"]
        header, _, message = _git(checkout, "cat-file", "commit", commit).partition("\n\n")
        first = re.search(r"^parent ([0-9a-f]{40})$", header, re.M)
        if not first or not re.search(rf"(?:\(#|pull request #){issue['pr']}\b", message):
            raise ValueError("The archived PR or first parent could not be verified.")
        parent = first[1]
        old, new = tree(parent), tree(commit)
        paths = sorted(p for p in new if new[p] != old.get(p))
        if paths != issue["paths"]:
            raise ValueError(f"Changed files differ for issue #{issue['number']}.")
        changed, unavailable = [], {}
        for path in paths:
            before = tests(old[path][1]) if path in old else {}
            found, unavailable[path] = _labels(path, before, tests(new[path][1]), known)
            changed.extend(found)
        results[issue["number"]] = dict(parent=parent, changed=sorted(changed), unavailable=unavailable)
    return results


def representatives(reports: list[dict], base: dict) -> dict[int, dict]:
    """Optionally rerank a private list of public issue snapshots. No text is exported."""
    if not isinstance(reports, list) or any(
        not isinstance(row, dict)
        or type(row.get("number")) is not int
        or not all(isinstance(row.get(k), str) for k in ("title", "body"))
        for row in reports
    ):
        raise ValueError("Expected a list of issue numbers, titles and bodies.")
    items = {row["number"]: row for row in reports}
    if len(items) != len(reports) or set(items) != {row["number"] for row in base["rows"]}:
        raise ValueError("Provide exactly one record per issue in the study.")
    idx = index("click", HISTORICAL)
    output = {}
    for issue in base["rows"]:
        number = issue["number"]
        record = items[number]
        title, body = record["title"].strip(), record["body"].strip()
        digest = hashlib.sha256((title + "\n\n" + body).strip().encode()).hexdigest()
        if digest != issue["input_sha256"]:
            raise ValueError(f"Report #{number} differs from the original input.")
        hits = rank(idx, title, body)
        output[number] = {mode: [_node(h.test) for h in hits[mode][:3]] for mode in MODES}
    return output


def _file_hit(item: dict, mode: str, k: int) -> bool:
    return bool(set(item["predictions"][mode][:k]).intersection(item["paths"]))


def summarize(base: dict, rows: list[dict]) -> dict:
    """Check identities and recompute every count. Each issue contributes at most one hit."""
    idx = index("click", HISTORICAL)
    known = {_node(doc.test) for doc in idx.docs}
    targets = base["rows"]
    merges = {}
    for row, issue in zip(rows, targets, strict=True):
        if row["number"] != issue["number"] or row["commit"] != issue["commit"]:
            raise ValueError("The audit must follow the original study rows.")
        if not re.fullmatch(r"[a-f0-9]{40}", row["parent"]):
            raise ValueError("Invalid parent commit.")
        changed, missing = row["changed"], row["unavailable"]
        if (
            changed != sorted(set(changed))
            or not set(changed) <= known
            or any(s.split("::", 1)[0] not in issue["paths"] for s in changed)
        ):
            raise ValueError("Invalid historical test label.")
        if sorted(missing) != issue["paths"] or any(
            v != sorted(set(v)) or any(not re.fullmatch(r"[a-f0-9]{64}", h) for h in v)
            for v in missing.values()
        ):
            raise ValueError("Invalid missing test labels.")
        identity = (issue["pr"], row["parent"], changed, missing)
        if merges.setdefault(row["commit"], identity) != identity:
            raise ValueError("Conflicting labels for a shared merge.")
        if set(row["representatives"]) != set(MODES):
            raise ValueError("Expected one list per test ranker.")
        for mode, ids in row["representatives"].items():
            paths = [s.split("::", 1)[0] for s in ids]
            if not set(ids) <= known or paths != issue["predictions"][mode][:3]:
                raise ValueError("Representative tests do not match the recorded file ranks.")

    methods = {}
    for mode in METHODS:
        scores = {}
        for k in (1, 3):
            scores[f"file_top{k}"] = sum(_file_hit(item, mode, k) for item in targets)
            scores[f"function_top{k}"] = (
                sum(bool(set(r["changed"]).intersection(r["representatives"][mode][:k])) for r in rows)
                if mode in MODES
                else None
            )
        methods[mode] = scores
    single = [issue for issue in targets if len(issue["paths"]) == 1]
    deltas = [_file_hit(r, "keyword", 3) - _file_hit(r, "largest", 3) for r in targets]
    reachable = sum(bool(row["changed"]) for row in rows)
    return {
        "schema": 1,
        "post_hoc": True,
        "source_sha256": fingerprint(base),
        "version": idx.version,
        "ref": idx.ref,
        "n": len(rows),
        "merges": len(merges),
        "reachable": reachable,
        "missing": len(rows) - reachable,
        "methods": methods,
        "single_file": {
            "n": len(single),
            "top3": {m: sum(_file_hit(issue, m, 3) for issue in single) for m in METHODS},
        },
        "paired": {"gains": deltas.count(1), "losses": deltas.count(-1), "ties": deltas.count(0)},
        "rows": rows,
    }


def load_results(*, checkout: Path | None = None, reports: Path | None = None) -> dict:
    base = location.load_results()
    recorded = json.loads(ARCHIVE.read_bytes())
    if fingerprint(recorded) != DIGEST:
        raise ValueError("The post-hoc audit archive has changed.")
    rows = recorded["rows"]
    if checkout is not None:
        labels = checkout_labels(checkout.resolve(), base)
        rows = [{**r, **labels[r["number"]]} for r in rows]
    if reports is not None:
        picks = representatives(json.loads(reports.read_bytes()), base)
        rows = [{**r, "representatives": picks[r["number"]]} for r in rows]
    if fingerprint(summarize(base, rows)) != DIGEST:
        raise ValueError("The audit labels, representatives or derived counts differ.")
    return recorded


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify archive and recompute counts offline.")
    parser.add_argument("--checkout", type=Path, help="Rebuild labels from a local Click Git checkout.")
    parser.add_argument(
        "--reports", type=Path, help="Rerank local public issue snapshots matching the study."
    )
    args = parser.parse_args()
    if not (args.check or args.checkout or args.reports):
        parser.error("Choose --check, --checkout PATH or --reports PATH.")
    try:
        data = load_results(checkout=args.checkout, reports=args.reports)
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        SyntaxError,
        AttributeError,
        subprocess.TimeoutExpired,
    ) as exc:
        parser.error(str(exc))
    print(
        f"Post-hoc audit of {data['n']} issues and {data['merges']} merges. "
        f"{data['reachable']} had at least one changed function in the old index."
    )
    for name, counts in data["methods"].items():
        touched = counts["function_top3"]
        print(
            f"{name}: {counts['file_top3']} file hits, {touched if touched is not None else 'n/a'} function hits in the top three"
        )
    if args.checkout:
        print("Rebuilt file and function labels from Git objects.")
    if args.reports:
        print("Verified report hashes and reranked the historical functions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
