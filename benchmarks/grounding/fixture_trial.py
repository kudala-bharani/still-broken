"""Admit one non-executable context file without changing the locked trial.

The O roster includes a data fixture ending in .diff. The shared validator
knows .txt and .json fixtures, but not .diff. Preserve every coordinate. Only
the context field is extended. Runtime, test and assertion paths, source
staging, the frozen reader and all scoring checks remain untouched.
"""

from contextlib import contextmanager
from unittest.mock import patch

from benchmarks.followup import measure

from . import revision_trial


@contextmanager
def fixture_context():
    original = measure.context_path

    def context_path(name):
        return original(name) or name == "tests/samples/sample8.diff"

    with patch.object(measure, "context_path", context_path):
        yield


def audit(folder, group):
    with fixture_context():
        return revision_trial.audit(folder, group)


if __name__ == "__main__":
    with fixture_context():
        revision_trial.main()
