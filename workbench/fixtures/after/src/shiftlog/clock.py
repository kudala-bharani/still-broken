"""Shift durations from a pair of local 24-hour clock readings."""

from datetime import time


def _minute(reading: str) -> int:
    stamp = time.fromisoformat(reading)
    if stamp.tzinfo or stamp.second or stamp.microsecond:
        raise ValueError("Use local hours and minutes")
    return stamp.hour * 60 + stamp.minute


def elapsed_minutes(start: str, end: str) -> int:
    """Return minutes worked. An earlier end means the next day.

    Equal times represent an empty shift.

    >>> elapsed_minutes("08:30", "12:00")
    210
    """
    first, last = _minute(start), _minute(end)
    if last < first:
        last += 24 * 60
    return last - first


def format_duration(minutes: int) -> str:
    """Format a nonnegative number of minutes as hours and minutes."""
    if minutes < 0:
        raise ValueError("A duration cannot be negative")
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}"


class Shift:
    """One employee's clock readings."""

    def __init__(self, start: str, end: str):
        self.start = start
        self.end = end

    def billable(self, *, break_minutes: int = 0) -> int:
        """Deduct the break. A shift cannot have negative billable minutes."""
        if break_minutes < 0:
            raise ValueError("Negative break")
        return max(0, elapsed_minutes(self.start, self.end) - break_minutes)
