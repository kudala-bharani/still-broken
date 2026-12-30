"""The only package adapters that the example worker may use."""

from __future__ import annotations

import hashlib
import json

from . import click_cases, jsonpath_cases, pydash_cases

ADAPTERS = {"jsonpath-ng": jsonpath_cases, "pydash": pydash_cases, "click": click_cases}
FORMAT = "still-broken/example-v1"


def encode(value) -> bytes:
    # Mapping order matters for some calls, notably iteration over dictionary values.
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(encode(value)).hexdigest()


def validate(package, spec):
    if type(package) is not str or package not in ADAPTERS:
        raise ValueError("Choose Click, pydash or jsonpath-ng.")
    if type(spec) is not dict or len(encode(spec)) > 4096:
        raise ValueError("Use a small, structured example.")
    adapter = ADAPTERS[package]
    try:
        adapter.validate(spec)
    except (TypeError, IndexError, KeyError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("Invalid example inputs.") from exc
    return adapter
