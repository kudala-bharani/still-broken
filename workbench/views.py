"""Resolve line evidence from the in-memory indexes. Never reopen a file."""

from __future__ import annotations

from collections import defaultdict
from difflib import SequenceMatcher

from .contract import names
from .index import MAX_SNIPPET_BYTES


class Source:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.at = {}
        self.symbols = defaultdict(list)
        self.tests = defaultdict(list)
        for row in snapshot.symbols:
            self.at[(row["path"], row["line"])] = row
            for name in names(row):
                self.symbols[name].append(row)
        for test in snapshot._ranking._tests.rows:
            self.at[(test["path"], test["line"])] = test
            self.tests[(test["path"], test["name"])].append(test)

    def related(self, row):
        if "module" in row:
            # A public re-export can stay in place while its implementation
            # moves. If the public names now point to different definitions,
            # keep the comparison unresolved instead of guessing.
            linked = {
                (candidate["path"], candidate["line"]): candidate
                for name in names(row)
                for candidate in self.symbols.get(name, ())
            }
            return next(iter(linked.values())) if len(linked) == 1 else None
        candidates = self.tests.get((row["path"], row["name"]), [])
        return candidates[0] if len(candidates) == 1 else None

    def excerpt(self, row):
        code = self.snapshot.source(row["path"], row["line"], row["end"])
        clipped = code.count("\n") + 1 < row["end"] - row["line"] + 1
        if not clipped and len(code.encode()) >= MAX_SNIPPET_BYTES - 3:
            # The byte cap can cut through the last UTF-8 character. Compare
            # the final line with the indexed text, even at the exact limit.
            last = self.snapshot._texts[row["path"]].split("\n", row["end"])[row["end"] - 1]
            clipped = code.rsplit("\n", 1)[-1] != last
        return {
            "path": row["path"],
            "line": row["line"],
            "name": row["name"],
            "source": code,
            "clipped": clipped,
        }

    def inspect(self, path, line, target):
        if type(path) is not str or type(line) is not int or (path, line) not in self.at:
            raise ValueError("Select an indexed definition or test.")
        row = self.at[(path, line)]
        original = self.excerpt(row)
        match = target.related(row) if target else None
        revised = target.excerpt(match) if match else None
        diff = compare(original, revised) if revised else None
        return {"base": original, "target": revised, "diff": diff}


def compare(original, revised):
    a = original["source"].split("\n")
    b = revised["source"].split("\n")
    result = []
    for kind, i, j, x, y in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if kind == "equal":
            for k in range(j - i):
                result.append([" ", original["line"] + i + k, revised["line"] + x + k, a[i + k]])
            continue
        for k in range(i, j):
            result.append(["-", original["line"] + k, None, a[k]])
        for k in range(x, y):
            result.append(["+", None, revised["line"] + k, b[k]])
    return result
