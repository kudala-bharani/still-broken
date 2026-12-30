"""Offline picker for verified predictions. Only explicit opens read source trees."""

from __future__ import annotations

import os
import re

from . import showcase

_INVALID = (
    ImportError,
    OSError,
    LookupError,
    TypeError,
    ValueError,
    RuntimeError,
    AttributeError,
    OverflowError,
)


def _present(replay, pins):
    """Check for both directories without scanning their contents or trusting them yet."""
    try:
        for revision in (pins.base, pins.merge):
            path = pins.location(replay.CACHE, pins.repo, revision)
            if not replay._directory(path):
                return False
            with os.scandir(path) as children:
                if next(children, None) is None:
                    return False
    except (OSError, ValueError):
        return False
    return True


def options():
    # Keep study dependencies out of the normal launch and bootstrap paths.
    try:
        from scripts import replay_prediction, verified_drafts

        entries = verified_drafts.entries()
        notes = verified_drafts.comparison(entries)
        rows = []
        for key, item in sorted(entries.items()):
            pins = replay_prediction._validate(key, item)
            rows.append(
                {
                    "id": key,
                    "repo": pins.repo,
                    "number": item["number"],
                    "title": notes[key]["title"],
                    "phase": item["phase"],
                    "scope": item["scope"],
                    "available": _present(replay_prediction, pins),
                }
            )
        return rows
    except _INVALID:
        return []


def load(key):
    if type(key) is not str or not (
        match := re.fullmatch(r"(?:v8-([G-J][0-9]{2})|app-([K-O][0-9]{2}))", key)
    ):
        raise ValueError(showcase.UNKNOWN)
    try:
        from scripts import replay_prediction

        # Recheck the catalog, trees, receipt and regenerated tests on every open.
        return replay_prediction.load(match[1] or match[2], fetch=False)
    except _INVALID:
        raise ValueError(showcase.UNAVAILABLE) from None


def assisted_options():
    try:
        from scripts import replay_assisted

        return replay_assisted.options()
    except _INVALID:
        return []


def assisted_case(key):
    if type(key) is not str or not (match := re.fullmatch(r"assisted-(G(?:05|13|14|15|16)|K08)", key)):
        raise ValueError(showcase.UNKNOWN)
    try:
        from scripts import replay_assisted

        return replay_assisted.project_for(match[1])
    except _INVALID:
        raise ValueError(
            "The local reproduction files are missing or changed. The saved results are still available under Evaluation."
        ) from None


def original_options():
    try:
        from scripts import start_report

        return start_report.options()
    except _INVALID:
        return []


def start_case(key):
    if type(key) is not str or not (
        match := re.fullmatch(r"report-([G-O](?:0[1-9]|[12][0-9]|3[0-2]))", key)
    ):
        raise ValueError(showcase.UNKNOWN)
    try:
        from scripts import start_report

        return start_report.project_for(match[1])
    except _INVALID:
        raise ValueError(showcase.UNAVAILABLE) from None
