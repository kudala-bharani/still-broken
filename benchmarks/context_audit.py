"""Post-hoc reading cost of inspecting every contributor to a file score.

Store only integer indices of additional test definitions, never report text.
The first suggestion must agree with the earlier file and function studies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from stillbroken import related, retrieval

from . import location, location_audit
from .evaluate import fingerprint
from .location_score import HISTORICAL

ARCHIVE = Path(__file__).with_name("context-audit.json")
DIGEST = "298a7700226b3ccec9509775cf99a7a702b454523ae43cfd8f30880e55156922"


def node(test: dict) -> str:
    return test["path"] + "::" + test["name"]


def rank_groups(issues: dict[int, dict]) -> dict:
    base = location.load_results()
    idx = retrieval.index("click", HISTORICAL)
    ids = {node(doc.test): i for i, doc in enumerate(idx.docs)}
    out = {}
    for row in base["rows"]:
        number = row["number"]
        issue = issues.get(number)
        if not issue:
            raise ValueError(f"Missing report #{number}.")
        title, body = issue["title"].strip(), (issue["body"] or "").strip()
        digest = hashlib.sha256((title + "\n\n" + body).strip().encode()).hexdigest()
        if digest != row["input_sha256"]:
            raise ValueError(f"Report #{number} changed. Keep the archived comparison.")
        ranked = related.rank(idx, title, body)
        frozen = retrieval.rank(idx, title, body)
        for mode, groups in ranked.items():
            if [g[0] for g in groups] != frozen[mode][:3]:
                raise ValueError("File ranking drift relative to the frozen reference.")
        out[str(number)] = {
            mode: [[ids[node(hit.test)] for hit in g[1:]] for g in groups]
            for mode, groups in ranked.items()
        }
    return {"schema": 1, "base": location_audit.DIGEST, "additional": out}


def summarize(data: dict, reference: dict) -> dict:
    names = [node(d.test) for d in retrieval.index("click", HISTORICAL).docs]
    extra = data["additional"]
    if data["base"] != fingerprint(reference) or set(extra) != {
        str(r["number"]) for r in reference["rows"]
    }:
        raise ValueError("The underlying function study changed.")
    summary = {}
    rows = {}
    for mode in retrieval.MODES:
        leading = expanded = first_file = first_count = total = 0
        gained = []
        for case in reference["rows"]:
            key = str(case["number"])
            groups = []
            for head, ids in zip(case["representatives"][mode], extra[key][mode], strict=True):
                if len(ids) > 2 or any(type(i) is not int or not 0 <= i < len(names) for i in ids):
                    raise ValueError("Invalid test index.")
                group = [head] + [names[i] for i in ids]
                if len(set(group)) != len(group) or len({n.partition("::")[0] for n in group}) != 1:
                    raise ValueError("Expected distinct test names in one file.")
                groups.append(group)
            rows.setdefault(key, {})[mode] = [g[1:] for g in groups]
            matches = set(case["changed"])
            short = bool(matches.intersection(g[0] for g in groups))
            full = bool(matches.intersection(n for g in groups for n in g))
            leading += short
            expanded += full
            first_file += bool(groups and matches.intersection(groups[0]))
            first_count += len(groups)
            total += sum(map(len, groups))
            if full and not short:
                gained.append(case["number"])
        if leading != reference["methods"][mode]["function_top3"]:
            raise ValueError("The initial results no longer match the function audit.")
        summary[mode] = {
            "leading": leading,
            "expanded": expanded,
            "first_file": first_file,
            "leading_count": first_count,
            "expanded_count": total,
            "gained": gained,
        }
    return {"post_hoc": True, "n": reference["n"], "methods": summary, "additional": rows}


def load_results(*, refresh: bool = False) -> dict:
    data = json.loads(ARCHIVE.read_bytes())
    if fingerprint(data) != DIGEST:
        raise ValueError("The supporting test archive changed.")
    result = summarize(data, location_audit.load_results())
    if refresh:
        issues = location.public_issues(location.load_results()["rows"])
        if rank_groups(issues) != data:
            raise ValueError("Supporting test rankings changed.")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check", action="store_true", help="Check the archive and recompute counts offline."
    )
    mode.add_argument("--refresh", action="store_true", help="Rerank the fixed public Click issue sample.")
    args = parser.parse_args()
    try:
        result = load_results(refresh=args.refresh)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    for method, m in result["methods"].items():
        print(
            f"{method} on {result['n']} reports. Leading tests {m['leading']} hits in "
            f"{m['leading_count']} suggestions. With contributors {m['expanded']} "
            f"hits in {m['expanded_count']} suggestions."
        )


if __name__ == "__main__":
    main()
