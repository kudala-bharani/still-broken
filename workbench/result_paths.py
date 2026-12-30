"""Bind the selected return value to the reporter's next observation.

Each choice contains only a spelling and a citation. The parent recompiles
every expression against the index. This module never runs a repository.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

from . import compose, contract, editor, evidence

_WORKER = Path(__file__).with_name("result_path_worker.py")
_AMBIGUOUS = re.compile(
    r"(?i)\b(?:alternative|disputed|uncertain|possibly|maybe|unclear|instead|unrelated|other example|"
    r"old contract|either|unsure|disagree|might|guess|or|shouldn['’]t|should not|not sure)\b|\?|~~"
)
_LABEL = re.compile(r"(?i)^\s*#\s*(?:expected|desired|correct)(?: (?:output|result))?\s*:\s*(.{1,500})$")
_FIELD = re.compile(
    r"(?i:\b(?:I|we) expect(?:ed)?\s+)(?P<code>`{1,2})(?P<value>.+?)(?P=code)"
    r"\s+(?i:in|for)\s+`(?P<name>[A-Za-z][a-zA-Z0-9_]{0,80})`(?=[., ]|$)"
)
_SUFFIX = re.compile(r"""(?:(?:\.[A-Za-z][A-Za-z0-9_]{0,88})|\[(?:\d{1,3}|['"][\w -]{1,80}['"])\]){0,5}""")
_CURRENT = re.compile(
    r"(?i)\b(?:current(?:ly)?|actually|erroneously|incorrectly|at present|observed|used to)\b"
)


def _require(ok):
    if not ok:
        raise ValueError


def _read(text, first):
    body = json.dumps(dict(code=text, at=first), ensure_ascii=False).encode()
    if len(body) > 128000:
        return
    try:
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(_WORKER)],
            input=body,
            capture_output=True,
            timeout=3,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
            check=True,
        )
        if len(proc.stdout) <= 100000:
            return json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        return


def _printed(lines, after, end, paths):
    # An explicitly labelled line after a single print -> displayed characters.
    if len(paths) == 1 and after < end:
        claims = [(j, m) for j in range(after, end) if (m := _LABEL.fullmatch(lines[j]))]
        if len(claims) == 1:
            i, match = claims[0]
            literal = match[1].strip()
            value = evidence.parse_literal(literal)
            _require(
                type(value) in (str, bool, int, float)
                and str(value) == literal
                or value is None
                and literal == "None"
            )
            return paths[0], i, literal, "printed_value"
    # The field name has to be present both in print(...) and the request.
    claims = [(i, m) for i in range(end + 1, min(len(lines), end + 7)) for m in _FIELD.finditer(lines[i])]
    if len(claims) != 1:
        return
    i, match = claims[0]
    path = "." + match["name"]
    request = re.split(r"(?i),\s+as (?:with|in|for)\b", lines[i], maxsplit=1)[0]
    _require(path in paths and match.end() <= len(request) and not _AMBIGUOUS.search(request))
    _require(
        not re.search(
            r"(?i)\b(?:instead|wrong|withdraw|no longer|other input|unrelated)\b", lines[i][len(request) :]
        )
    )
    _require(not any(line.lstrip().startswith(("```", "~~~", ">")) for line in lines[end + 1 : i + 1]))
    # CommonMark strips one padding space on both sides of an inline code span.
    value = match["value"]
    if value.startswith(" ") and value.endswith(" ") and value.strip():
        value = value[1:-1]
    _require(value.strip() and len(value) <= 512 and not value.startswith(("'", '"')))
    _require(lines[i].count("`" + match["name"] + "`") == 1)
    return path, i, value, "printed_field"


def next_read(lines, blocks, catalog, row):
    if not row or row.get("mapping") or not row.get("evidence") or "=" not in row["evidence"]:
        return
    at = row["line"] - 1
    around = [(first, last) for first, last in blocks if first < at < last]
    if len(around) != 1:
        return
    a, b = around[0]
    use = _read("\n".join(lines[a + 1 : b]), at - a)
    if not use:
        return
    source = compose.Builder(catalog).lower(use["tree"])
    _require(source.call == row["call"])
    finish, first_use, last_use = (a + use[k] for k in ("end", "line", "finish"))
    _require(a < at <= finish < first_use <= last_use < b)
    _require(row["evidence"].strip() == "\n".join(lines[at : finish + 1]).strip())
    paths = use["paths"]
    _require(1 <= len(paths) <= 4 and all(_SUFFIX.fullmatch(x) for x in paths))
    observed = use["expected"]
    if observed:
        _require(len(paths) == 1 and paths[0] and observed["status"] == "ok")
        _require(editor._section(lines, first_use) != "current" and editor._section(lines, a) != "current")
        _require(
            not any(_CURRENT.search(line.partition("#")[2]) for line in lines[finish + 1 : last_use + 1])
        )
        claim = "\n".join(lines[first_use : last_use + 1]).strip()
        _require(claim.startswith("assert ") and "#" not in claim)
        return (
            row["call"] + paths[0],
            (at, finish),
            (first_use, last_use),
            observed,
            "assertion",
            "The next assertion reads a field or indexed item of this return value. The test checks only that part.",
        )
    printed = _printed(lines, last_use + 1, b, paths)
    if printed:
        path, end, value, kind = printed
        return (
            "str(" + row["call"] + path + ")",
            (at, last_use),
            (end, end),
            dict(status="ok", value=value),
            kind,
            "The example prints this field and specifies its desired text. Check the displayed text only. Object type and other fields can differ.",
        )


def _cells(line):
    _require(line.strip().startswith("|") and line.strip().endswith("|"))
    return [s.strip() for s in line.strip()[1:-1].split("|")]


def _literal(cell):
    _require(re.fullmatch(r"`[^`]{1,240}`", cell))
    return cell[1:-1]


def _names(cell):
    text = _literal(cell)
    names = text.split(", ")
    _require(1 <= len(names) <= 16 and len(set(names)) == len(names))
    _require(all(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,50}", s) for s in names))
    return names


def columns(lines, catalog, row):
    """A typed list of field names alongside the call's actual result.

    The model must confirm which column defines the desired behavior. The type
    comes from the indexed annotation and the values from the same report row.
    """
    if not row or row.get("mapping") or "|" not in row["evidence"]:
        return
    at = row["line"] - 1
    top = at
    while top > 0 and lines[top - 1].strip().startswith("|"):
        top -= 1
    _require(2 <= at - top <= 24 and lines[at].strip() == row["evidence"].strip())
    cells, labels, rules = (_cells(lines[i]) for i in (at, top, top + 1))
    _require(3 <= len(cells) == len(labels) == len(rules) <= 8)
    _require(all(re.fullmatch(r":?-{3,}:?", s) for s in rules))
    sym = catalog.validate(row["spec"])
    _require(re.search(r"->\s*(?:list|List|typing\.List)\[str\]\s*$", sym["signature"]))
    label = [s.strip("`* ").casefold() for s in labels]
    named = [
        j
        for j, s in enumerate(label)
        if s in (sym["name"].casefold() + "()", "actual", "observed", "current")
    ]
    desired = [
        j
        for j, s in enumerate(label)
        if s
        in (
            "expected",
            "correct",
            "desired",
            "required",
            "reference",
            "expected fields",
            "expected names",
        )
    ]
    _require(len(named) == 1)
    if not desired:
        # A reference implementation can be named in free text. Only allow
        # a unique second column with the same explicit list shape.
        for j, cell in enumerate(cells):
            if j == named[0] or label[j] in (
                "actual",
                "observed",
                "current",
                "previous",
                "old",
                "wrong",
                "notes",
                "input",
                "example",
            ):
                continue
            try:
                if len(_names(cell)) > 1:
                    desired.append(j)
            except ValueError:
                continue
        _require(
            re.search(
                r"(?i)\b(?:oracle|reference|should (?:select|return|match))\b", "\n".join(lines[:top])
            )
        )
    _require(len(desired) == 1 and named[0] != desired[0])
    ref = row["spec"]
    _require(not ref.get("kwargs") and not ref.get("method_args") and not ref.get("method_kwargs"))
    _require(len(ref["args"]) == 1 and type(ref["args"][0]) is str)
    inputs = []
    for j, c in enumerate(cells):
        if j in (named[0], desired[0]):
            continue
        try:
            text = evidence.parse_literal(_literal(c))
            if type(text) is str and text == ref["args"][0]:
                inputs.append(j)
        except ValueError:
            continue
    _require(len(inputs) == 1)
    _require(sum(1 for line in lines if cells[inputs[0]] in line and line.strip().startswith("|")) == 1)
    before, want = _names(cells[named[0]]), _names(cells[desired[0]])
    _require(before != want and len(before) > 1 and len(want) > 1)
    _require(not _AMBIGUOUS.search(lines[top]) and contract.wire(want) != contract.wire(before))
    return (
        row["call"],
        (at, at),
        (top, at),
        dict(status="ok", value=want),
        "table_names",
        "The selected table row names the requested fields in order. The source signature supplies the list of strings type. Confirm the column and order.",
    )
