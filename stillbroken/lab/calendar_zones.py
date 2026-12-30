"""Optional, versioned time zone fixtures for literal calendar rules.

Only explicit TZID parameters may select from this closed table. Neither a
report nor a receipt can specify a path, an import, a callback or a custom
time zone definition. No lookup uses the operating system's zone database.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from ..runner._pins import verified
from .pins import PINS
from .unavailable import Unavailable

VERSION = "2026.6"
# Canonical spellings are also the only keys exposed to dateutil. A spelling
# with literal quotes is deliberately not an alias in the lookup table.
NAMES = frozenset(
    """
    UTC Etc/UTC GMT Europe/London Europe/Dublin Europe/Lisbon Europe/Madrid
    Europe/Paris Europe/Berlin Europe/Rome Europe/Amsterdam Europe/Warsaw
    Europe/Brussels Europe/Prague Europe/Vienna Europe/Athens Europe/Helsinki
    Europe/Zurich Europe/Stockholm Europe/Copenhagen Europe/Oslo Europe/Kyiv
    Europe/Moscow Europe/Bucharest Europe/Istanbul
    America/New_York America/Los_Angeles America/Chicago America/Denver
    America/Phoenix America/Toronto America/Winnipeg America/Vancouver
    America/Halifax America/Anchorage America/Sao_Paulo America/Santiago
    America/Bogota America/Mexico_City America/Argentina/Buenos_Aires
    Asia/Kolkata Asia/Tokyo Asia/Seoul Asia/Shanghai Asia/Hong_Kong
    Asia/Taipei Asia/Bangkok Asia/Singapore Asia/Dubai Asia/Kathmandu Asia/Jerusalem
    Pacific/Auckland Pacific/Apia Pacific/Honolulu Pacific/Kiritimati
    Australia/Sydney Australia/Melbourne Australia/Brisbane Australia/Perth
    Australia/Adelaide Australia/Lord_Howe Africa/Johannesburg Africa/Nairobi
    Africa/Cairo Africa/Casablanca
    """.split()
)
_START = re.compile(
    r'DTSTART(?P<args>(?:;(?:TZID=(?:"?[a-zA-Z_/]+"?)|VALUE=DATE-TIME)){1,2}):(?P<time>[0-9]{8}T[0-9]{6})'
)


def identify(line):
    """Reject all parameters except one literal TZID and optional VALUE."""
    parsed = _START.fullmatch(line)
    if not parsed:
        raise ValueError("Use one explicit time zone on the start date.")
    keys = [p[5:] for p in parsed["args"].split(";") if p.startswith("TZID=")]
    if len(keys) != 1:
        raise ValueError("Use one explicit time zone.")
    name = keys[0]
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    if name not in NAMES:
        raise ValueError("This time zone is not among the reviewed fixtures.")
    return name, parsed["time"]


def artifacts(package, spec):
    """TZ data is an input fixture even for older releases lacking it as a dependency."""
    if package == "python-dateutil" and any(
        case.get("tzdata") == VERSION for case in spec.get("cases", [spec])
    ):
        return (("tzdata", VERSION),)
    return ()


def mapping(text):
    name, _ = identify(text.strip(" \n\r").splitlines()[0])
    pin = PINS["tzdata"][VERSION]
    # Read exactly one entry from the same hash-verified bytes in memory.
    wheel = verified(Path.cwd() / pin["filename"], pin)
    try:
        with ZipFile(BytesIO(wheel)) as archive:
            raw = archive.read("tzdata/zoneinfo/" + name)
        return {name: ZoneInfo.from_file(BytesIO(raw), key=name)}
    except (KeyError, ValueError, OSError) as error:
        raise Unavailable("Could not load the reviewed time zone.") from error
