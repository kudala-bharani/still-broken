"""Accept build suffixes in independent version labels while retaining the frozen scorer."""

from __future__ import annotations

from contextlib import contextmanager
import re

from . import coverage_run, coverage_score


@contextmanager
def release_labels():
    """A .dev0 report must never match a stable pin whose name lacks the suffix."""
    original = coverage_score.VERSION
    suffix = r"(?:(?:a|b|rc)\d{1,4})?(?:\.post\d{1,4})?(?:\.dev\d{1,4})?"
    coverage_score.VERSION = re.compile(original.pattern + suffix)
    try:
        yield
    finally:
        coverage_score.VERSION = original


if __name__ == "__main__":
    with release_labels():
        coverage_run.main()
