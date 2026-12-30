"""One isolated syntax check. Read bytes on stdin and acknowledge only a literal table."""

import ast
from io import StringIO
import keyword
import re
import resource
import sys
import tokenize


def _tokens(text):
    # A whole-module AST for a 2 MiB dictionary can exceed 384 MiB. Stream the
    # grammar and parse each literal separately, retaining no dictionary data.
    lines = StringIO(text, newline=None)
    for kind, token, *_ in tokenize.generate_tokens(lines.readline):
        if kind in (tokenize.COMMENT, tokenize.NL):
            continue
        if kind in (tokenize.NAME, tokenize.OP):
            yield token
        elif kind in (tokenize.NEWLINE, tokenize.ENDMARKER):
            yield kind
        elif kind in (tokenize.STRING, tokenize.NUMBER):
            statement = ast.parse(token).body[0]
            if (
                not isinstance(statement, ast.Expr)
                or not isinstance(statement.value, ast.Constant)
                or type(statement.value.value) not in (str, int)
            ):
                raise ValueError
            yield kind
        else:
            raise ValueError


def _entries(tokens, depth=0):
    """One dictionary at depth zero. Only simple lists can nest inside it."""
    close = "]" if depth else "}"
    item = next(tokens)
    while item != close:
        if not depth:
            if item not in (tokenize.STRING, tokenize.NUMBER) or next(tokens) != ":":
                return False
            item = next(tokens)
        if item == "[" and depth < 4:
            if not _entries(tokens, depth + 1):
                return False
        elif item not in (tokenize.STRING, tokenize.NUMBER):
            return False
        item = next(tokens)
        if item == close:
            break
        if item != ",":
            return False
        item = next(tokens)
    return True


def _table(raw):
    # Parsing decoded text ignores encoding cookies. Reject alternate codecs
    # first so Python cannot interpret the staged bytes as a different program.
    text = raw.decode("utf-8-sig")
    for line in re.split(r"\r\n?|\n", text, maxsplit=2)[:2]:
        if line.lstrip(" \t\f").startswith("#"):
            for cookie in re.findall(r"coding[:=][ \t]*([-\w.]+)", line, re.ASCII):
                if cookie.lower().replace("_", "-") not in ("utf8", "utf-8", "utf-8-sig"):
                    return False

    tokens = _tokens(text)
    name = next(tokens)
    if name == tokenize.STRING:
        if next(tokens) != tokenize.NEWLINE:
            return False
        name = next(tokens)
    if name == "from":
        for part in ("__future__", "import", "unicode_literals", tokenize.NEWLINE):
            if next(tokens) != part:
                return False
        name = next(tokens)
    return (
        isinstance(name, str)
        and name.isascii()
        and name.isidentifier()
        and not name.startswith("__")
        and not keyword.iskeyword(name)
        and len(name) <= 128
        and next(tokens) == "="
        and next(tokens) == "{"
        and _entries(tokens)
        and next(tokens) == tokenize.NEWLINE
        and next(tokens) == tokenize.ENDMARKER
    )


if __name__ == "__main__":
    # The parent also enforces a wall clock and monitors resident memory on macOS.
    maximum, cpu, memory = map(int, sys.argv[1:])
    limits = {resource.RLIMIT_CPU: cpu, resource.RLIMIT_CORE: 0, resource.RLIMIT_FSIZE: 0}
    if sys.platform.startswith("linux"):
        limits[resource.RLIMIT_AS] = memory
    for kind, cap in limits.items():
        _, hard = resource.getrlimit(kind)
        cap = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
        resource.setrlimit(kind, (cap, cap))
    source = sys.stdin.buffer.read(maximum + 1)
    if len(source) <= maximum and _table(source):
        sys.stdout.buffer.write(b"yes")
