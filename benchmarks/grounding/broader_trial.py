"""Separate continuation of the broader sample with the unchanged three-arm runner."""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import patch

from . import general_trial

GROUP = "N"
PRECOMMIT = "efb2ee6e0406cb92e89cb279e67dd539791178b9530151b3ded94c49559ec3dc"
EXTRA = ("docs/broader-replication.md", "benchmarks/grounding/broader_trial.py")


@contextmanager
def continuation():
    # The original M policy and all its results remain independently auditable.
    with patch.multiple(
        general_trial, GROUP=GROUP, PRECOMMIT=PRECOMMIT, SOURCES=(*general_trial.SOURCES, *EXTRA)
    ):
        yield


def audit(folder):
    with continuation():
        return general_trial.audit(folder)


def main(argv=None):
    with continuation():
        general_trial.main(argv)


if __name__ == "__main__":
    main()
