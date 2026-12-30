"""Associate a requested value with one complete example, never with a nearby name alone.

The syntax worker uses this module on a bounded report. Each candidate cites a
call and an independent output span. Compare Python syntax before qualification
so two invocations of the same method cannot swap arguments or keyword order.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import re

from . import contract, report_inputs, semantic_evidence
from .report_blocks import Span, literal
from .report_examples import _Expand, path

_PROMPT = re.compile(r"^\s*(?:>>> |In(?: \[\d+\])?: )")
_WANT = re.compile(
    r"(?i)^(?:(?:the )?(?:expected|correct|desired|intended)(?: (?:return values?|outputs?|behaviou?r|results?|values?))?"
    r"|I (?:would )?expect (?:getting |to (?:see|get) )?the following (?:output|result))$"
)
_GOT = re.compile(
    r"(?i)^(?:actual|observed|current|incorrect|wrong|broken)(?: (?:return values?|outputs?|behaviou?r|results?|values?))?$"
)
_PAIR = re.compile(r"^\s*(?:[-*]\s+)?`([^`\n]{3,1800})`\s*(==|->|→|=>)\s*(.{1,1500})$")
_ANSWER = re.compile(
    r"(?i)^(?:(?:incorrect|wrong)[,.]\s*)?(?:expected(?: output| value| result)?|should (?:be|return)|must return)"
    r"(?:\s*:\s*|\s+)(.{1,1500})$"
)
_MARKUP = re.compile(r"^\s*[-=*_]{3,}\s*$|^\s*(?:```|~~~)\w*\s*$")
_INCOMPLETE = re.compile(r"(?i)\.\.\.|…|<snip>|<omitted>|(?:^|\n)\s*(?:Traceback|>>> |In \[\d+\]:)")
_AMBIGUOUS = re.compile(
    r"(?i)\b(?:possibly|maybe|perhaps|or instead|alternatively|unclear|hypothetically|could be|either|"
    r"if|when|only if|unless|except|another example|currently|would prefer|not sure|not a requirement)\b"
)


@dataclass(frozen=True)
class Example:
    line: int
    end: int
    call: str
    presentation: str


_SHOW = re.compile(
    r"(?i)^(?:here(?:['’]s| is) )?(?:the )?(?:expected|desired|intended|required)"
    r" (?:stdout|terminal (?:line|output)|visible text|display|printout|console output|preview)"
    r"(?:, including (?:both )?(?:single |double )?quotes,)?(?: is)?[.:]?$"
)
_TRANSCRIPT = re.compile(
    r"(?i)^(?:this is )?(?:the )?(?:transcript (?:I|we) (?:need|expect)|"
    r"(?:expected|desired|intended|correct) (?:transcript|session))[.:]?$"
)
_INDIFFERENT = re.compile(
    r"(?i)(?:either (?:line ending|newline)(?: convention)? is (?:fine|ok|acceptable)"
    r"|(?:a )?(?:trailing|final) newline (?:is (?:fine|ok|optional)(?: either way)?|does not matter))\b"
)


def _heading(line):
    text = line.strip().strip("#*[]_: \t")
    tail = re.split(r"[.!]\s+", text)[-1]
    if _WANT.fullmatch(text) or _TRANSCRIPT.fullmatch(tail) or _SHOW.fullmatch(tail):
        return "wanted"
    if _GOT.fullmatch(text):
        return "actual"
    return ""


def _before(doc, n):
    for label in range(n - 1, max(n - 7, 0), -1):
        s = doc.lines[label - 1]
        if not s.strip() or _MARKUP.fullmatch(s):
            continue
        if _heading(s) == "wanted":
            return label
        break


def _data(text):
    try:
        return {"status": "ok", "value": literal(text)}
    except (ValueError, SyntaxError, RecursionError, OverflowError):
        return None


def _packet(example, span, method, expected, *, strong=False):
    return {
        "call": example.call,
        "line": example.line,
        "end": example.end,
        "line_out": span.line,
        "end_out": span.end,
        "label": span.label,
        "method": method,
        "expected": expected,
        "strong": strong,
    }


def _root(expr):
    """Accept at most one library call, possibly followed by a method and an observation."""
    found = [
        node
        for node in ast.walk(expr)
        if isinstance(node, ast.Call)
        and path(node.func)
        and path(node.func) not in report_inputs._FORMATTERS
    ]
    return found[0] if len(found) == 1 else None


class Examples:
    def __init__(self, doc, inputs, hint):
        self.doc = doc
        self.hint = hint
        self.rows = []
        self.anchor = None
        self.prefix = ""
        # Repeating an example in a different code fence often omits the
        # import. Match the constructor or function, not just the last method.
        if hint:
            expr = ast.parse(hint["call"], mode="eval").body
            self.anchor = _root(expr)
            self.prefix = path(self.anchor.func) if self.anchor else ""
            if not any(
                name == self.prefix or name.startswith(self.prefix + ".") for name in hint["names"]
            ):
                self.prefix = ""
        self.short = self.prefix.split(".")[-1]
        self.shadowed = self._shadows(inputs) if self.prefix else False
        for hit in inputs:
            item = hit.item
            if (
                item.assigned
                or item.position is not None
                or item.line != item.end
                or len(hit.call) > 4096
            ):
                continue
            if hit.presentation not in ("return", "print", "repr"):
                continue
            call = self._qualify(hit.value)
            if call:
                self.rows.append(Example(item.line, item.end, call, hit.presentation))

    def _shadows(self, inputs):
        for v in inputs:
            node = _root(v.value)
            name = path(node.func) if node else ""
            if "." in name and name.rsplit(".", 1)[1] == self.short and name != self.prefix:
                if not any(n == name or n.startswith(name + ".") for n in self.hint["names"]):
                    return True
        bound = re.compile(r"(?:^|\s)(?:class\s+|def\s+)?" + re.escape(self.short) + r"\s*=(?!=)")
        for line in self.doc.lines:
            if bound.search(line) or re.search(
                r"\b(?:class|def)\s+" + re.escape(self.short) + r"\b", line
            ):
                return True
            if m := re.search(r"\bfrom\s+([\w.]+)\s+import\s+(\w+)(?:\s+as\s+(\w+))?", line):
                if (m[3] or m[2]) == self.short:
                    root = m[1] + "." + m[2]
                    if not any(p == root or p.startswith(root + ".") for p in self.hint["names"]):
                        return True
        return False

    def _qualify(self, expr):
        root = _root(expr)
        if not root:
            return
        name = path(root.func)
        if name == self.short and "." in self.prefix and not self.shadowed:
            # Reparse the spelling to avoid mutating a shared assignment tree.
            expr = ast.parse(ast.unparse(expr), mode="eval").body
            _root(expr).func = self.anchor.func
        return ast.unparse(expr)

    def equations(self):
        """Read parallel expected/current examples without promoting prose numbers."""
        wanted = {}
        current = {}
        section = None
        label = 0
        for n, line in enumerate(self.doc.lines, 1):
            if n in self.doc.fenced or line.lstrip().startswith(">"):
                continue
            if heading := _heading(line):
                section = heading
                label = n
                continue
            if line.startswith("#") or n - label > 24:
                section = None
            if not section or not (m := _PAIR.fullmatch(line)):
                continue
            if section == "wanted" and m[2] != "==":
                continue
            try:
                expr = ast.parse(m[1].strip(), mode="eval").body
            except (ValueError, SyntaxError):
                continue
            if not report_inputs._pure(expr) or not (call := self._qualify(expr)):
                continue
            data = _data(m[3])
            if not data:
                continue
            if section == "wanted":
                row = _packet(
                    Example(n, n, call, "return"), Span(n, n, m[3], label, "example"), "equality", data
                )
                if call in wanted and contract.wire(wanted[call]["expected"]) != contract.wire(data):
                    return
                wanted[call] = row
            else:
                if call in current and contract.wire(current[call]) != contract.wire(data):
                    return
                current[call] = data
        for call, row in wanted.items():
            if call in current:
                if contract.matches(row["expected"], current[call]):
                    continue
                row["strong"] = True
                yield row

    def transcripts(self):
        for item in self.rows:
            if item.presentation == "print" or not _PROMPT.match(self.doc.lines[item.line - 1]):
                continue
            label = _before(self.doc, item.line)
            after = next(
                (
                    n
                    for n in (item.end + 1, item.end + 2)
                    if n <= len(self.doc.lines) and self.doc.lines[n - 1].strip()
                ),
                None,
            )
            if not label or not after:
                continue
            text = re.sub(r"^\s*Out\[\d+\]:\s*", "", self.doc.lines[after - 1])
            if _INCOMPLETE.search(text) or not (data := _data(text)):
                continue
            if after < len(self.doc.lines):
                nxt = self.doc.lines[after]
                if nxt.strip() and not (_MARKUP.match(nxt) or _PROMPT.match(nxt) or _heading(nxt)):
                    continue
            yield _packet(
                item, Span(after, after, text, label, "transcript"), "transcript", data, strong=True
            )

    def comments(self):
        """A correction may be in a comment beside the sample or just after its output."""
        for item in self.rows:
            line = self.doc.lines[item.line - 1]
            if item.line not in self.doc.fenced and not _PROMPT.match(line):
                continue
            comment = semantic_evidence._py_comment(_PROMPT.sub("", line))
            texts = [(item.line, comment)] if comment else []
            observed = None
            for n in range(item.line + 1, min(item.line + 3, len(self.doc.lines) + 1)):
                s = self.doc.lines[n - 1].strip()
                if s.startswith("#") and n in self.doc.fenced and not _heading(s):
                    texts.append((n, s[1:].strip()))
                elif n == item.line + 1 and _PROMPT.match(line) and (value := _data(s)):
                    observed = value
                else:
                    break
            for n, text in texts:
                if not text or len(text) > 1600:
                    continue
                actual = observed
                m = _ANSWER.fullmatch(text)
                if (
                    not m
                    and (pieces := re.split(r"(?i),\s*(?=expected\b)", text, maxsplit=1))
                    and len(pieces) == 2
                ):
                    actual = _data(pieces[0])
                    if actual:
                        m = _ANSWER.fullmatch(pieces[1])
                if not m:
                    continue
                token = m[1].strip()
                data = _data(token)
                if not data and item.presentation == "print" and ":" in text:
                    if not token.isalpha() or len(token) > 200 or token.isascii():
                        continue
                    data = {"status": "ok", "value": token}
                if not data or _INCOMPLETE.search(token) or actual and contract.matches(data, actual):
                    continue
                if item.presentation == "print":
                    if type(data["value"]) is not str or not data["value"] or "\n" in data["value"]:
                        continue
                    method = "printed"
                else:
                    method = "annotation"
                yield _packet(item, Span(n, n, token, n, "comment"), method, data, strong=bool(actual))

    def displayed_block(self):
        """Preserve leading and interior blank lines of separately displayed output."""
        if len(self.rows) != 1 or self.rows[0].presentation != "print":
            return
        item = self.rows[0]
        if semantic_evidence._NEWLINE.search(_INDIFFERENT.sub("", "\n".join(self.doc.lines))):
            return
        for n, line in enumerate(self.doc.lines, 1):
            if n <= item.end or n in self.doc.fenced:
                continue
            if m := re.fullmatch(
                r"(?i)\s*((?:the )?(?:expected|desired|intended|required) (?:visible text|stdout|display|terminal line))\s*:\s*`([^`\n]{1,512})`\s*",
                line,
            ):
                if _INCOMPLETE.search(m[2]) or "\\" in m[2] or m[2] != m[2].strip():
                    continue
                yield _packet(
                    item, Span(n, n, m[2], n, "inline"), "visible", {"status": "ok", "value": [m[2]]}
                )
        for start, stop, lang in self.doc.blocks:
            if (
                start <= item.end
                or lang not in ("", "text", "txt", "plaintext", "output")
                or stop > len(self.doc.lines)
            ):
                continue
            label = _before(self.doc, start)
            raw = "\n".join(self.doc.lines[start : stop - 1])
            if not label or not raw.strip() or _INCOMPLETE.search(raw) or len(raw) > 4096:
                continue
            if any(
                s.lstrip().startswith((">>>", "print(", "# expected", "--- ")) for s in raw.splitlines()
            ):
                continue
            caption = re.split(r"[.!]\s+", self.doc.lines[label - 1].strip().strip("#*[]_: \t"))[-1]
            if (
                not _SHOW.fullmatch(caption)
                and not raw.startswith("\n")
                and raw.splitlines() == raw.split("\n")
            ):
                continue
            data = {"status": "ok", "value": raw.splitlines()}
            yield _packet(item, Span(start + 1, stop - 1, raw, label, "display"), "layout", data)

    def displayed_value(self):
        """Offer a single, explicitly marked line to the model for the selected printed example."""
        if not self.hint or not self.prefix:
            return
        eligible = [
            item for item in self.rows if item.call == self.hint["call"] and item.presentation == "print"
        ]
        if len(eligible) != 1:
            return
        item = eligible[0]
        for n, line in enumerate(self.doc.lines, 1):
            if n <= item.end or n in self.doc.fenced or n - item.end > 24:
                continue
            m = re.fullmatch(
                r"(?i)\s*(?:[-*#]+\s+)?(?:expected|desired)(?: output| result)?\s*:\s*`([^`]{1,800})`(.*)",
                line,
            )
            if (
                not m
                or _AMBIGUOUS.search(m[2])
                or m[2].count("`")
                or re.search(r"(?i)\b(?:for|but|only|instead|other)\b", m[2])
            ):
                continue
            token = m[1]
            if _INCOMPLETE.search(token) or token != token.strip() or _data(token) or len(token) < 4:
                continue
            # Do not transfer the last result across another intervening sample.
            if any(item.line < ex.line < n for ex in self.rows):
                continue
            got = self.doc.lines[item.end].strip()
            if not got.startswith("#") or len(got) < 5:
                continue
            value = got.lstrip("#").strip()
            if (
                value == token
                or value.split()[0] != token.split()[0]
                or value.split()[-1] != token.split()[-1]
            ):
                continue
            yield _packet(
                item, Span(n, n, token, n, "inline"), "printed", {"status": "ok", "value": token}
            )

    def fixtures(self):
        """One literal setup block, a referenced operation and a typed result block."""
        if self.rows:
            return
        for (start, stop, lang), (out, close, kind) in zip(self.doc.blocks, self.doc.blocks[1:]):
            if lang not in ("python", "python3", "py", "") or kind not in ("python", "py", "python3", ""):
                continue
            gap = [
                (n, self.doc.lines[n - 1]) for n in range(stop + 1, out) if self.doc.lines[n - 1].strip()
            ]
            if out - stop > 6 or len(gap) != 1 or close > len(self.doc.lines) or stop - start > 72:
                continue
            n, lead = gap[0]
            match = re.fullmatch(
                r"(?i)\s*(?:I (?:would )?expect|expected result (?:for|of))\s+`([^`]{3,320})`\s+(?:(?:to |should )(?:return|produce|give|yield)|is|:)(.*)",
                lead,
            )
            if (
                not match
                or not match[2].rstrip().endswith(":")
                or _AMBIGUOUS.search(lead)
                or re.search(
                    r"(?i)\b(?:not|different|instead|other|previous|except|old|error|raise)\b", lead
                )
            ):
                continue
            data = _data("\n".join(self.doc.lines[out : close - 1]))
            if not data:
                continue
            try:
                block = ast.parse("\n".join(self.doc.lines[start : stop - 1]))
                invocation = ast.parse(match[1], mode="eval").body
                if not isinstance(invocation, ast.Call) or not 1 <= len(block.body) <= 10:
                    continue
                bindings = {}
                for stmt in block.body:
                    if not (
                        isinstance(stmt, ast.Assign)
                        and len(stmt.targets) == 1
                        and isinstance(stmt.targets[0], ast.Name)
                    ):
                        raise ValueError
                    key = stmt.targets[0].id
                    if key in bindings or key.startswith("_"):
                        raise ValueError
                    literal(ast.unparse(stmt.value))
                    bindings[key] = stmt.value
                used = {
                    node.id
                    for arg in [*invocation.args, *(kw.value for kw in invocation.keywords)]
                    for node in ast.walk(arg)
                    if isinstance(node, ast.Name)
                }
                if used != bindings.keys() or path(invocation.func).split(".")[0] in bindings:
                    continue
                expanded = _Expand(bindings).visit(invocation)
                if not report_inputs._pure(expanded) or not (call := self._qualify(expanded)):
                    continue
            except (SyntaxError, ValueError):
                continue
            yield _packet(
                Example(start + 1, n, call, "return"),
                Span(out + 1, close - 1, "", n, "fixture"),
                "fixture",
                data,
            )

    def container_types(self):
        """A paired transcript differs only in item container type and one optional argument."""
        prose = " ".join(line for n, line in enumerate(self.doc.lines, 1) if n not in self.doc.fenced)
        if not re.search(r"(?i)\b(?:type|consistency|inconsistent|container)\b", prose):
            return
        if not re.search(
            r"(?i)\b(?:returns?|returned|yields?|yielded|produces?|produced)\s+(?:a\s+)?tuples?\b", prose
        ):
            return
        if re.search(
            r"(?i)\b(?:should|must|expected to)\s+(?:return|yield|produce)\s+(?:a\s+)?lists?\b", prose
        ):
            return
        examples = []
        for row in self.rows:
            if (
                row.presentation != "return"
                or not _PROMPT.match(self.doc.lines[row.line - 1])
                or row.end >= len(self.doc.lines)
            ):
                continue
            expr = ast.parse(row.call, mode="eval").body
            if not (
                isinstance(expr, ast.Call)
                and path(expr.func) == "list"
                and len(expr.args) == 1
                and not expr.keywords
                and isinstance(expr.args[0], ast.Call)
            ):
                continue
            root = expr.args[0]
            data = _data(self.doc.lines[row.end])
            if not data or not root.args or not path(root.func):
                continue
            values = contract.decode(data["value"])
            if (
                type(values) is not list
                or not values
                or not all(type(v) in (tuple, list) for v in values)
            ):
                continue
            examples.append((row, root, data, values))
        for row, root, data, values in examples:
            if (
                not all(type(v) is list for v in values)
                or len(root.keywords) != 1
                or not root.keywords[0].arg
            ):
                continue
            baseline = []
            supports = False
            for other, reference, want, correct in examples:
                if path(reference.func) != path(root.func) or not all(type(v) is tuple for v in correct):
                    continue
                if ast.dump(ast.Tuple(elts=reference.args, ctx=ast.Load())) == ast.dump(
                    ast.Tuple(elts=root.args, ctx=ast.Load())
                ):
                    if not reference.keywords and contract.wire(
                        [list(v) for v in correct]
                    ) == contract.wire(values):
                        baseline.append((other, want))
                elif len(reference.keywords) == 1 and ast.dump(reference.keywords[0]) == ast.dump(
                    root.keywords[0]
                ):
                    supports = True
            if len(baseline) == 1 and supports:
                reference, want = baseline[0]
                yield _packet(
                    row,
                    Span(reference.end + 1, reference.end + 1, "", reference.line, "reference"),
                    "item_type",
                    want,
                )
