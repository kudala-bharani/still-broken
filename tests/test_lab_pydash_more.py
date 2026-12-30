"""Precision, bounded retry observations and sampling without random draws."""

from __future__ import annotations

import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from stillbroken.lab import pydash_cases as cases
from stillbroken.lab.contract import encode
from stillbroken.lab.unavailable import Unavailable
from stillbroken.runner._pins import wheel_dir


def integer(value):
    return {"$kind": "integer", "data": str(value)}


def spec(name, args, mode=None, **kwargs):
    row = {"function": name, "args": args, "kwargs": kwargs}
    if mode is not None:
        row["observe"] = mode
    return row


def retry(attempts=2, truthy=False):
    return spec(
        "retry",
        [],
        "attempts",
        attempts=attempts,
        delay=0,
        on_exception={"$fn": "record_attempts", "truthy": truthy},
    )


RETRY = """import pydash as tools
history = []
class Track:
    def __bool__(self):
        return False
    def __call__(self, exc, number):
        history.append(number)

@tools.retry(delay=0, attempts=2, on_exception=Track())
def task():
    raise ValueError('example')
try:
    task()
except ValueError:
    pass
assert history == [1, 2]"""


class Examples(unittest.TestCase):
    def rows(self, text):
        candidates = cases.infer(text)
        self.assertTrue(candidates)
        for p in candidates:
            self.assertTrue(all(line in text and line.strip() for line in p["evidence"]))
            self.assertLessEqual(sum(map(len, p["evidence"])), 1536)
            cases.validate(json.loads(encode(p["spec"])))
        return [p["spec"] for p in candidates]

    def test_exact_samples_keep_type_sign_difference_and_evidence(self):
        x = 2**60
        examples = self.rows(
            "from pydash.numerical import variance as spread\n"
            "for row in ([2**60, 2**60 - 3], (-2**60, -2**60 + 2), [9, 10]):\n"
            "    print(row, spread(row), statistics.pvariance(row))"
        )
        self.assertEqual(
            examples,
            [
                spec("variance", [[integer(x), integer(x - 3)]]),
                spec("variance", [{"$kind": "tuple", "data": [integer(-x), integer(-x + 2)]}]),
                spec("variance", [[9, 10]]),
            ],
        )
        self.assertEqual(
            self.rows(f"pydash.std_deviation(array=[{x}, {x + 1}])"),
            [spec("std_deviation", [], array=[integer(x), integer(x + 1)])],
        )
        self.assertEqual(self.rows("pydash.variance([1, 2.5])"), [spec("variance", [[1, 2.5]])])

    def test_chunk_size_does_not_enlarge_the_sequence(self):
        self.assertEqual(
            self.rows("pydash.chunk([7,8], size=10**320)"),
            [spec("chunk", [[7, 8]], "chunk_outcome", size=integer(10**320))],
        )
        self.assertEqual(self.rows("pydash.chunk([7,8], 1024)"), [spec("chunk", [[7, 8], 1024])])

    def test_only_explicit_delegation_or_resolved_random(self):
        inline = "- `random(-7)` calls uniform(-7, 1)"
        row = cases.infer(inline)[0]
        self.assertEqual(row["spec"], spec("random", [-7], "bounds"))
        self.assertEqual(row["evidence"], [inline])
        self.assertIn("without drawing", row["limit"])
        bound = "from pydash.utilities import random as sample\nsample(2.25) # expected 1"
        self.assertEqual(self.rows(bound), [spec("random", [2.25], "bounds")])
        self.assertNotIn("expected", cases.infer(bound)[0])

    def test_fixed_recorder_has_no_report_objects_or_messages(self):
        for truthy in (True, False):
            source = RETRY.replace("return False", f"return {truthy}").replace("\n", "\r\n")
            self.assertEqual(self.rows(source), [retry(truthy=truthy)])
            self.assertEqual(
                cases.infer(source)[0]["expected"],
                {"value": [1, 2], "evidence": "assert history == [1, 2]"},
            )

    def test_only_a_direct_assertion_on_the_recorded_log_supplies_an_expectation(self):
        for target in (
            "other == [1, 2]",
            "history == computed()",
            "history == [1,2] + rest",
            "history == [5,]",
            "history == [2, 1, 7]",
            "history == [1,,]",
        ):
            with self.subTest(target=target):
                row = cases.infer(RETRY.partition("assert ")[0] + "assert " + target)[0]
                if target == "history == [5,]":
                    self.assertEqual(row["expected"]["value"], [5])
                else:
                    self.assertNotIn("expected", row)

    def test_unsupported_inputs_are_never_simplified_to_a_different_example(self):
        for source in (
            "pydash.chunk([4], 2**(3**8))",
            "pydash.chunk([4], 10**512)",
            "pydash.chunk([4], 10**9999999)",
            "pydash.chunk([4], -10**310)",
            "pydash.chunk(range(2**54), 2**53)",
            "pydash.chunk([4], {'$kind':'integer', 'data':'2000'})",
            "pydash.variance([10**38, 0])",
            "pydash.variance([10**17, 10**17 + compute()])",
            "pydash.variance([10**17, 10**17 + True])",
            "pydash.mean([10**17, 10**17+1])",
            "for batch in ([8,9], get_rows()):\n    print(pydash.variance(batch))",
            "for b in ([8,9], [1]):\n    print(pydash.variance(b), transform(b))",
            "for b in ([8,9], [1]):\n    print(pydash.variance(d))",
            "for pydash in ([8,9], [1]):\n    print(pydash.variance(pydash))",
            "random(5)",
            "import random\nrandom.random(5)",
            "pydash.random()",
            "pydash.random(1, 6)",
            "from random import random\n`random(4)` delegates to randint(1,4)",
            "pydash.random(start=2)",
            "pydash.random(True)",
            "pydash.random(1e120)",
            "pydash.retry(attempts=2, delay=0, on_exception=Track())",
            "pydash.reg_exp_js_match('a','/a/g')",
        ):
            with self.subTest(source=source):
                self.assertFalse(cases.infer(source))

    def test_only_zero_delay_and_a_complete_fixed_callback_shape(self):
        for before, after in (
            ("delay=0", "delay=0.1"),
            ("attempts=2", "attempts=10"),
            ("attempts=2", "attempts=0"),
            ("delay=0", "delay=False"),
            ("delay=0", "delay=0, jitter=1"),
            ("history = []", "history = load()"),
            ("class Track", "@custom\nclass Track"),
            ("return False", "return get_state()"),
            ("history.append(number)", "history.append(exc)"),
            ("number):", "number):\n        do_work()"),
            ("Track()", "Other()"),
            ("@tools.retry", "@other.retry"),
            ("@tools.retry", "@tools.retry()"),
            ("raise ValueError", "raise KeyError"),
            ("    task()", "    application()"),
            ("    pass", "    recover()"),
        ):
            with self.subTest(after=after):
                self.assertFalse(cases.infer(RETRY.replace(before, after)))


class Worker(unittest.TestCase):
    def test_tags_and_instrumented_observations_cannot_be_forged(self):
        forged = [
            spec("chunk", [[1], integer(2048)]),
            spec("chunk", [[1], 4], "chunk_outcome"),
            spec("chunk", [[1] * 129, integer(2048)], "chunk_outcome"),
            spec("variance", [[integer(7)]]),
            spec("variance", [[integer(10**38)]]),
            spec("variance", [[integer(10**15)] * 33]),
            spec("sum_", [[integer(10**18)]]),
            spec("prune", ["xyz", integer(5000)]),
            spec("random", [1]),
            spec("random", [1, 2], "bounds"),
            spec("random", [], "bounds", start=2),
            spec("random", [10_001], "bounds"),
            spec("random", [False], "bounds"),
            spec("floor", [2], "bounds"),
            spec("retry", [], **retry()["kwargs"]),
            retry(-1),
            retry(6),
            retry(True),
            retry(truthy=1),
        ]
        for value in ("02000", "-2000", "2e3", "٢٢٢٢", "0", "1" * 513, 5000):
            forged.append(spec("chunk", [[1], {"$kind": "integer", "data": value}], "chunk_outcome"))
        for changes in (
            {"delay": 1},
            {"delay": 0.0},
            {"jitter": 0},
            {"on_exception": {"$fn": "unknown"}},
            {"on_exception": {"$fn": "record_attempts", "truthy": False, "code": "x"}},
        ):
            forged.append(spec("retry", [], "attempts", **{**retry()["kwargs"], **changes}))
        fake = Mock()
        with patch.dict(sys.modules, {"pydash": fake}):
            for row in forged:
                with self.subTest(row=str(row)[:90]), self.assertRaises(ValueError):
                    cases.measure(row)
        self.assertFalse(fake.mock_calls)

    def test_sampler_replacement_is_scoped_even_when_the_package_raises(self):
        randint = Mock(side_effect=AssertionError("Should not sample"))
        uniform = Mock(side_effect=AssertionError("Should not sample"))
        module = SimpleNamespace(randint=randint, uniform=uniform)

        def request(value):
            module.randint(0, value)
            raise TypeError

        package = SimpleNamespace(utilities=module, random=request)
        module.random = request
        with patch.dict(sys.modules, {"pydash": package}):
            with self.assertRaises(TypeError):
                cases.measure(spec("random", [42], "bounds"))
            self.assertIs(module.randint, randint)
            self.assertIs(module.uniform, uniform)
            module.random = package.random = lambda value: 1
            with self.assertRaises(Unavailable):
                cases.measure(spec("random", [42], "bounds"))
        randint.assert_not_called()
        uniform.assert_not_called()

    def test_only_a_chunk_overflow_from_the_operation_is_a_measurement(self):
        operation = Mock(side_effect=OverflowError)
        with patch.dict(sys.modules, {"pydash": SimpleNamespace(chunk=operation)}):
            row = spec("chunk", [[1], integer(10**330)], "chunk_outcome")
            self.assertEqual(cases.measure(row), {"exception": "OverflowError"})
            operation.assert_called_once_with([1], 10**330)
            with self.assertRaises(OverflowError):
                cases.measure(spec("chunk", [[1], 2]))
            operation.side_effect = None
            operation.return_value = "x" * 8200
            with self.assertRaises(OverflowError):
                cases.measure(row)

    def test_callback_control_requires_the_requested_number_of_failures(self):
        def overrun(attempts, delay, on_exception):
            self.assertEqual((attempts, delay), (2, 0))

            def decorate(fail):
                def run():
                    for _ in range(3):
                        try:
                            return fail()
                        except ValueError:
                            continue
                    self.fail("The fixed failure should have stopped after two attempts.")

                return run

            return decorate

        with patch.dict(sys.modules, {"pydash": SimpleNamespace(retry=overrun)}):
            with self.assertRaises(Unavailable):
                cases.measure(retry())


@unittest.skipUnless(wheel_dir().exists(), "Local wheel cache is unavailable.")
class Wheels(unittest.TestCase):
    def test_deterministic_readings_and_receipts(self):
        from stillbroken.lab.engine import inspect_receipt, run

        for row, expected in (
            (spec("variance", [[integer(2**60), integer(2**60 + 1)]]), 0.0),
            (spec("variance", [[0, 1]]), 0.25),
            (spec("chunk", [[6, 9], integer(10**330)], "chunk_outcome"), {"exception": "OverflowError"}),
            (spec("chunk", [[6, 9], integer(2**54)], "chunk_outcome"), {"chunks": [[6, 9]]}),
            (spec("random", [-7], "bounds"), {"sampler": "randint", "lower": -7, "upper": 1}),
            (spec("random", [4.5], "bounds"), {"sampler": "uniform", "lower": 1, "upper": 4.5}),
            (retry(), []),
            (retry(truthy=True), [1, 2]),
        ):
            with self.subTest(name=row["function"], expected=expected):
                result = run("pydash", row, ["8.1.0"])
                self.assertEqual(inspect_receipt(result["receipt"])["spec"], row)
                self.assertEqual(encode(result["releases"][0]["result"]), encode({"value": expected}))
