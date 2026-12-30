"""Frozen synthetic tasks, outcome keys and balanced schedules. Never serve this file."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from ..index import scan

LETTERS = "ABCDEFGH"
LIMIT_MS = 90_000
MAX_RUNS = 8
# A Williams square. Consecutive differences cover all seven nonzero offsets.
_ORDER = (0, 1, 7, 2, 6, 3, 5, 4)


@dataclass(frozen=True)
class Case:
    code: str
    module: str
    title: str
    body: str
    source: str
    edit: tuple[str, str]
    example: str
    answer: str
    function: str = ""
    args: tuple = ()
    expected: object = None
    before: object = None
    after: object = None

    @property
    def candidate(self):
        if self.source.count(self.edit[0]) != 1:
            raise ValueError("Invalid fixture edit.")
        return self.source.replace(*self.edit)

    @property
    def key(self):
        if self.answer == "clarify":
            return None
        return {
            "spec": {
                "module": self.module,
                "function": self.function,
                "args": list(self.args),
                "kwargs": {},
            },
            "expected": {"status": "ok", "value": self.expected},
        }


# Cases four positions apart are matched on the answer and report style.
# Tests use these authored keys to check actual repeated observations and replays.
CASES = (
    Case(
        "r01",
        "voicenotes",
        "A partial recording block goes unbilled",
        "We bill every started block. This voice note is billed for two blocks. It should be three.\n\n"
        "from voicenotes import blocks\nassert blocks(61, 30) == 3",
        """def blocks(seconds, unit):
    return seconds // unit


def allowance(block_count, unit):
    return block_count * unit
""",
        ("seconds // unit", "(seconds + unit - 1) // unit"),
        "blocks(90, 30) == 3",
        "fixed",
        "blocks",
        (61, 30),
        3,
        2,
        3,
    ),
    Case(
        "r02",
        "lightbox",
        "Previous photo opens a blank tile",
        "The album has five photos, numbered from zero. At index 0 the previous action gives me −1. "
        "I expect it to wrap around to index 4.",
        """def advance(index, count):
    return (index + 1) % count


def previous(index, count):
    return index - 1
""",
        ("return index - 1", "return (index - 1) % count"),
        "previous(2, 5) == 1",
        "fixed",
        "previous",
        (0, 5),
        4,
        -1,
        4,
    ),
    Case(
        "r03",
        "badges",
        "Badge text spills into the next column",
        "The badge printer should keep at most four letters. The compact label for NOVEL "
        "still shows the full word. I need it to print NOVE.",
        """def compact(text, limit):
    return text[:limit + 1]


def initials(text):
    return text[:2]
""",
        ("text[:2]", "text.strip()[:2]"),
        'compact("DOG", 4) == "DOG"',
        "persists",
        "compact",
        ("NOVEL", 4),
        "NOVE",
        "NOVEL",
        "NOVEL",
    ),
    Case(
        "r04",
        "seatmap",
        "The availability counter looks wrong",
        "A customer said the number of open seats looked strange after a booking. "
        "The only example I kept is a different event where available(40, 12) gave the expected 28.",
        """def available(capacity, booked):
    return capacity - booked


def reserved(booked, held):
    return booked + held
""",
        ("return capacity - booked", "return max(0, capacity - booked)"),
        "reserved(4, 2) == 6",
        "clarify",
    ),
    Case(
        "r05",
        "claimtags",
        "Pickup numbers lose their leading zeros",
        "A four-character claim tag comes out as just 7. The scanner needs all four characters.\n\n"
        'from claimtags import pickup_code\nassert pickup_code(7, 4) == "0007"',
        """def serial(code):
    return int(code)


def pickup_code(number, width):
    return str(number)
""",
        ("return str(number)", "return str(number).zfill(width)"),
        'pickup_code(42, 2) == "42"',
        "fixed",
        "pickup_code",
        (7, 4),
        "0007",
        "7",
        "0007",
    ),
    Case(
        "r06",
        "handles",
        "Search ignores a copied username",
        "I passed the exact string @Mira to the search key helper. It returned @mira. "
        "I expected mira, with no @ sign and all lowercase.",
        """def search_key(handle):
    return handle.lower()


def display_name(handle):
    return handle.strip()
""",
        ("handle.lower()", 'handle.removeprefix("@").lower()'),
        'search_key("AL") == "al"',
        "fixed",
        "search_key",
        ("@Mira",),
        "mira",
        "@mira",
        "mira",
    ),
    Case(
        "r07",
        "cutsheet",
        "Export count drops the final frame",
        "For a clip starting at frame 3 and ending at frame 11, the frame count is 8. "
        "Both endpoints are included in the file. I expect 9.",
        """def offset(start, frame):
    return frame - start


def frame_count(start, end):
    return end - start
""",
        ("return frame - start", "return max(0, frame - start)"),
        "offset(3, 5) == 2",
        "persists",
        "frame_count",
        (3, 11),
        9,
        8,
        8,
    ),
    Case(
        "r08",
        "parcelrate",
        "A customer disputed the delivery charge",
        "The overnight delivery price surprised someone at checkout. "
        "I lost the order details. A separate sample, charge(2, 5), returned 10 as expected.",
        """def refund(amount, fee):
    return amount - fee


def charge(boxes, price):
    return boxes * price
""",
        ("return boxes * price", "return max(1, boxes) * price"),
        "refund(12, 2) == 10",
        "clarify",
    ),
)


def schedule(letter):
    index = LETTERS.index(letter)
    return tuple(
        (CASES[(offset + index) % 8], "assisted" if (position + index) % 2 else "manual")
        for position, offset in enumerate(_ORDER)
    )


@lru_cache(maxsize=8)
def snapshots(case):
    """Index exactly the modules shown in both conditions. Never import them here."""
    with TemporaryDirectory(prefix="stillbroken-task-") as tmp:
        pair = []
        for name, source in (("base", case.source), ("candidate", case.candidate)):
            root = Path(tmp) / name
            root.mkdir()
            (root / f"{case.module}.py").write_text(source, encoding="utf-8")
            pair.append(scan(root))
        return tuple(pair)
