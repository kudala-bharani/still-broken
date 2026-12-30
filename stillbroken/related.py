"""A report can lead to a useful source location even when no safe recipe fits."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from .intake import report_text
from .retrieval import CURRENT, DENSE_THRESHOLD, MODES, Hit, Index, _ranks, _scores, index

if TYPE_CHECKING:
    from .project import Project


def rank(idx: Index, title: str, body: str) -> dict[str, list[tuple[Hit, ...]]]:
    """Keep every contributor to the top file scores, in order.

    retrieval.rank is the frozen study implementation. Reuse its document
    scoring and tie rules, retaining the two terms it drops during grouping.
    Compare the leading results against that independent reference in tests.
    """
    sparse, dense, matches = _scores(idx, title, body)
    kw, sem = _ranks(sparse, 0), _ranks(dense, DENSE_THRESHOLD)
    hybrid = [0.0] * len(idx.docs)
    if kw:
        for i, place in kw.items():
            hybrid[i] += 1.35 / (12 + place)
        for i, place in sem.items():
            hybrid[i] += 1 / (12 + place)

    def grouped(scores, floor):
        by_file = defaultdict(list)
        for i, doc in enumerate(idx.docs):
            if scores[i] > floor:
                by_file[doc.test["path"]].append(i)
        ranked = []
        for path, ids in by_file.items():
            ids.sort(key=lambda i: (-scores[i], idx.docs[i].test["line"]))
            group = ids[:3]
            total = sum(w * scores[i] for w, i in zip((1, 0.16, 0.06), group))
            ranked.append((-round(total, 8), path, group))
        return [
            tuple(Hit(idx.docs[i].test, matches[i], -score, kw.get(i), sem.get(i)) for i in group)
            for score, _, group in sorted(ranked)[:3]
        ]

    return {
        "keyword": grouped(sparse, 0),
        "dense": grouped(dense, DENSE_THRESHOLD),
        "hybrid": grouped(hybrid, 0),
    }


def _reference(hit: Hit, blob: str | None) -> dict:
    # All path components, names, and match labels come from the checked index.
    # Never echo text, links or commands from the report into a source pointer.
    test = hit.test
    return {
        "path": test["path"],
        "name": test["name"],
        "line": test["line"],
        "end": test["end"],
        "url": f"{blob}/{test['path']}#L{test['line']}-L{test['end']}" if blob else None,
        "node": f"{test['path']}::{test['name']}",
        "matches": hit.matches,
        "keyword_rank": hit.lexical_rank,
        "dense_rank": hit.dense_rank,
    }


def _group(group: tuple[Hit, ...], blob: str | None) -> dict:
    result = _reference(group[0], blob)
    if len(group) > 1:
        result["also"] = [_reference(hit, blob) for hit in group[1:]]
    return result


def _exact(idx: Index, query: str) -> list[Hit]:
    """Resolve a pasted test ID before the report scorer strips test references."""
    if not query.rpartition("::")[2].startswith("test") or "\n" in query:
        return []
    found = {}
    for doc in idx.docs:
        test = doc.test
        path, name = test["path"], test["name"]
        if query in (name, name.rpartition("::")[2], f"{path}::{name}"):
            # One definition per module, in the index's path and line order.
            # Neither scorer ran, so both ranks are absent.
            found.setdefault(path, Hit(test, [name], 0.0, None, None))
            if len(found) == 3:
                break
    return list(found.values())


def related(data: dict, *, project: Project | None = None) -> dict:
    """Show one leading test per file, with the other contributors available on demand."""
    if data.keys() != {"report", "package"}:
        raise ValueError("Supply a package and report only.")
    package = data["package"]
    if package == "project" and project is not None:
        idx = project.index
        blob = None
    elif isinstance(package, str) and package in CURRENT:
        idx = index(package, CURRENT[package])
        blob = f"https://github.com/{idx.repo}/blob/{idx.ref}"
    else:
        raise ValueError("Choose a package with an installed test index.")
    report = data["report"]
    text = report_text(report)
    title = report.get("title", "").strip()
    body = text[len(title) :].strip()
    direct = _exact(idx, text)
    if direct or not idx.avg_size:
        # A local project may contain only stopwords, e.g. test_get in test.py.
        hits = {method: [(hit,) for hit in direct] for method in MODES}
    else:
        hits = rank(idx, title, body)
    return {
        "package": package,
        "repository": idx.repo,
        "ref": idx.ref,
        "version": idx.version,
        "tests": len(idx.docs),
        "files": len(idx.sizes),
        "skipped": project.skipped if package == "project" and project else 0,
        "default": "keyword",
        "results": {method: [_group(group, blob) for group in hits[method]] for method in MODES},
    }
