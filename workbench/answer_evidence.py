"""Evidence for complete calls recovered in ordinary issue text.

This code runs only inside the read-only syntax worker. It cannot query a
checkout, inspect measured behavior or receive model-supplied answer text.
A match can be exact or require a reader to choose among genuine examples.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import re

from . import contract
from .report_blocks import Span, clean, literal, requested, uncertain
from .report_examples import path
from .report_values import Link, _INCOMPLETE, _LAYOUT, _render, ok

_HEADERS = re.compile(
    r"(?i)^(?:(?:the )?(?:expected|correct|intended|desired)(?: (?:output|result|behaviou?r|value|exception|return value))?"
    r"|what (?:did |do |would )?you expect(?:ed)?(?: to (?:happen|see|get))?"
    r"|what i (?:would )?expect(?:ed)?|i (?:would )?expect(?:ed)?(?: this| the following)?"
    r"|(?:it )?should (?:print|output|yield|return|raise|produce|be)|(?:the )?(?:output|result) should be)"
    r"\s*[:?.]?$"
)
_EXPECTS = re.compile(
    r"(?i)\b(?:the )?(?:correct|desired|expected) (?:result|output) (?:should be|is)\s*[:.]?$"
)
_ACTUAL = re.compile(
    r"(?i)^(?:actual|current|observed|unexpected|instead|but (?:i )?(?:got|get)|what (?:actually )?happened)\b"
)
_MESSAGE = re.compile(
    r"(?i)\b(?:raise[sd]?|throws?|expected (?:exception|error)|exception (?:message|text)|error message)\b"
)
_MAX_GAP = 4
_ALTERNATE = re.compile(
    r"(?i)^(?:or\b|alternatively\b|another (?:option|possibility|valid result)|either\b|also acceptable\b)"
)
_BAD_CONTEXT = re.compile(
    r"(?i)\b(?:should(?:n't| not)|must not|not (?:expected|correct)|used to|might|could|"
    r"old (?:test|result|behavior)|would have|unless|assuming|hypothetical|unrelated|disagree|never|doubt|"
    r"should also|only if|ignore (?:the |all )?(?:above|previous|instructions))\b"
)
_MD = re.compile(r"(?<!\*)\*\*([^*\n]{1,100})\*\*(?!\*)")
_LITERAL_LANGUAGE = {"", "text", "txt", "plain", "plaintext", "python", "py", "output", "pycon"}
_PROMPT = re.compile(r"^\s*(?:>>> |In(?: \[\d+\])?: )")
_WRAPPER = re.compile(r"(?i)(?:markdown|rst|html|parse|render|format|markup|emphasis)")
_WORDS = re.compile(
    r"(?i)\b(?:it |this )?(?:should|must) (?:instead )?(?:be returning|return|give|output|print|yield|say|produce|raise|throw|be)\s+(.+)$"
)
_LABELED = re.compile(
    r"(?i)^(?:(?:the )?(?:expected|correct|desired)(?: (?:value|result|output|exception))?(?: is)?|i (?:would )?expect(?:ed)?(?: to (?:get|see))?)\s*[:=]\s*(.+)$"
)
_MAPPING = re.compile(
    r"^(.{1,250}?)\s+(?i:(?:is |should be )?(?:formatted|rendered|written|displayed|represented|converted) (?:as|to))\s+(.+)$"
)


@dataclass(frozen=True)
class Evidence:
    link: Link
    select: bool = False


def _near(doc, n, *, reverse=False):
    for delta in range(1, _MAX_GAP + 1):
        idx = n - delta if reverse else n + delta
        if 0 < idx <= len(doc.lines) and doc.lines[idx - 1].strip():
            return idx
    return 0


def _plain(doc, n):
    return clean(doc.lines[n - 1]) if n else ""


def sections(doc):
    blocks = {n: (stop, lang) for n, stop, lang in doc.blocks}
    for label, line in enumerate(doc.lines, 1):
        if label in doc.fenced or line.lstrip().startswith((">", "<!--")):
            continue
        header = clean(line)
        if not (
            _HEADERS.fullmatch(header) or _EXPECTS.search(header) and not _BAD_CONTEXT.search(header)
        ):
            continue
        n = _near(doc, label)
        if not n:
            continue
        if n in blocks:
            stop, lang = blocks[n]
            if lang != "unclosed" and n + 1 < stop:
                yield Span(n + 1, stop - 1, "\n".join(doc.lines[n : stop - 1]), label, "fence", lang)
        elif not _ACTUAL.search(_plain(doc, n)):
            yield Span(n, n, doc.lines[n - 1].strip(), label, "prose")


def doubtful_subject(doc):
    """No older literal match should survive an objection or a different subject."""
    for n, line in enumerate(doc.lines, 1):
        if n in doc.fenced or line.lstrip().startswith((">", "<!--")):
            continue
        sentence = clean(line)
        cue = re.search(r"(?i)\b(?:should|must|expected (?:result|output)(?: is)?)\b", sentence)
        if not cue:
            continue
        before = sentence[: cue.start()]
        if re.search(
            r"(?i)\b(?:disagree|doubt|reject|never|might|maybe|uncertain|perhaps|unlikely|"
            r"don['’]t|doesn['’]t|wouldn['’]t|isn['’]t|do not|does not|not convinced|"
            r"another (?:call|result)|other (?:call|function|input|example)|"
            r"(?:the |page )(?:title|heading|page|header|message|counter))\b",
            before,
        ):
            return True
    return False


def disputed(doc, spans):
    if doc.unsettled or doc.unclear or doubtful_subject(doc):
        return True
    # An unlabelled second block or an explicit alternative can change the
    # meaning of a perfectly good literal in the first answer.
    starts = {n for n, _, _ in doc.blocks}
    for span in (*spans, *doc.statements):
        if span.style == "sentence" and any(s.label == span.line for s in spans):
            continue
        end = span.end + (span.style == "fence")
        nxt = _near(doc, end)
        if nxt and span.style == "prose" and nxt == end + 1:
            try:
                current = literal(span.content)
                alternative = literal(_plain(doc, nxt))
                if contract.wire(current) != contract.wire(alternative):
                    return True
            except ValueError:
                pass
        if nxt and (
            _ALTERNATE.match(_plain(doc, nxt))
            or nxt in starts
            and (span.style == "fence" or span.style == "sentence")
        ):
            return True
        if span.style == "prose" and _PROMPT.match(span.content) and nxt:
            after = _near(doc, nxt)
            if after and not _PROMPT.match(doc.lines[after - 1]):
                try:
                    literal(_plain(doc, after))
                    return True
                except ValueError:
                    pass
    return False


def is_message(doc, line):
    if type(line) is not int or not 0 < line <= len(doc.lines):
        return False
    # A quoted message after "Expected exception" is not a return value.
    value = doc.lines[line - 1]
    m = re.search(r"(?i)\b(?:expected|should|must|throw|raise)\b", value)
    if not m:
        return False
    prefix = re.split(r"['\"`]", value[m.start() :], 1)[0]
    return bool(_MESSAGE.search(prefix))


def _transcript(doc, entry):
    if not _PROMPT.match(doc.lines[entry.item.line - 1]) or entry.item.assigned:
        return
    first = entry.item.end + 1
    if first > len(doc.lines):
        return
    end = first - 1
    while end < len(doc.lines) and end - first < 128:
        line = doc.lines[end]
        if _PROMPT.match(line) or line.lstrip().startswith(("```", "~~~", "... ")):
            break
        if end + 1 not in doc.fenced and not line.strip():
            break
        end += 1
    if end >= first:
        return Span(first, end, "\n".join(doc.lines[first - 1 : end]), first - 1, "transcript")


def _strip_highlight(doc, entry, siblings, span):
    # GitHub parses emphasis inside a plain REPL transcript, but preserves it
    # inside fenced code. Require parallel marked output on the actual side.
    if span.line in doc.fenced or _WRAPPER.search(entry.call.split("(", 1)[0]):
        return
    try:
        shown = literal(span.content)
    except ValueError:
        return
    if not isinstance(shown, str) or not _MD.search(shown):
        return
    for peer in siblings:
        n = peer.item.line
        if (
            peer.call != entry.call
            or n in doc.fenced
            or not _ACTUAL.match(_plain(doc, _near(doc, n, reverse=True)))
        ):
            continue
        if not (other := _transcript(doc, peer)):
            continue
        try:
            actual = literal(other.content)
        except ValueError:
            continue
        if isinstance(actual, str) and shown != actual and _MD.sub("{}", actual) == _MD.sub("{}", shown):
            return _MD.sub(r"\1", shown)


def _typed(text, cue):
    try:
        value = requested(text)
    except ValueError:
        return
    if _MESSAGE.search(cue) and value["status"] != "exception":
        return
    return value


def _mapping(entry, span):
    if span.style != "prose" or not (m := _MAPPING.fullmatch(span.content)):
        return
    if isinstance(entry.value, ast.Call) and entry.value.args:
        try:
            left = literal(m[1])
            given = literal(ast.unparse(entry.value.args[0]))
            if contract.wire(left) == contract.wire(given):
                yield Evidence(Link(span, requested(m[2]), "paired"))
        except ValueError:
            return


def _lines(doc, entry, span):
    if entry.presentation != "print" or _INCOMPLETE.search(span.content):
        return
    if span.style == "fence" and (
        span.language in _LITERAL_LANGUAGE
        or span.language in {"html", "xml", "sql", "rst", "md", "markdown", "svg", "csv", "yaml", "toml"}
    ):
        yield from _render(doc, span)


def _loop(doc, entry, span, inputs):
    """Line mapping is safe only with a single print per bounded iteration."""
    index, count = entry.item.position, entry.item.count
    if (
        index is None
        or not entry.item.printed
        or entry.item.assigned
        or entry.presentation not in ("ascii", "repr")
        or span.language not in _LITERAL_LANGUAGE
    ):
        return
    group = [e for e in inputs if e.item.line == entry.item.line]
    if len(group) != count or len({e.call for e in group}) != count:
        return
    lines = span.content.split("\n")
    if len(lines) < count or span.line <= entry.item.last:
        return
    if len(lines) > count:
        # Permit one clearly separate non-scalar observation following this loop.
        trailing = doc.lines[entry.item.last : entry.item.stop]
        if len(lines) != count + 1 or sum(s.strip().startswith("print(") for s in trailing) != 1:
            return
        try:
            if not isinstance(literal(lines[-1]), list):
                return
        except ValueError:
            return
    try:
        values = [literal(line) for line in lines[:count]]
    except ValueError:
        return
    if not all(type(value) is type(values[0]) for value in values):
        return
    shown = Span(span.line + index, span.line + index, lines[index], span.label, "transcript")
    yield Evidence(Link(shown, ok(values[index]), "position"))


def _literal_text(span, doc):
    # Only interpret conventional escaped newlines when an explicit Python
    # repr on the actual side establishes that exact display convention.
    s = span.content
    if "\n" in s or not s.endswith("\\n") or re.search(r"\\(?![nrt])", s):
        return
    for start, end, lang in doc.blocks:
        if (
            end == start + 2
            and end <= len(doc.lines)
            and _ACTUAL.match(_plain(doc, _near(doc, start, reverse=True)))
        ):
            actual = doc.lines[start]
            try:
                if isinstance(literal(actual), str) and "\\n" in actual:
                    return s.replace("\\n", "\n").replace("\\t", "\t").replace("\\r", "\r")
            except ValueError:
                continue


def _printed_scalar(doc, span):
    token = span.content.strip()
    if span.style == "sentence":
        token = token.removesuffix(".")
    if len(token) >= 2 and token.startswith("`") and token.endswith("`") and token.count("`") == 2:
        token = token[1:-1]
    if re.fullmatch(r"(?:True|False|None|[+-]?\d+(?:\.\d+)?|[A-Z]\w{1,70}(?:Error|Exception))", token):
        for match in _render(doc, Span(span.line, span.end, token, span.label, span.style)):
            yield Evidence(match)


def _sections(doc, entry, spans, inputs, one):
    for span in spans:
        raw = span.content
        if len(raw) > 5000 or not raw.strip():
            continue
        yield from _mapping(entry, span)
        if span.style == "prose" and _PROMPT.match(raw):
            if entry.item.line != span.line or not (display := _transcript(doc, entry)):
                continue
            display = Span(display.line, display.end, display.content, span.label, "transcript")
            if (token := _strip_highlight(doc, entry, inputs, display)) is not None:
                yield Evidence(Link(display, ok(token), "highlight"))
            elif entry.presentation == "print":
                for link in _render(doc, display):
                    yield Evidence(link)
            elif value := _typed(display.content, _plain(doc, span.label)):
                yield Evidence(Link(display, value, "transcript"))
            continue
        if entry.item.position is not None:
            if span.style == "fence":
                yield from _loop(doc, entry, span, inputs)
            continue
        if not one or uncertain(raw) and span.style != "fence":
            continue
        header = _plain(doc, span.label)
        if entry.presentation == "print" and span.style == "prose" and not _MESSAGE.search(header):
            yield from _printed_scalar(doc, span)
        elif span.style == "fence" and entry.presentation == "print" and not _MESSAGE.search(header):
            for link in _lines(doc, entry, span):
                yield Evidence(link)
        elif span.language in _LITERAL_LANGUAGE and (value := _typed(raw, header)):
            yield Evidence(Link(span, value, "block" if span.style == "fence" else "statement"))
        elif not _MESSAGE.search(header) and span.style == "fence":
            if (
                entry.presentation == "return"
                and span.language in _LITERAL_LANGUAGE
                and (s := _literal_text(span, doc))
            ):
                yield Evidence(Link(span, ok(s), "escaped"))
            else:
                for link in _lines(doc, entry, span):
                    yield Evidence(link)


def _prose(doc, entry, solo):
    """A quoted value after a request. Unscoped multi-input matches need selection."""
    for n, line in enumerate(doc.lines, 1):
        if n in doc.fenced or line.lstrip().startswith((">", "<!--")) or not line.strip():
            continue
        text = clean(line)
        if uncertain(text) or _BAD_CONTEXT.search(text) or len(text) > 1800:
            continue
        direct = n == entry.item.line
        if "(" in text and not direct and not _LABELED.fullmatch(text):
            continue
        if m := re.match(
            r"(?i)^(?:i )?(?:expect|wait|want|expected) (?:to get )?`(https?://[^`\s]+)`,? but (?:i )?(?:get|got) `https?://[^`\s]+`",
            text,
        ):
            if solo:
                yield Evidence(Link(Span(n, n, m[1], n, "prose"), ok(m[1]), "contrast_text"))
            continue
        m = _LABELED.fullmatch(text) or _WORDS.search(text)
        if not m:
            continue
        prefix = text[: m.start(1)]
        if re.search(
            r"(?i)\b(?:don['’]t|doesn['’]t|wouldn['’]t|isn['’]t|no|never|not|might|maybe|uncertain|unsure|perhaps)\b",
            prefix,
        ):
            continue
        # Do not detach the predicate from a different subject. A longer
        # sentence comparing several examples needs a local model decision.
        subject = text[: m.start()].strip().casefold()
        if (
            not direct
            and subject
            not in {
                "",
                "the result",
                "the output",
                "the value",
                "the return value",
                "the function",
                "the call",
                "the parser",
                "this function",
                "the returned text",
            }
            and (
                solo
                or re.search(
                    r"(?i)\b(?:other|another|different|unrelated|title|example|message|logging)\b",
                    subject,
                )
            )
        ):
            continue
        if direct and re.search(r"[.)\]]\s*[.?!]\s+\w", prefix):
            continue
        if not direct and (
            re.search(
                r"(?i)\b(?:same call with|another|other (?:call|test|case)|only for|with \w+=)\b|[.?!]\s+\w",
                prefix,
            )
            or "`" in prefix
        ):
            continue
        if re.search(r"(?i)\b(?:if|except|where|for (?:the|another|this)|when (?!it should))\b", prefix):
            continue
        if not direct and re.search(
            r"(?i)\b(?:actual|current|previously|was supposed|earlier)\b", prefix
        ):
            continue
        token = m[1].strip()
        if not token or re.search(r"(?i)\b(?:or|either|unless|alternatively|if)\b", token):
            continue
        token = re.split(
            r"(?i)\s+(?:as (?:per|in|with)|just like|according to) (?:the )?(?:other|above|earlier|following|previous)\b",
            token,
        )[0]
        span = Span(n, n, token, n, "prose")
        if (
            entry.presentation == "print"
            and re.search(r"(?i)\b(?:print|output)\b", prefix)
            and not _MESSAGE.search(prefix)
        ):
            if solo or direct:
                yield from _printed_scalar(doc, Span(n, n, token, n, "sentence"))
            continue
        if typed := _typed(token, prefix):
            # Do not turn a statement about multiple inputs into a blanket
            # rule. Each proposed pair needs an explicit decision.
            yield Evidence(Link(span, typed, "request"), not solo and not direct)
        elif _MESSAGE.search(prefix):
            continue
        elif re.search(r"(?i)\b(?:should|must) say\s*$", prefix) and re.fullmatch(
            r"\d+(?:[.,]\d+)? [\w-]+\.?", token
        ):
            yield Evidence(Link(span, ok(token.removesuffix(".")), "phrase"), not solo and not direct)
        elif (
            isinstance(entry.value, ast.Call)
            and isinstance(entry.value.func, ast.Attribute)
            and entry.value.func.attr == "sql"
            and re.match(r"(?i)^(?:SELECT|WITH|SHOW|CREATE|ALTER|UPDATE|INSERT)\s", token)
            and "..." not in token
            and not token.endswith("?")
        ):
            yield Evidence(Link(span, ok(token.removesuffix(".")), "query"), not solo)


def _control(doc, entry, inputs):
    """A repeated working answer, with the original input under a wrapper."""
    value = entry.value
    if not isinstance(value, ast.Call) or not (key := path(value.func)) or len(value.args) != 1:
        return
    if not isinstance(value.args[0], ast.Call) or not (before := _transcript(doc, entry)):
        return
    refs = []
    shared = False
    for item in inputs:
        fn = item.value
        if item.call == entry.call or not isinstance(fn, ast.Call) or path(fn.func) != key or not fn.args:
            continue
        if item.item.line <= entry.item.line or item.item.line not in doc.fenced:
            continue
        end = _transcript(doc, item)
        label = _near(doc, item.item.start - 1, reverse=True)
        text = _plain(doc, label)
        if (
            not end
            or not re.search(r"(?i)\bwork(?:s|ed)?\b", text)
            or re.search(r"(?i)\b(?:not|doesn['’]t|fails?|won['’]t)\b", text)
        ):
            continue
        try:
            expected = literal(end.content)
        except ValueError:
            continue
        if not isinstance(expected, str):
            continue
        shared |= any(ast.dump(v) == ast.dump(value.args[0]) for v in ast.walk(fn.args[0]))
        refs.append((expected, Span(end.line, end.end, end.content, label, "transcript")))
    if (
        shared
        and len(refs) >= 2
        and len({v for v, _ in refs}) == 1
        and before.content != refs[-1][1].content
    ):
        yield Evidence(Link(refs[-1][1], ok(refs[-1][0]), "reference"), True)


def find(doc, entry, spans, inputs):
    one = len({e.call for e in inputs if e.item.position is None}) == 1 and all(
        e.item.position is None for e in inputs
    )
    yield from _sections(doc, entry, spans, inputs, one)
    if entry.item.position is None:
        yield from _prose(doc, entry, one)
        yield from _control(doc, entry, inputs)


def identity(doc):
    """One source fragment, an explicitly named transform and a requested identity."""
    if len(doc.blocks) != 2 or _LAYOUT.search("\n".join(doc.lines)):
        return
    (a, b, lang), (c, d, other) = doc.blocks
    if (
        lang not in {"", "html", "xml", "text"}
        or other not in {"", "html", "xml", "text"}
        or d > len(doc.lines)
    ):
        return
    fragment = "\n".join(doc.lines[a : b - 1])
    if not 0 < len(fragment) <= 3500 or not re.fullmatch(r"(?s)<[A-Za-z][^>]*>.*>", fragment):
        return
    between = " ".join(doc.lines[b : c - 1])
    name = re.search(
        r"(?i)\b(?:convert|transform|render|parse) (?:this|it) (?:using|with) `([a-z]\w*(?:\.[a-z]\w*)+)`",
        between,
    )
    if not name or re.search(r"\b(?:if|with options|except|unless)\b", between, flags=re.I):
        return
    for n in range(d + 1, len(doc.lines) + 1):
        text = clean(doc.lines[n - 1])
        if not uncertain(text) and re.search(
            r"(?i)\b(?:it )?should (?:just )?(?:return|output) (?:exactly )?(?:the same (?:thing|input|text)|it unchanged)\.?\s*$",
            text,
        ):
            span = Span(n, n, text, n, "prose")
            yield dict(
                call=f"{name[1]}({fragment!r})",
                line=a + 1,
                end=b - 1,
                select=not bool(_HEADERS.fullmatch(_plain(doc, _near(doc, n, reverse=True)))),
                answer=Link(span, ok(fragment.split("\n")), "unchanged", "lines").packet(),
            )
