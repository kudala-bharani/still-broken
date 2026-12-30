"""Translate only built-in Markdown constructors and literal option lines to data."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import re
import shlex

from .markdown_cases import EXTENSIONS
from .literals import literal

_IMPORT = re.compile(
    r"(?m)^[ \t]*(?:(?:>>>|>)[ \t]+)?(?P<source>from[ \t]+markdown\.extensions(?:\.[a-z_]+)?[ \t]+import[ \t]+[\w, \t]{1,260})"
)
_CLI = re.compile(
    r"(?m)^[ \t]*(?:[$>][ \t]*)?(?P<command>python(?:3(?:\.\d+)?)?[ \t]+-m[ \t]+markdown|markdown_py)(?P<arguments>[ \t]+[^\n\r`]{0,250})"
)
_SECTION = re.compile(r"(?m)^ *(?:markdown_extensions):[ \t]*\r?\n")
_MEMBER = re.compile(r"^[ ]{0,10}- +(?:markdown\.extensions\.)?([a-z_0-9]+):? *$")
_FIELD = re.compile(r"^ {2,16}([a-zA-Z_]+): +([^#]{1,96})$")


@dataclass
class Extension:
    name: str
    options: dict


def _symbol(name):
    parts = name.removeprefix("markdown.extensions.").split(".")
    if len(parts) == 2 and parts[0] in EXTENSIONS and EXTENSIONS[parts[0]] == parts[1]:
        return parts[0]
    return None


def imports(text):
    """Allow only a named module or an exact bundled extension class."""
    names = {}
    for m in list(_IMPORT.finditer(text))[:25]:
        try:
            node = ast.parse(m["source"]).body[0]
        except (SyntaxError, ValueError, IndexError, RecursionError):
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        for alias in node.names:
            key = alias.asname or alias.name
            full = f"{node.module}.{alias.name}"
            if _symbol(full) or (node.module == "markdown.extensions" and alias.name in EXTENSIONS):
                names[key] = (full, [m[0].strip()], m.start())
    return names


def _constructor(node, registered, bindings):
    if not isinstance(node, ast.Call) or node.args or len(node.keywords) > 8:
        raise ValueError("Only bundled extension constructors with literal keyword arguments are accepted.")
    parts = []
    target = node.func
    while isinstance(target, ast.Attribute) and len(parts) < 4:
        parts.insert(0, target.attr)
        target = target.value
    if not isinstance(target, ast.Name):
        raise ValueError("Unknown extension.")
    key = target.id
    if key in registered:
        name, evidence = registered[key]
    elif key == "markdown" and key not in bindings:
        name, evidence = "markdown", []
    else:
        raise ValueError("Unconfirmed extension class.")
    ext = _symbol(".".join([name, *parts]))
    if not ext or not name.startswith("markdown"):
        raise ValueError("Unknown built-in extension.")
    values = {}
    proof = list(evidence)
    for kw in node.keywords:
        if not kw.arg or kw.arg in values:
            raise ValueError("Use unique option names.")
        refs = {a.id for a in ast.walk(kw.value) if isinstance(a, ast.Name)}
        values[kw.arg] = literal(kw.value, {r: bindings[r][0] for r in refs if r in bindings})
        proof.extend(s for ref in sorted(refs) if ref in bindings for s in bindings[ref][1])
    return Extension(ext, values), proof


def extension_list(node, registered, bindings):
    if not isinstance(node, (ast.List, ast.Tuple)) or len(node.elts) > 10:
        raise ValueError("Use a short list of built-in extensions.")
    extensions = []
    proof = []
    for item in node.elts:
        if isinstance(item, ast.Call):
            ext, source = _constructor(item, registered, bindings)
            proof.extend(source)
            extensions.append(ext)
        else:
            extensions.append(literal(item))
    return extensions, proof


def from_cli(text):
    matches = list(_CLI.finditer(text))
    if not matches:
        return None
    if len(matches) > 1:
        raise ValueError("Multiple command lines.")
    match = matches[0]
    # Treat the filename as context only. Never open it or pass it to Markdown.
    args = iter(shlex.split(match["arguments"]))
    names = []
    source = False
    output = {}
    for arg in args:
        if arg in ("-x", "--extension"):
            names.append(next(args, "").removeprefix("markdown.extensions."))
        elif arg in ("-o", "--output_format", "--output-format"):
            output["output_format"] = next(args, "")
        elif arg in (">", "|"):
            break
        elif arg.startswith("-") or source:
            raise ValueError("Unsupported Markdown flag.")
        else:
            source = True
    return {"extensions": names, **({"options": output} if output else {})}, [match[0].strip()]


def from_lines(text):
    """Read one simple indented extension list. No YAML construction or loading."""
    matches = list(_SECTION.finditer(text))
    if not matches:
        return None
    if len(matches) > 1:
        raise ValueError("Multiple extension lists.")
    start = matches[0]
    lines = text[start.end() :].splitlines()
    names = []
    configs = {}
    proof = [start[0].strip()]
    key = None
    for line in lines[:32]:
        if not line.strip():
            continue
        if line.startswith(("```", "~~~")):
            break
        if item := _MEMBER.fullmatch(line):
            key = item[1]
            if key not in EXTENSIONS:
                raise ValueError("Unrecognized extension.")
            names.append(key)
        elif key and (field := _FIELD.fullmatch(line)):
            label, raw = field[1], field[2].strip()
            values = configs.setdefault(key, {})
            if label in values:
                raise ValueError("Repeated setting.")
            if raw.lower() in {"true", "false"}:
                value = raw.lower() == "true"
            elif raw.isdecimal() and len(raw) < 3:
                value = int(raw)
            elif re.fullmatch("[a-zA-Z_ -]+", raw):
                value = raw
            elif raw[:1] in ("'", '"') and raw[-1:] == raw[:1] and "\\" not in raw:
                value = raw[1:-1]
            else:
                raise ValueError("Unknown option format.")
            values[label] = value
        elif re.match(r"^[\w_-]+:", line):
            break
        else:
            raise ValueError("Unrecognized extension setting.")
        proof.append(line)
    else:
        if len(lines) >= 32:
            raise ValueError("Truncated configuration.")
    if not names:
        raise ValueError("Incomplete extension list.")
    return {"extensions": names, **({"options": {"extension_configs": configs}} if configs else {})}, proof
