"""Link explicitly requested result spans to a concrete, earlier selected call.

Evidence is limited to the report itself. The decision layer can select a typed
value, one bounded projection or an explanation for leaving a field empty.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import re
import io
import tokenize

from . import contract, expressions
from .report_blocks import Document, Span, cue, literal, requested, uncertain
from .report_examples import View, path


def ok(value):
    return {"status": "ok", "value": value}


@dataclass(frozen=True)
class Link:
    span: Span
    expected: dict
    method: str
    observe: str = "same"
    kwargs: dict | None = None

    def packet(self):
        contract.validate_expected(self.expected, optional=False)
        return dict(
            method=self.method,
            expected=self.expected,
            observe=self.observe,
            kwargs=self.kwargs,
            line=self.span.line,
            end=self.span.end,
            label=self.span.label,
        )


_LAYOUT = re.compile(
    r"(?i)\b(?:newline|line ending|line break|trailing [\w ]{0,14}(?:space|line|break)|"
    r"carriage return|extra (?:empty|blank) line|CRLF|end of file|verbatim byte)s?\b|\\[nr]"
)
_INCOMPLETE = re.compile(
    r"(?i)^\s*(?:Traceback|Error:|File [\"']|Out\s*\[\d+\]:|>>>|In \[\d+\]:|[-+]{3}(?: |$)|"
    r"(?:actual|current|expected|desired)(?: (?:result|output))?\s*:)|\.\.\.|…|<omitted>|<snip>",
    re.M,
)
_TYPED_LANGS = {"", "py", "python", "python3", "pycon", "text", "txt", "output", "plain", "plaintext"}
_MARKUP = {"html", "xml", "svg", "markdown", "md", "rst", "yaml", "toml", "sql", "csv", "ini"}
_CONTEXT = re.compile(
    r"(?i)\b(?:when|only (?:if|for)|unless|instead of using|but if|for (?:this|the) (?:other|second|first)|"
    r"except (?:for|when)|in (?:the |my )?(?:other|second|first) (?:case|example))\b"
)
_PRINTABLE = re.compile(r"(?s)\A(?:<[\w!/?][^>]*>.*|.+\n.+|[|+#-][|+-].*)\Z")


def _render(doc, span, method="display"):
    content = span.content
    if (
        not content.strip()
        or len(content) > 5000
        or _INCOMPLETE.search(content)
        or _LAYOUT.search("\n".join(doc.lines))
        or content.splitlines() != content.split("\n")
        or any(line.startswith(("```", "~~~")) for line in content.split("\n"))
    ):
        return
    yield Link(span, ok(content.split("\n")), method, "lines")


def _direct_display(view):
    return view.printed()


def _repr_only(view):
    return (
        bool(view.outlets)
        and not view.mixed
        and not view.other
        and all(
            e.printed
            and isinstance(e.expr, ast.Call)
            and path(e.expr.func) == "repr"
            and len(e.expr.args) == 1
            and not e.expr.keywords
            and view.matches(e.expr.args[0])
            for e in view.outlets
        )
    )


def _has_both(doc, span):
    return any(
        line.strip().lower().strip("*# :.")
        in {"actual", "actual output", "actual result", "current output", "observed"}
        and not span.line <= n <= span.end
        for n, line in enumerate(doc.lines, 1)
        if n not in doc.fenced
    )


def _block(view, doc, span):
    content = span.content
    if span.language not in _TYPED_LANGS | _MARKUP or _INCOMPLETE.search(content):
        return
    if _direct_display(view):
        yield from _render(doc, span)
        return
    if span.language in _TYPED_LANGS:
        try:
            value = literal(content)
        except ValueError:
            pass
        else:
            yield Link(span, ok(value), "block")
            return
    # Raw text must actually look like a complete rendering. A Python
    # fixture, placeholder or explanation is not a string return value.
    if (
        span.language in {"py", "python", "python3", "pycon"}
        or not (span.language in _MARKUP or _PRINTABLE.fullmatch(content))
        or not _has_both(doc, span)
        or _LAYOUT.search("\n".join(doc.lines))
        or content != content.strip("\n")
    ):
        return
    if span.language not in _MARKUP:
        try:
            ast.parse(content)
            return
        except (ValueError, SyntaxError):
            pass
    yield Link(span, ok(content), "verbatim")


def _transcript(view, doc):
    for item in view.exact:
        if item.assigned or item.position is not None and item.last != item.end:
            continue
        block = next((s for s in doc.expected if s.style == "fence" and s.line == item.start), None)
        if block is None:
            continue
        span = doc.transcript(item)
        if not span:
            continue
        if item.printed:
            if item.position is None:
                yield from _render(doc, span)
            continue
        lines = span.content.split("\n")
        if item.position is None:
            try:
                yield Link(span, ok(literal(span.content)), "transcript")
            except ValueError:
                continue
        elif len(lines) == item.count and len(lines) > 1:
            # Reject the entire alignment for a missing, duplicate or
            # nonliteral row. A loop must show one complete result per input.
            try:
                values = [literal(s) for s in lines]
            except ValueError:
                continue
            hits = [e.position for e in view.exact if e.line == item.line]
            if len(hits) == 1:
                n = span.line + item.position
                yield Link(
                    Span(n, n, lines[item.position], block.label, "transcript"),
                    ok(values[item.position]),
                    "position",
                )


def _typed_input(node):
    data = expressions._literal(node, {})
    if not expressions._size_ok(data):
        raise ValueError
    return data


def _arrow(view, span):
    if (
        not view.exact
        or view.outlets
        or not isinstance(view.wanted, ast.Call)
        or len(view.wanted.args) != 1
    ):
        return
    match = re.fullmatch(r"(.{1,240}?)\s*(?:->|=>|→|⟶)\s*(.{1,500})", span.content)
    if not match or uncertain(span.content) or span.content.count("->") > 1:
        return
    try:
        key = literal(match[1])
        if contract.wire(key) != contract.wire(_typed_input(view.first)):
            return
        if any(
            isinstance(e.expr, ast.Call)
            and e.expr.args
            and contract.wire(_typed_input(e.expr.args[0])) == contract.wire(key)
            for e in view.other
        ):
            return
    except ValueError:
        return
    try:
        out = requested(match[2])
    except ValueError:
        word = match[2].strip()
        if not re.fullmatch(r"[^\W\d_][\w'-]{0,90}", word) or word.casefold() in {
            "true",
            "false",
            "nan",
            "nil",
            "none",
            "null",
            "missing",
            "nothing",
            "unchanged",
            "valid",
            "invalid",
            "ok",
            "fine",
            "error",
            "success",
            "fail",
            "works",
            "empty",
            "crash",
            "pass",
            "ignored",
            "exception",
        }:
            return
        out = ok(word)
    yield Link(span, out, "arrow")


def _token_sequence(view, span):
    # A list of outputs in prose is not necessarily in input order. Match
    # the selected text to one exact, unique sequence of nonseparator runs.
    if not view.exact or view.outlets or not view.other or not view.first:
        return
    token = span.content.split(": ", 1)[0].strip()
    if not re.fullmatch(r"`[^`\n]+`(?:\s*,\s*`[^`\n]+`){1,15}", token):
        return
    try:
        values = [literal(s) for s in re.findall(r"`([^`]+)`", token)]
        source = _typed_input(view.first)
        if not isinstance(source, str) or not all(type(v) is str for v in values):
            return

        def words(s):
            return tuple(re.split(r"[\s._-]+", s.strip()))

        if any(
            isinstance(e.expr, ast.Call)
            and e.expr.args
            and isinstance(value := _typed_input(e.expr.args[0]), str)
            and words(value) == words(source)
            for e in view.other
        ):
            return
        inputs = {
            words(v)
            for e in view.related
            if isinstance(e.expr, ast.Call)
            and e.expr.args
            and isinstance(v := _typed_input(e.expr.args[0]), str)
        }
        answers = [words(s) for s in values]
        if (
            len(set(answers)) != len(answers)
            or not set(answers) <= inputs
            or words(source) not in answers
        ):
            return
        yield Link(span, ok(values[answers.index(words(source))]), "words")
    except ValueError:
        return


def _terminal(view, span):
    """Follow a displayed method only when its literal arguments are visible."""
    if not re.search(
        r"(?i)\b(?:round[ -]?trip(?:ped)? (?:sql|text)|(?:expected|rendered|generated) sql)\b",
        span.content,
    ):
        return
    values = re.findall(
        r"`([^`\n]{1,500})`", re.split(r",\s+(?:matching|like|as|since)\b", span.content, flags=re.I)[0]
    )
    values = [s for s in values if re.match(r"^[A-Za-z]+\s+\S", s)]
    for item in view.outlets:
        expr = item.expr
        if not (
            item.printed
            and isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Attribute)
            and expr.func.attr == "sql"
            and view.matches(expr.func.value)
            and len(values) == item.count
            and len(set(values)) == item.count
        ):
            continue
        try:
            args, kwargs = expressions._arguments(expr, {})
            source = _typed_input(view.first)
        except ValueError:
            continue
        if (
            args
            or set(kwargs) - {"dialect"}
            or not isinstance(source, str)
            or not all(type(x) is str for x in kwargs.values())
        ):
            continue
        # Preserve both position AND a distinct input identifier. An order
        # mismatch or different dialect is a reason to abstain.
        words = source.split()
        target = values[item.position or 0]
        if (
            len(words) < 2
            or words[0] != target.split()[0]
            or words[-1] != target.split()[-1]
            or sum(s.split()[-1] == words[-1] for s in values) != 1
        ):
            continue
        yield Link(span, ok(target), "method", "sql", kwargs)


def _exception_or_result(span, view):
    value = span.content
    if uncertain(value):
        return
    if m := re.fullmatch(r"(.+?)(?:,\s+(?:not|rather than)|\s+instead of)\s+(.+)", value, flags=re.I):
        try:
            chosen = requested(m[1])
            denied = requested(m[2])
        except ValueError:
            return
        if not contract.matches(chosen, denied):
            yield Link(span, chosen, "correction")
        return
    try:
        expected = requested(value)
    except ValueError:
        return
    if re.search(r"\b(?:raise|throw)\b", span.language, re.I) and expected["status"] != "exception":
        return
    if expected["status"] == "exception" and not (
        re.search(
            r"\b(?:rais\w*|thro\w*|exception|error|expect(?:ed)?)\b", span.language + " " + value, re.I
        )
        or re.fullmatch(r"`?[A-Z]\w*(?:Error|Exception)`?\.?", value)
    ):
        return
    method = "empty" if re.match(r"(?i)^(?:an? )?empty\b", value) else "statement"
    yield Link(span, expected, method)


def _comments(view, doc):
    for item in view.exact:
        if item.position is not None:
            continue
        # An adjacent block of labelled comments belongs to the preceding
        # operation only if there is no intervening code or blank line.
        if view.single:
            for n in range(item.end + 1, min(item.end + 5, item.stop + 1)):
                after = doc.lines[n - 1].strip()
                if not after.startswith("#"):
                    break
                if hit := cue(after):
                    span = Span(n, n, hit[0], n, "comment", hit[1])
                    if item.printed and _PRINTABLE.fullmatch(hit[0]):
                        yield from _render(doc, span)
                    else:
                        yield from _exception_or_result(span, view)
        lines = doc.lines[item.line - 1 : item.end]
        if not lines or "#" not in lines[-1]:
            continue
        try:
            pieces = list(tokenize.generate_tokens(io.StringIO("\n".join(lines)).readline))
        except (SyntaxError, tokenize.TokenError):
            continue
        for piece in pieces:
            if piece.type != tokenize.COMMENT or piece.start[0] != len(lines):
                continue
            comment = piece.string.lstrip("# ").strip()
            if not (hit := cue(comment)):
                continue
            span = Span(item.end, item.end, hit[0], item.line, "comment", hit[1])
            if item.printed and _PRINTABLE.fullmatch(hit[0]):
                yield from _render(doc, span)
            else:
                yield from _exception_or_result(span, view)


def _common_empty(view, doc, span):
    """Recognize two explicit variants of an identical empty input."""
    if not view.other or view.outlets or view.mixed or not isinstance(view.wanted, ast.Call):
        return False
    if path(view.wanted.func) != "list" or not re.search(r"\bempty input\b", span.content, re.I):
        return False
    if not re.search(
        r"(?i)\b(?:same (?:happens|result|issue)|in both cases|for both)\b", "\n".join(doc.lines)
    ):
        return False
    for item in view.related:
        expr = item.expr
        if not (
            isinstance(expr, ast.Call)
            and path(expr.func) == "list"
            and len(expr.args) == 1
            and isinstance(inner := expr.args[0], ast.Call)
            and len(inner.args) == 1
            and not expr.keywords
        ):
            return False
        try:
            if _typed_input(inner.args[0]) != [] or any(
                _typed_input(k.value) != [] for k in inner.keywords
            ):
                return False
        except ValueError:
            return False
    return True


def _positive_parse(view, span):
    if not view.exact or not isinstance(view.wanted, ast.Call) or view.outlets or view.mixed:
        return
    if not path(view.wanted.func).split(".")[-1].startswith(("parse", "decode", "load")):
        return
    phrase = span.content
    if (
        re.match(
            r"(?i)^(?:all (?:of them|(?:these |the )?(?:inputs|examples|queries|statements))|both(?: of them)?) "
            r"(?:(?:should|must) )?parse(?: successfully| correctly)?(?:[.!]|,\s+for example\b|$)",
            phrase,
        )
        and not uncertain(phrase)
        and not re.search(r"(?i)\b(?:none|null|except|unless|but)\b", re.sub(r"`[^`]+`", "", phrase))
    ):
        yield Link(span, ok(True), "parse", "non_none")


def _scoped_prose(view, doc):
    """Only associate a result with its own call or single-assignment name."""
    direct = {e.line for e in view.exact}
    aliases = {e.assigned for e in view.exact if e.assigned}
    for n, line in enumerate(doc.lines, 1):
        if n in doc.fenced or "`" not in line or uncertain(line) or line.lstrip().startswith(">"):
            continue
        for match in re.finditer(
            r"`([^`\n]{1,1600})`\s+((?:should|must|is expected to|ought to)\s+(?:be|give|return|yield|raise|produce)\b.*)",
            line,
            flags=re.I,
        ):
            field, clause = match.groups()
            prefix = line[: match.start()]
            if re.search(
                r"(?i)\b(?:if|unless|when|except|might|assuming|used to|formerly|old|instead|example)\b",
                prefix,
            ):
                continue
            if field not in aliases:
                if n not in direct:
                    continue
                try:
                    if not view.matches(ast.parse(field.strip(), mode="eval").body):
                        continue
                except (SyntaxError, ValueError):
                    continue
            elif not view.single:
                continue
            if hit := cue(clause):
                yield from _exception_or_result(Span(n, n, hit[0], n, "sentence", hit[1]), view)


def links(view: View, doc: Document):
    if not view.exact and not view.outlets or not view.related:
        return
    yield from _comments(view, doc)
    yield from _transcript(view, doc)
    yield from _scoped_prose(view, doc)
    competing = any(item.line in doc.fenced for item in view.foreign)
    single = (view.single or _repr_only(view)) and not competing
    for span in doc.expected:
        if span.style == "fence":
            if single:
                yield from _block(view, doc, span)
            continue
        yield from _arrow(view, span)
        yield from _terminal(view, span)
        yield from _token_sequence(view, span)
        if not cue(span.content) and single and not uncertain(span.content):
            yield from _exception_or_result(span, view)
    for span in doc.statements:
        if len(span.content) > 5000 or _CONTEXT.search(span.language):
            continue
        yield from _positive_parse(view, span)
        if single or _common_empty(view, doc, span):
            yield from _exception_or_result(span, view)
