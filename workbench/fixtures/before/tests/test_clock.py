import unittest

from shiftlog import Shift, elapsed_minutes, format_duration


class ClockTests(unittest.TestCase):
    def test_same_day(self):
        self.assertEqual(elapsed_minutes("08:30", "12:00"), 210)

    def test_equal_times(self):
        self.assertEqual(elapsed_minutes("09:00", "09:00"), 0)

    def test_break(self):
        self.assertEqual(Shift("10:00", "12:00").billable(break_minutes=30), 90)

    def test_display(self):
        self.assertEqual(format_duration(75), "1:15")
