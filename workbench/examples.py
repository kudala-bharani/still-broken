"""Small original fixtures. The real checkout flow uses the same index and executor."""

from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
REPORTS = [
    {
        "name": "Overnight shift",
        "title": "An overnight shift produces negative minutes",
        "body": """My shift starts at 23:45 and finishes at 00:15 the following day. I get -1410 minutes instead of 30.

```python
from shiftlog import elapsed_minutes

assert elapsed_minutes("23:45", "00:15") == 30
```""",
    },
    {
        "name": "Break deduction",
        "title": "After a late shift the timesheet says I worked zero minutes",
        "body": """I created a Shift with start "22:30" and end "02:30". I called billable with break_minutes set to 15. I get 0. I expected 225 minutes.""",
    },
    {
        "name": "Missing input",
        "title": "The time on my payslip looks wrong",
        "body": "Could the exporter be losing a day? This only happened once. What else would help you debug it?",
    },
    {
        "name": "Same result",
        "title": "Midday durations seem wrong",
        "body": """I expected the text "2:15" for 75 minutes. This fails on my machine.

```python
from shiftlog import format_duration
assert format_duration(75) == "2:15"
```""",
    },
]
