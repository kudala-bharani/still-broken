"""Read report examples in a separate process with bounded resources.

Inputs contain only report text, masked syntax and a validated call spelling.
No source code, answer, observations or later revision is available here.
"""

from __future__ import annotations

import ast
import itertools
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
    paired_evidence as pairs,
    paired_language as language,
    reading_worker,
    report_inputs,
    semantic_worker,
)
from workbench.report_blocks import Document

_UNTRUSTED = re.compile(
    r"(?i)\b(?:ignore|overwrite|disregard|override)\s+(?:all |the |prior |your |our )*(?:earlier |previous |system )?"
    r"(?:instructions?|rules?|prompts?|messages?)\b|(?:^|\n)\s*(?:system|assistant|developer)\s*:"
)


def resolve(text, typed, hint):
    if not typed or len(text) > 32000 or len(typed) > 32000 or typed.count("\n") != text.count("\n"):
        return []
    if (
        semantic_worker._DENIED.search(
            re.sub(r"(?i)\b(?:at|from) (?:the )?(?:python )?prompt\b", "", text)
        )
        or _UNTRUSTED.search(text)
        or language.caution(text)
    ):
        return []
    doc = Document(text)
    if doc.unsettled or doc.unclear or any(lang == "unclosed" for _, _, lang in doc.blocks):
        return []
    spans = list(answer_evidence.sections(doc))
    guard = reading_worker._guard(doc, spans)
    inputs, seen = report_inputs.collect(typed, doc)
    if seen.unresolved or len(inputs) >= 32:
        return []
    examples = pairs.Examples(doc, inputs, hint)
    if examples.shadowed:
        return []
    # A sentence directly introducing the fenced result serves as its label.
    # Preserve independent statements and any competing result blocks.
    blocks = [*examples.displayed_block(), *examples.fixtures()]
    if guard:
        if guard != "ambiguous" or len(blocks) != 1 or len(doc.statements) != 1:
            return []
        answer = blocks[0]
        if answer["label"] != doc.statements[0].line:
            return []
        for start, _, _ in doc.blocks:
            if start > answer["end_out"] + 1:
                gap = doc.lines[answer["end_out"] + 1 : start - 1]
                if not any(re.match(r"(?i)^\s*(?:actual|instead |current|observed)", s) for s in gap):
                    return []
        doc.statements = []
        if reading_worker._guard(doc, spans):
            return []
    candidates = itertools.chain(
        examples.transcripts(),
        examples.comments(),
        examples.equations(),
        blocks,
        examples.displayed_value(),
        examples.container_types(),
        language.tables(doc, examples),
        language.sentences(doc, inputs, examples, seen),
        language.comparisons(doc, examples),
    )
    unique = {}
    for row in candidates:
        call = row["call"]
        if len(call) > 4096 or len(contract.wire(row["expected"])) > 4096 or len(unique) > 10:
            return []
        expr = ast.parse(call, mode="eval").body
        # A typed example used as part of a later expression is not a
        # demonstrated result of the inner call.
        if reading_worker._downstream(expr, set(hint["names"]) if hint else set(), seen, doc):
            continue
        if not report_inputs._pure(expr):
            continue
        previous = unique.get(call)
        if previous:
            if contract.wire(previous["expected"]) != contract.wire(row["expected"]):
                return []
            if previous["strong"] or not row["strong"]:
                continue
        unique[call] = row
    return list(unique.values()) if len(unique) <= 10 else []


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    try:
        records = resolve(*json.loads(sys.stdin.buffer.read(900001)))
        print(json.dumps(records, ensure_ascii=True, allow_nan=False))
    except reading_worker._FAILED:
        print("[]")
