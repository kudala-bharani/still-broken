"""Parse workbench and CLI inputs with the same strict JSON rules."""

from __future__ import annotations

import json
import math


def _object(items: list[tuple]) -> dict:
    data = dict(items)
    if len(data) != len(items):
        raise ValueError("Duplicate JSON fields.")
    return data


def _number(token: str) -> float:
    number = float(token)
    if not math.isfinite(number):
        raise ValueError("Expected finite numbers.")
    return number


def read_object(text: str) -> dict:
    value = json.loads(text, object_pairs_hook=_object, parse_float=_number, parse_constant=_number)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")
    return value
