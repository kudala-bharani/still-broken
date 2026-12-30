"""Describe missing evidence without filling gaps or quoting private input."""

from __future__ import annotations

import re

_GENERIC = {
    "python-dateutil": (
        "Include the exact parser call and timestamp, or a literal date and calendar operation. Recurrences need a start and a small count or a short end date.",
        "the exact call, literal date or timestamp, parser options and the value or error you saw",
    ),
    "markdown": (
        "Show a small Markdown input in a fenced block and name the built-in extensions. A direct markdown.markdown call also works.",
        "the exact Markdown input in a fenced block, the extension list and the rendered HTML",
    ),
    "click": (
        "Include a small command with its literal options and exact arguments, or a direct Click conversion.",
        "the shortest command definition, the exact arguments, and any prompt answers",
    ),
    "jsonpath-ng": (
        "Include the parser import, the exact path and a small inline document. For a syntax error, show the failing parse call.",
        "the parser import, the exact path, and a small document inline if matching or updating",
    ),
    "pydash": (
        "Include a direct pydash call with literal arguments. An assert can also supply an expected value.",
        "one direct pydash call with the smallest literal inputs, including any keyword arguments",
    ),
}

# A detected signal can guide editing. It does not prove a root cause, the
# absence of another issue, or that providing this material guarantees a run.
_RULES = {
    "python-dateutil": (
        (
            r"\b(?:ZoneInfo|gettz|tzlocal|DST|daylight savings?|time zone database)\b",
            "The runner does not load named time zones from your machine. A fixed offset is only suitable if the same problem remains.",
            "the time zone, local time and offset, plus an independent fixed-offset example if the same problem occurs",
        ),
        (
            r"\b(?:rrule|rrulestr)\b",
            "Include a single rrule or rrulestr with a start and count between 1 and 24, or a short unfiltered time window. Unbounded recurrence searches are skipped.",
            "a direct rrule call with the frequency, starting date, filters and a small occurrence count",
        ),
    ),
    "markdown": (
        (
            r"\b(?:pymdownx|markdown_it|mistune|markdown2|pygments)\b",
            "This runner uses Python-Markdown and its bundled extensions. Isolate the issue without third-party formatters if it still occurs.",
            "a small input that also fails in Python-Markdown with only bundled extensions",
        ),
        (
            r"\b(?:markdownFromFile|convertFile|open)\s*\(",
            "The runner does not read files. Paste the smallest input that fails inside a Markdown code block.",
            "the smallest failing document inline and the exact extension settings",
        ),
    ),
    "click": (
        (
            r"\b(?:shell completion|tab completion|autocomplet\w*|powershell|windows|subprocess)\b",
            "This runner cannot reproduce a shell, an operating system or a second process.",
            "the OS, shell, exact command and output, plus a standalone parsing example if one also fails",
        ),
        (
            r"(?:@(?:click\.)?(?:command|group|option|argument)\(|\bCliRunner\b)",
            "Keep one command and its invocation together. Show literal arguments and prompt answers. Custom callback bodies are never run.",
            "a self-contained command with literal options and the exact invocation, including input and any relevant settings",
        ),
        (
            r"(?m)^[ \t]*(?:\$ |Usage: )",
            "A terminal transcript alone cannot supply the parameter types. Include a small command declaration beside it.",
            "the command and option declarations corresponding to the terminal transcript",
        ),
    ),
    "jsonpath-ng": (
        (
            r"\b(?:jsonpath_rw|jsonpath_rw_ext)\b",
            "This workbench measures jsonpath-ng. Verify the package in the failing import before comparing results.",
            "the exact library, parser import and failing call",
        ),
        (
            r"=~|\b(?:regex|regexp)\b",
            "The local runner skips regular expressions. Only simplify the filter if the same failure remains.",
            "the parser import, a tiny JSON document and, if possible, an equivalent failing path without a regular expression",
        ),
        (
            r"\b(?:open|json\.load)\s*\(|\.(?:zip|gz)\b",
            "Attachments and files stay unopened. Replace the file read with a small inline JSON value that still triggers the problem.",
            "the parser import, path and smallest redacted failing document directly in the report",
        ),
        (
            r"\b(?:parse|find|update|update_or_create)\s*\(",
            "Try a literal path and a small inline document in the same example. Include the exact parser import and any replacement value.",
            "the parser import, literal path, and input document used by the failing call",
        ),
    ),
    "pydash": (
        (
            r"\b(?:lambda|def|class)\s+|\.chain\(",
            "Custom Python is never run. Isolate the first failing step with literal values or a supported shorthand.",
            "the first failing pydash operation in isolation, with the inputs it receives before any later steps",
        ),
        (
            r"\b(?:pydash|_)\.\w+\(",
            "Keep one public function and its arguments together. Replace external data with small literals if the same behavior remains.",
            "the direct call with all input values inline and the return value or exception",
        ),
    ),
}


def guidance(package: str, text: str) -> dict[str, str]:
    if package not in _GENERIC:
        return {"hint": "Choose a package or include its name and the smallest failing call."}
    hint, needs = _GENERIC[package]
    for pattern, help_text, details in _RULES[package]:
        if re.search(pattern, text, re.I):
            hint, needs = help_text, details
            break
    return {
        "hint": hint,
        "request": (
            f"Could you share {needs}? Please include the {package} and Python versions, what you expected "
            "and what happened instead. A small example with private data removed would help me compare releases."
        ),
    }
