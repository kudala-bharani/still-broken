"""Small, explicitly reduced documents for otherwise incomplete find examples."""

from __future__ import annotations

from dataclasses import dataclass
import re

from ..json_input import read_object


@dataclass
class Excerpt:
    path: str
    data: object
    proof: list[str]
    start: int
    end: int
    summary: str
    scope: str


_FIELD = r"[A-Za-z_]\w{0,63}"
_PARENT = rf"\$(?:\.{_FIELD}){{1,8}}"
_INDEX = re.compile(rf"(?P<parent>{_PARENT})\.?\[(?P<index>0|-1)\]\.(?P<field>{_FIELD})")
_DOCUMENT_NAME = re.compile(rf"\([ \t]*{_FIELD}[ \t]*\)")
_ENTRY = re.compile(
    r"(?m)^[ \t]*```json[ \t]*\r?\n[ \t]*"
    r'(?P<pair>"[\w .-]{1,128}"[ \t]*:[ \t]*\{\s*'
    rf'"(?P<field>{_FIELD})"[ \t]*:[ \t]*'
    r'(?:"[^"\\\r\n]{0,128}"|-?\d{1,14}|true|false|null))[ \t]*(?=[,}])'
)
_KEY_ERROR = re.compile(r"(?m)^[ \t]*KeyError:[ \t]*(0|-1)[ \t]*\r?$")


def mapping_entry(text, path, start, argstart):
    """A first or last index into one shown mapping entry needs no other entries."""
    index = _INDEX.fullmatch(path)
    call = _DOCUMENT_NAME.match(text, argstart)
    if not index or not call:
        return None
    entries = list(_ENTRY.finditer(text, call.end(), call.end() + 480))
    if len(entries) != 1:
        return None
    entry = entries[0]
    # Require an adjacent input block, optionally after a short loop body.
    gap = text[call.end() : entry.start()].strip().splitlines()
    if gap and gap[-1].strip() == "```":
        gap.pop()
    if gap and (gap[0] != ":" or len(gap) > 3 or any(not line.startswith((" ", "\t")) for line in gap[1:])):
        return None
    if entry["field"] != index["field"]:
        return None
    errors = list(_KEY_ERROR.finditer(text, entry.end(), entry.end() + 2048))
    if len(errors) != 1 or errors[0][1] != index["index"]:
        return None
    # Complete only the two braces framing the first shown scalar member.
    data = read_object("{" + entry["pair"] + "}}")
    for key in reversed(index["parent"].split(".")[1:]):
        data = {key: data}
    return Excerpt(
        path,
        data,
        [text[start : call.end()], entry["pair"], errors[0][0].strip()],
        start,
        call.end(),
        "Index a mapping with one shown entry",
        f"Places only the first shown mapping key and its {index['field']} field under "
        f"{index['parent']}. No file or other entries are used.",
    )


_ROWS = re.compile(
    rf"(?m)(?P<parent>{_PARENT})\[\*\][^\r\n]{{0,80}}\r?\n[ \t]*```(?:json|python)?[ \t]*\r?\n"
    r"(?P<rows>(?:[ \t]*\{[^\r\n]{0,768}\}[ \t]*\r?\n){2,8})[ \t]*```[ \t]*\r?$"
)
_FILTER = re.compile(
    rf"(?m)^[ \t]*(?:{_FIELD}[ \t]*=[ \t]*)?(?P<call>{_FIELD}\([ \t]*)?"
    rf"""(?P<template>f)?(?P<quote>['"])(?P<base>{_PARENT}|\$(?:\.\{{{_FIELD}\}}){{1,8}})"""
    rf"(?P<suffix>\[\?(?P<negated>!)?\(@\.(?P<field>{_FIELD})(?:[ \t]*(?P<op>==|!=)[ \t]*null)?\)\])"
    r"(?P=quote)(?(call)[ \t]*\))[ \t]*(?=#|\r?$)"
)


def projected_rows(text, decode):
    """The literal predicate can be isolated without expanding a template."""
    groups = list(_ROWS.finditer(text))
    if len(groups) != 1:
        return
    source = groups[0]
    rows = [decode(line.strip()) for line in source["rows"].splitlines()]
    if not all(type(row) is dict for row in rows):
        return
    for query in list(_FILTER.finditer(text, source.end(), source.end() + 1400))[:4]:
        if "{" in query["base"]:
            if not query["template"] or source["parent"].count(".") != query["base"].count("."):
                continue
        elif source["parent"] != query["base"]:
            continue
        if {query["field"] in row for row in rows} != {True, False}:
            continue
        label = {
            "==": "Compare a field to null with ==",
            "!=": "Compare a field to null with !=",
            None: "Filter rows by field presence",
        }[query["op"]]
        yield Excerpt(
            "$" + query["suffix"],
            rows,
            [source[0], query[0]],
            query.start(),
            query.end(),
            "Try a negated field filter" if query["negated"] else label,
            "Uses the shown wildcard results as the root array and applies only the literal filter. "
            "No parent path is evaluated or expanded.",
        )


_CONFIG = re.compile(
    r'(?m)^[ \t]*(?:-[ \t]*)?(?:find_key|jsonpath|query|path):[ \t]*"(?P<path>\$[^"\\\r\n]{1,319})"[ \t]*\r?$'
)
_BEFORE = re.compile(
    r"(?im)^[ \t]*(?:working|before|input|original)\b[^\r\n]{0,96}:[ \t]*\r?\n"
    r"[ \t]*(?P<ticks>```|`)(?:json[ \t]*\r?\n)?\s*(?P<data>\{[^`]{1,1380}\})\s*(?P=ticks)"
)
_TAIL = re.compile(r"(?<=\}),[ \t]*\r?\n[ \t]*\.\.\.[ \t]*\r?\n[ \t]*(?=\])")
_TEST = rf"\(@\.{_FIELD}[ \t]*==[ \t]*'[\w .-]{{1,80}}'\)"
_LOOKUP = re.compile(
    rf"(?P<parent>{_PARENT})\[\?{_TEST}(?:[ \t]*&[ \t]*{_TEST}){{0,2}}\](?:\.{_FIELD}){{0,8}}"
)


def configured_find(text):
    """A labelled original payload and a unique literal configuration selector."""
    if not re.search(r"\.find\(", text) or not re.search(
        r"\b(?:mutat\w*|in-place|corrupt\w*)\b", text, re.I
    ):
        return
    paths = list(_CONFIG.finditer(text))
    inputs = list(_BEFORE.finditer(text))
    if len(paths) != 1 or len(inputs) != 1:
        return
    query, original = paths[0], inputs[0]
    match = _LOOKUP.fullmatch(query["path"])
    if not match:
        return
    # Only a standalone trailing ellipsis after a complete array object can be dropped.
    raw, removed = _TAIL.subn("", original["data"])
    if removed > 1:
        return
    data = read_object(raw)
    selected = data
    for key in match["parent"].split(".")[1:]:
        if type(selected) is not dict or key not in selected:
            return
        selected = selected[key]
    if not selected or type(selected) not in (list, dict):
        return
    yield Excerpt(
        query["path"],
        data,
        [query[0].strip(), original[0].strip()],
        query.start(),
        query.end(),
        "Check for mutation during one lookup",
        "Applies the configured path once to the displayed input or working example. "
        + ("Omits the trailing ellipsis and all unshown array entries. " if removed else "")
        + "Skips replacements and other application steps.",
    )
