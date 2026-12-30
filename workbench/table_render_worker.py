"""Emit bounded literal-only chunks in a disposable interpreter, never importing the checkout."""

import ast
from io import StringIO
from pathlib import Path
import re
import resource
import sys
import tokenize


def _constant(token):
    """The only source for a generated scalar is a parsed str or int constant."""
    statement = ast.parse(token.string).body[0]
    if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Constant):
        raise ValueError
    value = statement.value.value
    if type(value) not in (str, int):
        raise ValueError
    return repr(value).encode()


def _pairs(tokens):
    # The original grammar has already been checked. Split only at the outer
    # comma or brace, never inside a string, comment, or nested list.
    depth = 0
    entry = bytearray()
    for token in tokens:
        if token.type in (tokenize.STRING, tokenize.NUMBER):
            entry.extend(_constant(token))
        elif token.string == "}" or (token.string == "," and not depth):
            if entry:
                yield bytes(entry) + b",\n"
                entry.clear()
            if token.string == "}":
                return
        elif token.string in ("[", "]", ":", ","):
            depth += (token.string == "[") - (token.string == "]")
            if token.string == "]" and entry.endswith(b","):
                entry.pop()  # Optional trailing list comma.
            entry.extend(token.string.encode("ascii"))
        else:
            raise ValueError
    raise ValueError


def _chunks(tokens, limit):
    header, footer = b"data = {\n", b"}\n"
    data = bytearray(header)
    for entry in _pairs(tokens):
        if len(header) + len(entry) + len(footer) > limit:
            raise ValueError
        if len(data) + len(entry) + len(footer) > limit:
            yield bytes(data) + footer
            data = bytearray(header)
        data.extend(entry)
    yield bytes(data) + footer


def _render(raw, prefix, limit, maximum):
    # Reuse the exact validator behind the raw table option. A second streaming
    # pass retains the spellings only long enough to emit each canonical entry.
    from literal_table_worker import _table

    if not _table(raw) or not re.fullmatch(r"_sb_table_[a-f0-9]{16}_", prefix):
        raise ValueError
    stream = StringIO(raw.decode("utf-8-sig"), newline=None)
    tokens = (
        t
        for t in tokenize.generate_tokens(stream.readline)
        if t.type not in (tokenize.COMMENT, tokenize.NL)
    )
    token = next(tokens)
    main = bytearray()
    if token.type == tokenize.STRING:
        main.extend(_constant(token) + b"\n")
        next(tokens)  # newline
        token = next(tokens)
    if token.string == "from":
        main.extend(b"from __future__ import unicode_literals\n")
        for _ in range(4):  # __future__, import, unicode_literals, newline
            next(tokens)
        token = next(tokens)
    name = token.string
    if not re.fullmatch(r"(?!__)[A-Za-z_][A-Za-z_0-9]{0,127}", name):
        raise ValueError
    if next(tokens).string != "=" or next(tokens).string != "{":
        raise ValueError
    chunks = []
    for i, chunk in enumerate(_chunks(tokens, limit)):
        maximum -= len(chunk)
        main.extend(f"from .{prefix}{i} import data as __part\n".encode("ascii"))
        action = f"{name}.update(__part)" if i else f"{name} = __part.copy()"
        main.extend((action + "\n").encode("ascii"))
        if len(main) > min(limit, maximum):
            raise ValueError
        chunks.append(chunk)
    main.extend(b"del __part\n")
    if len(main) > min(limit, maximum):
        raise ValueError
    # repr escapes NULs. Only the worker introduces framing delimiters.
    return b"\0".join([main, *chunks]) + b"\0"


if __name__ == "__main__":
    prefix = sys.argv[1]
    size, limit, maximum, cpu, memory = map(int, sys.argv[2:])
    caps = {resource.RLIMIT_CPU: cpu, resource.RLIMIT_CORE: 0, resource.RLIMIT_FSIZE: 0}
    if sys.platform.startswith("linux"):
        caps[resource.RLIMIT_AS] = memory
    for kind, cap in caps.items():
        _, hard = resource.getrlimit(kind)
        cap = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
        resource.setrlimit(kind, (cap, cap))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    source = sys.stdin.buffer.read(size + 1)
    if len(source) <= size:
        sys.stdout.buffer.write(_render(source, prefix, limit, maximum))
