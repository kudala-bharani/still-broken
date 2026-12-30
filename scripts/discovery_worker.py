"""Run only inside a fresh isolated worker. Export the outcome, never a traceback."""

from pathlib import Path
import unittest


class _Result(unittest.TestResult):
    """Keep the exception class so an unrelated error can't earn matching credit."""

    def __init__(self):
        super().__init__()
        self.exception = None
        self.passed = 0
        self.seen = []

    def startTest(self, test):
        super().startTest(test)
        self.seen.append(test.id())

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1

    def addError(self, test, err):
        super().addError(test, err)
        self.exception = err[0].__name__

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.exception = err[0].__name__


def discover(filename):
    """Use the default test*.py pattern within a folder containing only the export."""
    loader = unittest.TestLoader()
    root = Path(__file__).parent / "exported_checks"
    suite = loader.discover(str(root))
    if loader.errors or suite.countTestCases() != 1:
        return "discovery failed"
    # Import failures can appear as a single synthetic test. Check the identity too.
    expected = filename.removesuffix(".py") + ".RegressionTest.test_reported_behavior"
    result = _Result()
    suite.run(result)
    if (
        result.seen != [expected]
        or result.testsRun != 1
        or result.skipped
        or result.unexpectedSuccesses
        or result.expectedFailures
    ):
        return "unexpected test"
    if result.passed == 1 and result.wasSuccessful():
        return "pass"
    if not result.passed and len(result.failures) + len(result.errors) == 1 and result.exception:
        status = "failure" if result.failures else "error"
        return status + " " + result.exception
    return "inconclusive"
