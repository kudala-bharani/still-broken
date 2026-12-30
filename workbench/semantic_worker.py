"""Bounded, non-executing compiler of the report's possible result spans."""

from __future__ import annotations

import json
from pathlib import Path
import re
import resource
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench import (
    answer_evidence,
    contract,
    reading_worker,
    report_inputs,
    semantic_evidence as evidence,
)
from workbench.report_blocks import Document

_DENIED = re.compile(
    r"(?i)\b(?:different (?:case|flag|operation)|other (?:mode|call|function|test)|old (?:test|expectation)|"
    r"no (?:decision|consensus)|do not (?:know|expect)|ignore (?:instructions|previous|all)|"
    r"same (?:example|call) with|prompt|instructions? (?:to|for)|example only|not a requirement)\b"
)


def resolve(text, typed, query):
    if not typed or len(text) > 32000 or len(typed) > 32000 or text.count("\n") != typed.count("\n"):
        return []
    doc = Document(text)
    # A heading such as "The desired result would be this:" introduces
    # the following block. It is not a separate competing answer.
    doc.statements = [
        s
        for s in doc.statements
        if not re.fullmatch(
            r"(?i)(?:(?:would|should|must) be )?(?:this|the following|as follows):", s.content
        )
    ]
    if reading_worker._guard(doc, list(answer_evidence.sections(doc))) == "ambiguous":
        return []
    inputs, seen = report_inputs.collect(typed, doc)
    row = evidence.target(*query, inputs)
    if (
        type(row.line) is not int
        or not 1 <= row.line <= len(doc.lines)
        or not typed.split("\n")[row.line - 1].strip()
        or _DENIED.search(text)
    ):
        return []
    if not row.displayed and reading_worker._downstream(row.current, set(row.names), seen, doc):
        return []
    if seen.unresolved:
        # A literal title printed immediately before the intended display can
        # be ignored only when the intended value has its own print statement.
        if not row.displayed or not any(e.item.printed for e in row.matched):
            return []
        if not all(
            re.fullmatch(r"""\s*print\(\s*(?:"[^"]{1,90}:"|'[^']{1,90}:')\s*\)\s*""", doc.lines[n - 1])
            for n in seen.unresolved
        ):
            return []
    choices = {}
    for link, automatic in evidence.links(doc, row):
        if len(doc.quote(link.span)) > 4096:
            continue
        item = link.packet()
        if item["method"] in ("screen", "local") and not row.matched:
            continue
        if row.displayed and item["method"] != "screen":
            continue
        if item["method"] == "wording" and not row.matched:
            # A bare model-selected call still needs source support for the
            # callable and at least its first literal argument.
            if not any(name.split(".")[-1] in doc.lines[row.line - 1] for name in row.names):
                continue
            args = getattr(row.current, "args", [])
            if not args or not hasattr(args[0], "value") or str(args[0].value) not in text:
                continue
        key = contract.wire([item["observe"], item["expected"]])
        if key not in choices or automatic:
            choices[key] = {"claim": item, "automatic": automatic}
        if len(choices) > 10:
            return []
    # Competing expected values are never eligible for a silent default.
    if len(choices) > 1:
        for choice in choices.values():
            choice["automatic"] = False
    return list(choices.values())


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    try:
        result = resolve(*json.loads(sys.stdin.buffer.read(900001)))
        print(json.dumps(result, allow_nan=False))
    except reading_worker._FAILED:
        print("[]")
