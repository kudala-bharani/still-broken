"""Report evidence for a proposed call. Matching a literal is necessary, never sufficient."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

from .contract import call_text, decode, matches, validate_expected

PARSER = Path(__file__).with_name("expressions.py")
DESIRED = re.compile(
    r"\b(?:expected|expect|expecting|should|ought|intended|desired|want(?:ed)?|instead of|assert|correct(?:ly)?)\b",
    re.I,
)
NEGATED = re.compile(
    r"\b(?:not expected|should(?:n't| not)|don't expect|did not expect|unexpected|incorrectly|actually|actual(?: result| output)?)\b",
    re.I,
)
PRIVATE = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
    r"|\b(?:AKIA[A-Z0-9]{16}|gh[pousr]_\w{30,}|github_pat_\w{35,}|sk-[\w-]{27,})\b"
    r"""|(?i:\b(?:password|api_key|secret_key|access_token|private_key|client_secret|authorization)\s*[:=]\s*["']?(?:bearer\s+)?[A-Za-z0-9._/+~=-]{8,})"""
)


def report_examples(text, catalog):
    try:
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(PARSER)],
            input=text.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=3,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return [], False
    candidates = {}
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for raw in proc.stdout.splitlines():
        row = json.loads(raw)
        try:
            spec = catalog.from_call(row["call"])
            validate_expected(row["expected"])
            text_call = call_text(spec)
            quote = "\n".join(lines[row["line"] - 1 : row["end"]])[:1200]
        except (ValueError, RecursionError, OverflowError, TypeError):
            continue
        plan = {
            "spec": spec,
            "expected": row["expected"],
            "origin": "literal",
            "evidence": quote,
            "line": row["line"],
            "basis": quote if row["expected"] else "",
        }
        key = (text_call, json.dumps(row["expected"], sort_keys=True))
        candidates.setdefault(key, plan)
    ordered = sorted(
        candidates.values(),
        key=lambda row: (row["expected"] is None, not bool(row["spec"].get("method")), row["line"]),
    )
    # Prefer an assertion about an assigned result to its bare assignment.
    asserted = {catalog.operation(row["spec"]) for row in ordered if row["expected"] is not None}
    receivers = {
        catalog.operation(
            {k: v for k, v in row["spec"].items() if not k.startswith("method") and k != "observe"}
        )
        for row in ordered
        if row["spec"].get("method")
    }
    keep = [
        row
        for row in ordered
        if row["expected"] is not None
        or row["spec"].get("observe")
        or catalog.operation(row["spec"]) not in asserted | receivers
    ]
    return keep[:10], True


def _values(item):
    if type(item) in (list, tuple, dict) and item:
        for k in item:
            yield from _values(k)
            if type(item) is dict:
                yield from _values(item[k])
    else:
        yield item


def _contains(value, text):
    if type(value) is bytes:
        return repr(value) in text
    if type(value) is str:
        representation = repr(value)
        serialized = json.dumps(value, ensure_ascii=False)
        if not value or not value.strip():
            return (
                representation in text or serialized in text or not value and "empty string" in text.lower()
            )
        escaped = serialized[1:-1]
        options = {value, escaped, representation[1:-1]}
        for fragment in options:
            if fragment not in text:
                continue
            if fragment[0].isalnum() and fragment[-1].isalnum():
                if not re.search(r"(?<!\w)" + re.escape(fragment) + r"(?!\w)", text):
                    continue
            return True
        return False
    if type(value) in (int, float) and type(value) is not bool:
        return bool(re.search(r"(?<![\w.-])" + re.escape(repr(value)) + r"(?!\w|\.\d)", text))
    if type(value) in (tuple, list, dict):
        return repr(value) in text or "empty " + type(value).__name__ in text.lower()
    options = ("none", "null") if value is None else (repr(value).lower(),)
    return any(re.search(r"\b" + key + r"\b", text.lower()) for key in options)


def _inputs(spec):
    for prefix in ("", "method_"):
        for value in [*spec.get(prefix + "args", []), *spec.get(prefix + "kwargs", {}).values()]:
            yield from _values(decode(value))


def grounded(spec, quote, text):
    if not isinstance(quote, str) or not 1 <= len(quote.strip()) <= 600 or quote not in text:
        raise ValueError("Quote one exact passage from the report, up to 600 characters.")
    values = list(_inputs(spec))
    if values:
        if len(values) > 128 or not all(_contains(v, text) for v in values):
            raise ValueError("Every input value must appear in the report. Ask for missing inputs.")
        if not any(_contains(v, quote) for v in values):
            raise ValueError("Quote the passage containing the input.")
    elif spec.get("method", spec["function"]) + "(" not in quote:
        raise ValueError("A call without explicit inputs must be shown in the report.")
    return text.count("\n", 0, text.index(quote)) + 1


def explicit_expectation(item, quote, text):
    validate_expected(item, optional=False)
    if type(quote) is not str or not 1 <= len(quote.strip()) <= 600 or quote not in text:
        raise ValueError("Quote the requested result exactly or omit the expectation.")
    cue = DESIRED.search(quote)
    if not cue or NEGATED.search(quote):
        raise ValueError("Quote a positive statement of the expected result, or omit it.")
    values = list(_values(decode(item["value"]))) if item["status"] == "ok" else [item["exception"]]
    region = quote[cue.end() :]
    if len(values) > 128 or not all(_contains(v, region) for v in values):
        raise ValueError("The expectation must follow an explicit cue in the quoted text.")


def parse_call(source, catalog):
    return catalog.from_call(_parse(source, "--call"))


def parse_literal(source):
    return _parse(source, "--literal")


def _parse(source, mode):
    """Only a single expression can be converted to the runner's literal grammar."""
    if type(source) is not str or not 1 <= len(source) <= 32000:
        raise ValueError("Enter one Python call with literal arguments.")
    try:
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(PARSER), mode],
            input=source.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=3,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"},
            check=True,
        )
        call = json.loads(proc.stdout)
    except (ValueError, OSError, subprocess.SubprocessError, RecursionError):
        message = (
            "Use one Python literal, e.g. 3, True or 'text'."
            if mode == "--literal"
            else "Use one Python call with literal arguments and no variables."
        )
        raise ValueError(message) from None
    return call


def anchor(spec, line, text):
    # Output numbers often occur in prose even when no input was provided.
    # Mask directly labeled outcomes without changing line numbering.
    inputs = OUTCOME.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text)
    inputs = ACTUAL.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), inputs)
    searchable = inputs.split("\n")
    lines = text.split("\n")
    if type(line) is int and 0 < line <= len(lines):
        indices = [line - 1]
    else:
        indices = []
    indices.extend(range(len(lines)))
    values = list(_inputs(spec))
    if len(values) > 128 or not all(_contains(v, inputs) for v in values):
        raise ValueError("Every input value must appear in the report. Ask for missing inputs.")
    # Prefer the line supplied by the model, then the actual occurrence.
    # A model-supplied line number or quotation is never considered evidence by itself.
    if values:
        candidates = sorted(values, key=lambda v: len(repr(v)), reverse=True)
        first = candidates[0]
        for i in indices:
            if _contains(first, searchable[i]):
                content = lines[i]
                if len(content) > 600:
                    pos = max(0, content.find(str(first)) - 140)
                    content = content[pos : pos + 600]
                try:
                    grounded(spec, content, text)
                except ValueError:
                    continue
                return i + 1, content
        # Multiline inputs, e.g. a compact Markdown document.
        if type(first) is str and 1 <= len(first) <= 600 and first in text:
            return grounded(spec, first, text), first
    else:
        for i in indices:
            needle = spec.get("method", spec["function"]) + "("
            if needle in lines[i]:
                pos = max(0, lines[i].index(needle) - 140)
                return i + 1, lines[i][pos : pos + 600]
    raise ValueError("Use an exact input from the issue.")


# Only short explicit output descriptions can be attached automatically.
# In particular, "got 7, expected something else" is not an oracle.
def _outcome_pattern(cue):
    return re.compile(
        rf"""(?ix)\b(?P<cue>{cue})\b"""
        r"""(?:\s{1,32}(?:it|the|this|to|be|an?|is|output|value|return|result|raise|raises|get|equal)){0,5}"""
        r"""\s{0,32}[:=]?\s{0,32}`?(?P<literal>"[^"\n\\]{0,250}"|'[^'\n\\]{0,250}'|[A-Za-z]\w*Error\b|"""
        r"""True\b|False\b|None\b|null\b|-?\d+(?:\.\d+)?(?!\w|\.\d|[/-]\d))`?""",
    )


OUTCOME = _outcome_pattern(r"expect(?:ed|ing)?|should|desired|intended|want(?:ed)?|instead\ of")
ACTUAL = _outcome_pattern(r"I\s+get|got|observed|actual|returned|received|gives\s+me")


def prose_expected(text):
    matches = []
    for match in OUTCOME.finditer(text):
        prefix = text[max(0, match.start() - 40) : match.start()].lower()
        if re.match(r"(?:`?\s*(?:or\b|and\b|[+*/=<>]|-\s*\d|[:.,]\d|%))", text[match.end() :], re.I):
            continue
        if match["cue"].lower() == "instead of" and DESIRED.search(prefix):
            continue
        if re.search(r"\b(?:not|never|don't|didn't|doesn't|wouldn't|can't|isn't)\s*$", prefix):
            continue
        value = match["literal"]
        if value.startswith(('"', "'")):
            item = {"status": "ok", "value": value[1:-1]}
        elif value.endswith("Error"):
            if "rais" not in match[0].lower():
                continue
            item = {"status": "exception", "exception": value}
        else:
            try:
                result = json.loads(value.lower().replace("none", "null"))
            except ValueError:
                continue
            item = {"status": "ok", "value": result}
        try:
            explicit_expectation(item, match[0], text)
        except ValueError:
            continue
        matches.append((item, match[0]))
    return matches[0] if len(matches) == 1 else (None, "")


def support_expectation(item, text):
    validate_expected(item, optional=False)
    known, basis = prose_expected(text)
    if known is not None:
        if matches(known, item):
            return basis
        raise ValueError("The proposed expectation differs from the reported value.")
    if item["status"] == "ok" and type(item["value"]) in (dict, list):
        variants = [
            repr(decode(item["value"])),
            json.dumps(item["value"]),
            json.dumps(item["value"], separators=(",", ":")),
        ]
        for cue in re.finditer(
            r"(?i)\b(?:expected|should return|desired output)\b(?: output| result)?\s{0,32}[:=]?\s{0,32}`?",
            text,
        ):
            if re.search(r"(?i)\b(?:not|never)\s*$", text[max(0, cue.start() - 18) : cue.start()]):
                continue
            for value in variants:
                if len(value) <= 450 and text.startswith(value, cue.end()):
                    return cue[0] + value
    raise ValueError("The result lacks explicit support.")
