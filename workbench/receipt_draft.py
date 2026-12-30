"""Extract editable input from an untrusted receipt. This never verifies a run."""

from __future__ import annotations

import re

from stillbroken.json_input import read_object

from . import checks, check_privacy, contract, experiment, observations

MAX_BYTES = 256 * 1024
ERROR = "Could not copy this check. Use a complete receipt and a call supported by this checkout."
_FIELDS = {"schema", "spec", "expected", "verdict", "snapshots", "test_sha256"}
_SIDE = {"digest", "outcome", "stable", "runs", "test", "backend"}
_EXPLORATORY = "still-broken.exploratory/1"


def _require(ok):
    if not ok:
        raise ValueError(ERROR)


def _content(value, fields):
    _require(type(value) is dict and set(value) == fields | {"sha256"})
    data = {key: item for key, item in value.items() if key != "sha256"}
    # A checksum detects accidental edits. Any author can compute one.
    _require(contract.fingerprint(data) == value["sha256"])
    return data


def _extract(raw, catalog):
    _require(type(raw) is str and 0 < len(raw) <= MAX_BYTES and len(raw.encode()) <= MAX_BYTES)
    value = read_object(raw)
    if value.get("schema") == _EXPLORATORY:
        envelope = _content(value, {"schema", "compatibility", "measurement"})
        _require(type(envelope["compatibility"]) is dict)
        value = envelope["measurement"]
    data = _content(value, _FIELDS)
    rows = data["snapshots"]
    _require(type(rows) is list and 1 <= len(rows) <= 2)
    for side in rows:
        _require(type(side) is dict and set(side) == _SIDE)
        _require(type(side["digest"]) is str and re.fullmatch("[0-9a-f]{64}", side["digest"]))
        check_privacy.outcome(side["outcome"])

    # Previous verdicts, observed outputs, support files and approvals cannot
    # supply an expectation. Rebuild only the explicitly requested operation.
    spec, expected = data["spec"], data["expected"]
    _require(type(spec) is dict)
    _require(data["schema"] == (checks.SCHEMA if "expression" in spec else experiment.SCHEMA))
    contract.validate_expected(expected)
    check_privacy.operation(spec, expected)
    call, _, artifact = observations.describe(spec, catalog, expected)
    if data["test_sha256"] is not None:
        _require(artifact and data["test_sha256"] == artifact["sha256"])
    # Reject ambiguous conversion to text, e.g. a different call grammar.
    canonical = observations.parse_call(check_privacy.text(call), catalog)
    current, _, regenerated = observations.describe(canonical, catalog, expected)
    _require(call == current and artifact == regenerated)
    return current, expected


def extract(raw, catalog):
    try:
        return _extract(raw, catalog)
    except (ValueError, TypeError, AttributeError, OverflowError, RecursionError, LookupError):
        raise ValueError(ERROR) from None
