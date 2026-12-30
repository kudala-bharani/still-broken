"""Apply the report credential filter to checks, including decoded literal data."""

from __future__ import annotations

import re

from . import contract
from .evidence import PRIVATE
from .index import _SECRET

# Canonical Python literals can quote a mapping key or prefix bytes with b.
# Normalize those delimiters only in the string inspected by the detector.
_DELIMITERS = re.compile(r"""(?<=\w)["'](?=\s*[:=])|(?<=[:=])\s*[bB](?=["'])""")
# repr() can put a letter or digit immediately before a token after a control
# character, losing the word boundary both detectors normally rely on.
_ESCAPE = re.compile(r"\\(?:[abfnrtv]|x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})")


def text(value):
    if type(value) is not str:
        return value
    candidate = _ESCAPE.sub(" ", _DELIMITERS.sub("", value))
    # The source scanner also catches punctuation in quoted passwords.
    if PRIVATE.search(candidate) or _SECRET.search(candidate.encode("utf-8", "replace")):
        raise ValueError("Remove credentials and private keys before checking or replaying.")
    return value


def outcome(item):
    contract.validate_expected(item)
    if item is not None:
        text(contract.format_outcome(item))


def operation(spec, expected):
    # Formatting typed inputs catches escapes, adjacent literals and byte strings
    # encoded as hex in receipts. Expression specs must already be canonical.
    if type(spec) is dict and "expression" in spec:
        text(spec["expression"])
    else:
        text(contract.call_text(spec))
    outcome(expected)


def observations(result):
    # Unstable attempts can still be visible in Activity and CLI output.
    for key in ("base", "target"):
        for attempt in (result.get(key) or {}).get("attempts", ()):
            if attempt["status"] in ("ok", "exception"):
                text(contract.format_outcome(attempt))
