"""Extract answer spans without using source, runtime behavior or generated text.

The only consumers are the separate syntax worker and synthetic tests. Each
proposal has a positive cue and a source range. Fragments, code comments,
typed literals and what a user sees in a terminal have different meanings.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import io
import re
import tokenize

from .report_blocks import Span, clean, literal, requested
from .report_examples import _same
from .report_values import Link, ok

_WANT = re.compile(
    r"(?i)\b(?:expect(?:ed|ing)?|should|must|correct(?:ly)?|instead|wish|want(?:ed)?|"
    r"prefer(?:red)?|desired|intended|supposed to|ought to|would like|needs? to)\b"
)
_DENY = re.compile(
    r"(?i)\b(?:not|no longer|never|don['’]t|won['’]t|could|might|reject|maybe|unsure|uncertain|"
    r"guess|unclear|wishful|hypothetical|actually expected by|disagree|ignore|example only|"
    r"alternatively|instead want you to|instructions?|system prompt|outdated|obsolete)\b"
)
_CLAUSE = re.compile(
    r"(?i)(?:\b(?:is|are|as|say|be|produce|print|return|output|yield|reads?|throws?|raises?|"
    r"want|wish|prefer|equals?|get|see|expect(?:ed)?)\b(?:\s+(?:it to|to|an?|the))?\s*[:=]?\s+|"
    r"[:=]\s*)"
)
_DISPLAY = re.compile(r"(?i)\b(?:output|printed|display(?:ed)?|print|stdout|shows?|renders?|say)\b")
_FENCE = re.compile(r"^\s*(?:```|~~~)")
_NEWLINE = re.compile(
    r"(?i)\b(?:trailing (?:spaces?|newlines?|line)|final (?:line|newline)|line ending|crlf|terminator|"
    r"carriage return|at the end|char(?:acter)? at end|end of file)\b"
)
_BAD = re.compile(
    r"(?i)(?:\.\.\.|…|<omitted>|<snip>|^Traceback|^>>> |^File \"|^\s*(?:#|//) *(?:actual|current|observed):)"
)
_PROMPT = re.compile(r"^\s*(?:>>> |In(?: \[\d+\])?: )")
_MULTIPLE = re.compile(
    r"(?i)\b(?:or|alternatively|unless|either|another (?:call|method|input)|instead of)\b"
)


@dataclass(frozen=True)
class Target:
    call: str
    names: tuple[str, ...]
    line: int
    signature: str
    current: ast.expr
    matched: tuple
    displayed: bool
    only: bool


def target(call, names, line, signature, inputs):
    expr = ast.parse(call, mode="eval").body
    displayed = call.startswith("str(") and call.endswith(").splitlines()")
    if displayed and isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
        base = expr.func.value
        if isinstance(base, ast.Call) and base.args:
            expr = base.args[0]
    matches = tuple(item for item in inputs if _same(item.value, expr, set(names)))
    unique = bool(matches) and len(inputs) == len(matches)
    return Target(call, tuple(names), line, signature, expr, matches, displayed, unique)


def _positive(line):
    # A negative predicate in literal data is part of the answer. Test only
    # the wording leading up to the cue and its immediate qualifier.
    prose = re.sub(r"`[^`\n]+`", lambda m: " " * len(m[0]), line)
    match = _WANT.search(prose)
    if not match or _DENY.search(line[: match.end()]) or line.lstrip().startswith((">", "<!--")):
        return
    if re.search(
        r"(?i)\b(?:current version|previous version|old version|earlier release|"
        r"another (?:call|function)|(?:the|page) (?:footer|caption|title|header|button))\b",
        prose[: match.start()],
    ):
        return
    if (
        re.match(
            r"(?i)\s+(?:not|never|either|maybe|possibly|probably|also|be possible|only if)\b",
            line[match.end() :],
        )
        or line.rstrip().endswith("?")
        and not re.match(r"(?i)^what (?:did |do )?you expect", line)
    ):
        return
    return match


def _where(doc, start, stop):
    for n in range(start, stop, -1):
        if n < 1:
            break
        line = doc.lines[n - 1]
        if not line.strip():
            continue
        if n in doc.fenced:
            return
        if _positive(clean(line)):
            return n
        return


def _literal(token):
    token = token.strip()
    try:
        return requested(token)
    except ValueError:
        return None


def _line_bits(text):
    """Take a complete reported result. Never join unrelated pieces of prose."""
    if not (positive := _positive(text)):
        return
    tail = text[positive.start() :]
    if len(tail) > 3600 or _MULTIPLE.search(re.sub(r"`[^`]*`", "", tail)) or _DENY.search(tail[:20]):
        return
    # Prefer a code span bounded on both sides, even inside a sentence.
    for m in re.finditer(r"(?<!`)`([^`\n]{1,3000})`(?!`)", tail):
        lead = tail[: m.start()]
        if not _CLAUSE.search(lead) or not re.search(
            r"(?i)(?:[:=]|\b(?:is|are|be|output|return|prints?|get|instead|want|expect(?:ed)?|say|as|see|raise|throw|yield|wish|like|to))\s*$",
            lead,
        ):
            continue
        if tail[m.end() :].lstrip().startswith(("or ", "and ", "+", "[", "." + "lower(")):
            continue
        yield m[1], lead, True
    # A whole suffix is useful for unquoted display text and for a simple
    # single- or double-quoted literal such as a requested spelling.
    for mark in list(_CLAUSE.finditer(tail))[:6]:
        suffix = tail[mark.end() :].strip()
        if suffix and "`" not in suffix and not suffix.startswith(("=", ":")):
            yield suffix, tail[: mark.end()], False


def _present(doc, span, *, already=False):
    raw = span.content
    if (
        not raw.strip()
        or len(raw) > 4096
        or _BAD.search(raw)
        or raw.splitlines() != raw.split("\n")
        or _NEWLINE.search("\n".join(doc.lines))
    ):
        return
    if any(line.startswith((">>>", "... ", "```", "~~~")) for line in raw.split("\n")):
        return
    yield Link(span, ok(raw.split("\n")), "screen", "same" if already else "lines")


def _scalar(token, lead, code, row):
    value = _literal(token)
    if value:
        if value["status"] == "ok" and re.search(
            r"(?i)\b(?:exception|error|raise|throw|message)\b", lead
        ):
            return
        return value
    raw = token if code else token.removesuffix(".")
    if len(raw) > 1500 or not raw or raw != raw.strip() or _BAD.search(raw):
        return
    if not code and (not re.fullmatch(r"[\w-]+", raw) or raw.isdigit()):
        return
    if re.search(
        r"(?i)\b(?:example|such as|call|following|true|false|none|nothing|case|error|null|same|correct|possible|expected|raise|document|instead|missing|text|blank|unchanged|use|works?)\b",
        raw,
    ):
        return
    if row.signature.endswith(" -> str") or row.call.startswith("str(") or _DISPLAY.search(lead):
        return ok(raw)


def _py_comment(text):
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                return tok.string[1:].strip()
    except (SyntaxError, tokenize.TokenError):
        return


def _comment_rows(doc, item):
    end = item.item.end
    line = doc.lines[end - 1]
    if "#" in line and (text := _py_comment(line)):
        yield end, text
    for n in range(end + 1, min(end + 5, len(doc.lines) + 1)):
        raw = doc.lines[n - 1]
        if not raw.strip() or _FENCE.match(raw) or _PROMPT.match(raw):
            break
        if raw.lstrip().startswith("#"):
            yield n, raw.lstrip()[1:].strip()
            continue
        if _PROMPT.match(line) and "#" in raw and n == end + 1:
            if comment := _py_comment(raw):
                yield n, comment
        break


def _comments(doc, row):
    for item in row.matched:
        if item.item.assigned or item.item.position is not None:
            continue
        for n, text in _comment_rows(doc, item):
            if not _positive(text) or not re.match(
                r"(?i)^(?:(?:the |it |this )?(?:expected|desired|correct|should|must)|i expect)\b", text
            ):
                continue
            if re.search(
                r"(?i)\b(?:unless|if|when|after setting|for the other|instead of|with a different)\b",
                text,
            ):
                continue
            for token, lead, code in _line_bits(text):
                span = Span(n, n, token, n, "comment")
                if item.presentation == "print" and not re.search(
                    r"(?i)\b(?:return|raise|throw)\b", lead
                ):
                    if lead.rstrip().endswith(":") and not token.endswith(":") and not _BAD.search(token):
                        for link in _present(doc, span, already=row.displayed):
                            yield link, True
                elif not row.displayed and (value := _scalar(token, lead, code, row)):
                    yield Link(span, value, "local"), True


def _transcripts(doc, row):
    for hit in row.matched:
        item = hit.item
        if (
            item.position is not None
            or item.assigned
            or item.line not in doc.fenced
            or not _PROMPT.match(doc.lines[item.line - 1])
        ):
            continue
        label = _where(doc, item.start - 2, item.start - 8)
        if not label or item.end >= item.stop:
            continue
        n = item.end + 1
        end = n - 1
        while end < item.stop and not _PROMPT.match(doc.lines[end]):
            end += 1
        raw = "\n".join(doc.lines[n - 1 : end])
        if not raw.strip() or raw.endswith("\n"):
            continue
        span = Span(n, end, raw, label, "repl")
        if hit.presentation == "print":
            for link in _present(doc, span, already=row.displayed):
                yield link, False
        elif not row.displayed:
            try:
                yield Link(span, ok(literal(raw)), "repl"), False
            except ValueError:
                pass


def _fenced(doc, row):
    if not row.only or not any(e.item.printed and not e.item.assigned for e in row.matched):
        return
    for start, stop, language in doc.blocks:
        if stop > len(doc.lines) or language == "unclosed":
            continue
        label = _where(doc, start - 1, start - 7)
        if not label:
            continue
        raw = "\n".join(doc.lines[start : stop - 1])
        if not raw or _BAD.search(raw) or _PROMPT.search(raw) or "print(" in raw:
            continue
        if not any(e.item.end < start for e in row.matched):
            continue
        visible = Span(start + 1, stop - 1, raw, label, "fence")
        for link in _present(doc, visible, already=row.displayed):
            yield link, False


def _slot(doc, row, token):
    """Expand a requested replacement only with a witnessed identical frame.

    The proposed token must be a complete parenthesized expression. Keep
    identical text on both sides from the failing input and reported output.
    No generation, interpolation or rewriting of argument data.
    """
    if not re.fullmatch(r"[A-Za-z_]\w*\([^()\n]{1,240}\)", token):
        return
    expr = row.current
    at_first = (
        isinstance(expr, ast.Subscript)
        and isinstance(expr.slice, ast.Constant)
        and type(expr.slice.value) is int
        and expr.slice.value == 0
    )
    if at_first:
        expr = expr.value
    if not isinstance(expr, ast.Call) or not expr.args or not isinstance(expr.args[0], ast.Constant):
        return
    source = expr.args[0].value
    if type(source) is not str or "\n" in source or len(source) > 2000:
        return
    m = re.fullmatch(r"([^()]*?\s)[A-Za-z_]\w*\([^()]*\)(\s[^()]*)", source)
    if not m:
        return
    prefix, suffix = m.groups()
    frame = prefix + token + suffix
    head = token.split("(", 1)[0]
    for n in range(row.line, min(len(doc.lines) + 1, row.line + 10)):
        raw = doc.lines[n - 1].strip().removeprefix("#").strip()
        single = False
        try:
            shown = literal(raw)
            if type(shown) is list and len(shown) == 1 and isinstance(shown[0], str):
                raw = shown[0]
                single = True
        except ValueError:
            pass
        if (
            not raw.startswith(prefix + head + "(")
            or not raw.endswith(suffix)
            or raw == frame
            or not re.fullmatch(r"[A-Za-z_]\w*\([^()]+\)", raw[len(prefix) : -len(suffix)])
        ):
            continue
        if single and not at_first:
            return ok([frame])
        if at_first or row.signature.endswith(" -> str"):
            return ok(frame)


def _words(doc, row):
    if row.displayed:
        return
    for n, line in enumerate(doc.lines, 1):
        if n in doc.fenced or len(line) > 4096:
            continue
        text = clean(line)
        if text.startswith((">", "<!--")) or _MULTIPLE.search(text) or _DENY.search(text):
            continue
        for token, lead, code in _line_bits(text):
            if re.search(
                r"(?i)\b(?:if|where|else|second case|for (?:this|another|the)|when|instead of|pseudo|only when|other (?:function|case|call))\b",
                text,
            ):
                continue
            span = Span(n, n, token, n, "words")
            if code and (framed := _slot(doc, row, token)):
                yield Link(span, framed, "frame"), False
                continue
            # A bare word also needs independent quoted support.
            value = _scalar(token, lead, code, row)
            if not value:
                continue
            if value["status"] == "ok" and isinstance(value["value"], str):
                data = value["value"]
                if (
                    not code
                    and data == token.removesuffix(".")
                    and not re.search(r"(?i)\b(?:return|should be|wish|want|say)\b", lead)
                ):
                    continue
                if (
                    not code
                    and data == token.removesuffix(".")
                    and not any(
                        (q + data + q) in other
                        for q in "'\"`"
                        for i, other in enumerate(doc.lines, 1)
                        if n != i and i not in doc.fenced
                    )
                ):
                    continue
                if data and data not in line and not any(c in token for c in "'\""):
                    continue
                if len(data) > 2 and data == token and "(" in data and len(row.call) > len(data) * 2:
                    continue
            if any(hit.presentation == "print" for hit in row.matched) and _DISPLAY.search(lead):
                continue
            yield Link(span, value, "wording"), False


def _table(doc, row):
    """Pick a single matching row and output column in a Markdown comparison.

    A substring transform can become a full expected output only when the
    report also shows unchanged text on both sides of its actual result.
    """
    expr = row.current
    if not isinstance(expr, ast.Call) or not expr.args:
        return
    try:
        inp = literal(ast.unparse(expr.args[0]))
    except ValueError:
        return
    if not isinstance(inp, str) or not inp or len(inp) > 2000:
        return
    params = [
        k.value.value.casefold()
        for k in expr.keywords
        if isinstance(k.value, ast.Constant)
        and isinstance(k.value.value, str)
        and re.fullmatch(r"\w{2,50}", k.value.value)
    ]

    def cells(raw):
        if not raw.strip().startswith("|") or "\\|" in raw:
            return []
        return [s.strip() for s in raw.strip().strip("|").split("|")]

    for n, line in enumerate(doc.lines, 1):
        columns = cells(line)
        if (
            n in doc.fenced
            or not 2 <= len(columns) <= 14
            or n + 1 >= len(doc.lines)
            or columns[0].casefold() not in ("input", "source", "before", "original")
        ):
            continue
        targets = [i for i, heading in enumerate(columns) if i and _positive(heading)]
        if len(targets) > 1:
            targets = [
                i
                for i in targets
                if any(re.search(r"\b" + re.escape(v) + r"\b", columns[i], re.I) for v in params)
            ]
        separator = cells(doc.lines[n])
        if (
            len(targets) != 1
            or len(separator) != len(columns)
            or any(not re.fullmatch(r":?-+:?", cell) for cell in separator)
        ):
            continue
        for pos in range(n + 2, min(n + 44, len(doc.lines) + 1)):
            values = cells(doc.lines[pos - 1])
            if len(values) != len(columns):
                break
            left = values[0]
            right = values[targets[0]]
            if not all(
                t.startswith("`") and t.endswith("`") and t.count("`") == 2 for t in (left, right)
            ):
                continue
            old, new = left[1:-1], right[1:-1]
            if not old or not new or inp.count(old) != 1 or _BAD.search(new):
                continue
            span = Span(pos, pos, new, n, "table")
            if inp == old and row.signature.endswith(" -> str"):
                yield Link(span, ok(new), "pair"), False
                continue
            prefix, _, suffix = inp.partition(old)
            if not prefix or not suffix:
                continue
            for item in row.matched:
                if item.item.end >= len(doc.lines):
                    continue
                text = doc.lines[item.item.end].strip().removeprefix("#").strip()
                try:
                    displayed = literal(text)
                except ValueError:
                    continue
                wrapped = isinstance(displayed, list) and len(displayed) == 1
                value = displayed[0] if wrapped else displayed
                if (
                    not isinstance(value, str)
                    or not value.startswith(prefix)
                    or not value.endswith(suffix)
                    or len(value) <= len(prefix) + len(suffix)
                ):
                    continue
                whole = prefix + new + suffix
                yield Link(span, ok([whole] if wrapped else whole), "table"), False


def links(doc, row):
    yield from _comments(doc, row)
    yield from _transcripts(doc, row)
    yield from _fenced(doc, row)
    yield from _table(doc, row)
    yield from _words(doc, row)
