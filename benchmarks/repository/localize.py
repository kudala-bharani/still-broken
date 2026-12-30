"""Compare rankings to changed files and unchanged lines of the merged assertion.

All rankings are from the first parent. A line inserted by a fix has no
identical pre-merge line to retrieve. We also count the nearest corresponding
test by exact path and name separately from changes to its assertions.
"""

from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher

from .trial import get, require

RANKERS = ("bm25", "cosine", "hybrid")
OUTCOMES = ("runtime", "tests", "test_name", "assertion")


def unchanged(lines, new, path, line):
    """Require a unique, unchanged line of text aligned by a contiguous match."""
    if path not in lines or path not in new:
        return None
    old = lines[path].split("\n")
    after = new[path].split("\n")
    if not 1 <= line <= len(after):
        return None
    assertion = after[line - 1]
    if not assertion.strip() or old.count(assertion) != 1 or after.count(assertion) != 1:
        return None
    previous = old.index(assertion)
    # Limit the quadratic diff to a local neighborhood in large tests.
    left = max(0, previous - 128)
    right = max(0, line - 129)
    matcher = SequenceMatcher(None, old[left : previous + 129], after[right : line + 128], autojunk=False)
    for i, j, k in matcher.get_matching_blocks():
        if right + j <= line - 1 < right + j + k:
            return left + i + (line - 1 - right - j) + 1
    return None


def linked_tests(before, after, assertions):
    older = {}
    for item in before._ranking._tests.rows:
        older.setdefault((item["path"], item["name"]), []).append(item["line"])
    found, coordinates = set(), set()
    for path, line in assertions:
        previous = unchanged(before._texts, after._texts, path, line)
        if previous:
            coordinates.add((path, previous))
        enclosing = [
            t for t in after._ranking._tests.rows if t["path"] == path and t["line"] <= line <= t["end"]
        ]
        if len(enclosing) == 1:
            candidates = older.get((path, enclosing[0]["name"]), [])
            if len(candidates) == 1:
                found.add((path, candidates[0]))
    return sorted(found), sorted(coordinates)


def rank_evidence(root, case, pair, before, after):
    ranks = get(root / "trial/ranks" / (case + ".json"))
    matches, exact = linked_tests(before, after, pair["assertions"])
    return {**ranks, "test_name": matches, "assertion": exact}


def hit(position, mode, evidence, pair):
    """Score returned positions, never backfill up to k from later files."""
    p, start, end = position
    if mode in ("tests", "runtime"):
        return p in pair[mode]
    if mode == "test_name":
        return any(p == path and start == line for path, line in evidence[mode])
    require(mode == "assertion", "Unknown location measure.")
    return any(p == path and start <= line <= end for path, line in evidence[mode])


def stats(group, pairs):
    output = {}
    for mode in OUTCOMES:
        kind = "symbols" if mode == "runtime" else "tests"
        counts = Counter()
        for row in group:
            meta = pairs[row["case"]]
            evidence = row["locations"]
            n = evidence[kind]["candidate_paths"]
            counts["zero_files"] += int(n == 0)
            counts["single_file"] += int(n == 1)
            counts["multiple_files"] += int(n > 1)
            counts["mapped"] += int(bool(evidence.get(mode, meta.get(mode))))
            for ranker in RANKERS:
                positions = evidence[kind][ranker]
                require(
                    len(positions) <= 5
                    and all(
                        type(p) is str and type(start) is type(end) is int and 0 < start <= end
                        for p, start, end in positions
                    ),
                    "Invalid ranking.",
                )
                found = [hit(position, mode, evidence, meta) for position in positions]
                for k in (1, 5):
                    counts[ranker + str(k)] += int(any(found[:k]))
                    counts[ranker + str(k) + "_multiple"] += int(n > 1 and any(found[:k]))
        output[mode] = dict(counts)
    return output
