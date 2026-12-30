"""Bounded calendar comparisons. No user code, system clocks or host time zone lookups."""

from __future__ import annotations

from datetime import date, datetime, time, tzinfo
import re
import warnings

from . import calendar_zones
from .literals import validate_value
from .unavailable import CalendarOverflow, Unavailable

# Partial dates and two-digit years must not drift with the day of the test.
REFERENCE = datetime(2026, 1, 1)
PARSERS = {"parse", "isoparse", "parse_isodate", "parse_isotime", "parse_tzstr"}
METHODS = ("date", "time", "weekday", "isoweekday", "isoformat", "tzname", "utcoffset", "dst")
FIELDS = ("year", "month", "day", "hour", "minute", "second", "microsecond", "fold")
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
FREQUENCIES = ("YEARLY", "MONTHLY", "WEEKLY", "DAILY", "HOURLY", "MINUTELY", "SECONDLY")
_FIELDS = {"years", "months", "weeks", "days", "leapdays", "hours", "minutes", "seconds", "microseconds"}
_ABSOLUTE = {"year", "month", "day", "hour", "minute", "second", "microsecond", "yearday", "nlyearday"}
_RANGES = {
    "bymonth": (1, 12),
    "bymonthday": (-31, 31),
    "byyearday": (-366, 366),
    "bysetpos": (-366, 366),
    "byweekno": (-53, 53),
    "byhour": (0, 23),
    "byminute": (0, 59),
    "bysecond": (0, 59),
}


def _require(valid):
    if not valid:
        raise ValueError("Use a bounded date, parser call, calendar difference or recurrence.")


def _int(x, low, high):
    return type(x) is int and low <= x <= high


def _stamp(value):
    _require(type(value) is dict and set(value) in ({"date"}, {"datetime"}))
    text = next(iter(value.values()))
    _require(type(text) is str and 10 <= len(text) <= 40)
    if "date" in value:
        result = date.fromisoformat(text)
    else:
        result = datetime.fromisoformat(text)
    _require(result.isoformat() == text)
    return result


def _weekday(item):
    if type(item) is int:
        return _int(item, 0, 6)
    return type(item) is str and re.fullmatch(r"(?:MO|TU|WE|TH|FR|SA|SU)(?:\([+-]?[1-5]\))?", item)


def _parameters(spec):
    _require(set(spec) == {"operation", "text", "options"})
    text = spec["text"]
    _require(
        type(text) is str
        and 0 < len(text) <= 192
        and all(c.isprintable() or c in "\t\n\r\u00a0" for c in text)
    )
    op, options = spec["operation"], spec["options"]
    _require(type(options) is dict)
    if op == "parse":
        flags = {"dayfirst", "yearfirst", "fuzzy", "fuzzy_with_tokens", "ignoretz"}
        _require(options.keys() <= flags | {"default", "tzinfos", "parserinfo"})
        for k in options.keys() & flags:
            _require(type(options[k]) is bool)
        if "default" in options:
            _require(type(_stamp(options["default"])) is datetime)
        info = options.get("parserinfo", {})
        _require(
            type(info) is dict
            and info.keys() <= {"dayfirst", "yearfirst"}
            and all(type(v) is bool for v in info.values())
        )
        offsets = options.get("tzinfos", {})
        _require(type(offsets) is dict and len(offsets) <= 8)
        for key, value in offsets.items():
            _require(re.fullmatch("[A-Za-z]{1,8}", key) and _int(value, -86399, 86399))
        return
    allowed = {"sep", "zero_as_utc"} if op == "parse_tzstr" else {"sep"}
    _require(options.keys() <= allowed)
    if "sep" in options:
        _require(
            options["sep"] is None
            or (type(options["sep"]) is str and re.fullmatch("[ -~]", options["sep"]))
        )
    if "zero_as_utc" in options:
        _require(type(options["zero_as_utc"]) is bool)


def _relative(spec):
    _require(spec.keys() <= {"operation", "fields", "difference", "base", "apply", "normalize", "scale"})
    if "scale" in spec:
        scale = spec["scale"]
        _require(type(scale) is dict and set(scale) == {"factor", "side"})
        _require(scale["side"] in ("left", "right"))
        _require(type(scale["factor"]) in (float, int) and abs(scale["factor"]) <= 1000)
    _require(("fields" in spec) != ("difference" in spec))
    if "difference" in spec:
        dates = spec["difference"]
        _require(type(dates) is list and len(dates) == 2)
        for stamp in dates:
            _stamp(stamp)
    else:
        values = spec["fields"]
        _require(type(values) is dict and values.keys() <= _FIELDS | _ABSOLUTE | {"weekday"})
        for key, value in values.items():
            if key == "weekday":
                _require(_weekday(value))
            else:
                _require(type(value) in (int, float) and abs(value) <= 10**7)
    _require(type(spec.get("normalize", False)) is bool)
    _require(("apply" in spec) == ("base" in spec))
    if "apply" in spec:
        _stamp(spec["base"])
        _require(spec["apply"] in ("add", "subtract", "left_add"))


def _recurrence(spec):
    _require(set(spec) == {"operation", "frequency", "start", "options"})
    freq = spec["frequency"]
    _require(freq in FREQUENCIES)
    _stamp(spec["start"])
    values = spec["options"]
    _require(
        type(values) is dict
        and values.keys() <= _RANGES.keys() | {"count", "interval", "wkst", "byweekday", "until"}
    )
    interval = values.get("interval", 1)
    _require(_int(interval, 1, 1440))
    if "count" in values:
        _require(_int(values["count"], 1, 24))
    else:
        # A lone end date is safe only when even the shortest possible period
        # guarantees at most 24 occurrences, with no multiplying filters.
        _require("until" in values and values.keys() <= {"until", "interval"})
        start, end = _stamp(spec["start"]), _stamp(values["until"])
        _require(type(start) is type(end) is datetime)
        minimum_seconds = (365 * 86400, 28 * 86400, 7 * 86400, 86400, 3600, 60, 1)[FREQUENCIES.index(freq)]
        # The recurrence discards fractional seconds on the initial value.
        _require(
            0 <= (end - start.replace(microsecond=0)).total_seconds() < 24 * interval * minimum_seconds
        )
    if "until" in values:
        _stamp(values["until"])
    if "wkst" in values:
        _require(values["wkst"] in WEEKDAYS or _int(values["wkst"], 0, 6))
    # Very fine recurrences with additional filters could require searching
    # years for the next occurrence. Restrict those to an explicit short run.
    if freq in FREQUENCIES[4:]:
        _require(values.keys() <= {"count", "interval", "until"})
    n = 1
    for key, value in values.items():
        if key not in _RANGES and key != "byweekday":
            continue
        items = value if type(value) is list else [value]
        _require(1 <= len(items) <= 12)
        n *= len(items)
        for item in items:
            if key == "byweekday":
                _require(_weekday(item))
            else:
                _require(_int(item, *_RANGES[key]) and (item != 0 or _RANGES[key][0] == 0))
    _require(n <= 48)
    if "bysetpos" in values:
        _require(any(k in values for k in ("bymonthday", "byweekday", "bymonth", "byyearday")))


def _rrule_text(spec):
    """Check the bounds, then let each dateutil release read the original text."""
    _require(
        set(spec) == {"operation", "text", "options"}
        or set(spec) == {"operation", "text", "options", "tzdata"}
    )
    text, arguments = spec["text"], spec["options"]
    _require(type(text) is str and text.isascii() and 1 <= len(text) <= 384)
    _require(type(arguments) is dict and arguments.keys() <= {"dtstart", "forceset", "ignoretz", "unfold"})
    for key in ("forceset", "ignoretz", "unfold"):
        if key in arguments:
            _require(type(arguments[key]) is bool)
    checked = text.strip(" \r\n")
    if arguments.get("unfold"):
        # Validate the logical rule even if a release rejects the physical
        # fold. Never feed the normalized copy to the package under test.
        checked = re.sub(r"\r?\n[ \t]", "", checked)
    lines = checked.upper().splitlines()
    _require(1 <= len(lines) <= 2)
    start = arguments.get("dtstart")
    if "tzdata" in spec:
        _require(len(lines) == 2 and spec["tzdata"] == calendar_zones.VERSION)
        _require(not arguments.get("unfold") and not arguments.get("ignoretz"))
        _, time_text = calendar_zones.identify(checked.splitlines()[0])
        lines[0] = "DTSTART:" + time_text
        # Require a count for named zones. Wall-clock duration alone is not
        # an occurrence bound at a daylight saving transition.
        _require("COUNT=" in lines[1] and "UNTIL=" not in lines[1])
    if len(lines) == 2:
        _require("dtstart" not in arguments and lines[1].startswith("RRULE:"))
        match = re.fullmatch(r"DTSTART:((?:[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2})(?:T[0-9]{6}Z?)?)", lines[0])
        _require(match)
        start = {"datetime": datetime.fromisoformat(match[1]).isoformat()}

    # Strictly one bounded rule. No external time zones, callbacks, included
    # calendars or unbounded generators. Reuse the constructor's cost limits.
    options = {}
    for part in lines[-1].removeprefix("RRULE:").split(";"):
        field, sep, value = part.partition("=")
        key = field.lower()
        _require(sep and field.isalpha() and key not in options)
        if key in ("freq", "wkst"):
            allowed = FREQUENCIES if key == "freq" else WEEKDAYS
            _require(value in allowed)
            options[key] = value
        elif key == "byday":
            days = []
            for item in value.split(","):
                match = re.fullmatch(r"([+-]?[1-5])?(MO|TU|WE|TH|FR|SA|SU)", item)
                _require(match)
                days.append(match[2] + (f"({match[1]})" if match[1] else ""))
            options[key] = days
        elif key == "until":
            _require(re.fullmatch(r"[0-9]{8}(T[0-9]{6}Z?)?", value))
            options["until"] = {"datetime": datetime.fromisoformat(value).isoformat()}
        elif key in ("interval", "count"):
            _require(re.fullmatch(r"[1-9][0-9]{0,2}", value))
            options[key] = int(value)
        else:
            _require(key in _RANGES)
            parts = value.split(",")
            _require(all(re.fullmatch(r"-?[0-9]{1,3}", p) for p in parts))
            options[key] = list(map(int, parts))
    _require(not ("count" in options and "until" in options))
    if "byday" in options:
        options["byweekday"] = options.pop("byday")
    _require("freq" in options)
    _recurrence(dict(operation="rrule", frequency=options.pop("freq"), start=start, options=options))


def _check_query(query):
    _require(type(query) is dict and set(query) == {"method", "dates", "inclusive"})
    method, dates = query["method"], query["dates"]
    _require(method in ("after", "before", "between"))
    _require(type(query["inclusive"]) is bool)
    _require(type(dates) is list and len(dates) == (2 if method == "between" else 1))
    for value in dates:
        _require(type(_stamp(value)) is datetime)


_OFFSET = r"[+-]?[0-9]{1,2}(?::[0-9]{2}(?::[0-9]{2})?)?"
_DST = r"(?:M[0-9]{1,2}\.[1-5]\.[0-6]|J?[0-9]{1,3})(?:/" + _OFFSET + ")?"
_POSIX = re.compile(
    r"[A-Za-z]{3,10}(?:"
    + _OFFSET
    + r"(?:[A-Za-z]{3,10}(?:"
    + _OFFSET
    + r")?)?)?(?:,"
    + _DST
    + ","
    + _DST
    + r")?"
)


def _single(spec):
    _require(type(spec) is dict and type(spec.get("operation")) is str)
    if "format" in spec:
        _require(spec["operation"] in {"parse", "isoparse"})
        _require("observe" not in spec and not spec.get("options", {}).get("fuzzy_with_tokens"))
        pattern = spec["format"]
        _require(
            type(pattern) is str
            and "%" in pattern
            and re.fullmatch(r"(?:%[YmdHMSf]|[-:T ./]){1,32}", pattern)
        )
        spec = spec.copy()
        del spec["format"]
    if "observe" in spec:
        _require(spec["observe"] in METHODS + FIELDS)
        _require(
            spec["operation"] in PARSERS - {"parse_tzstr"}
            or (
                spec["operation"] == "easter"
                and spec["observe"] in ("weekday", "isoweekday", "isoformat", "day", "month", "year")
            )
            or (spec["operation"] == "relativedelta" and "apply" in spec)
        )
        _require(not spec.get("options", {}).get("fuzzy_with_tokens"))
        spec = spec.copy()
        del spec["observe"]
    if spec["operation"] in PARSERS:
        _parameters(spec)
    elif spec["operation"] == "relativedelta":
        _relative(spec)
    elif spec["operation"] == "tzstr":
        _require(set(spec) <= {"operation", "text", "posix_offset", "transitions"})
        _require(
            type(spec.get("text")) is str and len(spec["text"]) <= 96 and _POSIX.fullmatch(spec["text"])
        )
        _require(type(spec.get("posix_offset", False)) is bool)
        if "transitions" in spec:
            _require(_int(spec["transitions"], 2, 9998))
    elif spec["operation"] == "easter":
        _require(set(spec) <= {"operation", "year", "method"})
        _require(_int(spec.get("year"), 326, 4099) and _int(spec.get("method", 3), 1, 3))
    elif spec["operation"] == "rrulestr" and spec.get("construct") is True:
        # A malformed standalone date line can fail at construction. Never
        # iterate a rule without a verified count or finite short time window.
        _require(set(spec) == {"operation", "text", "options", "construct"} and spec["options"] == {})
        _require(
            type(spec["text"]) is str and re.fullmatch(r"DTSTART:[0-9]{8}(?:T[0-9]{6}Z?)?", spec["text"])
        )
    elif spec["operation"] in ("rrule", "rrulestr"):
        rest = spec.copy()
        if "query" in rest:
            _check_query(rest.pop("query"))
        if spec["operation"] == "rrule":
            _recurrence(rest)
        else:
            _rrule_text(rest)
    else:
        raise ValueError("Unknown calendar operation.")


def validate(spec):
    validate_value(spec)
    if type(spec) is dict and spec.get("operation") == "series":
        _require(set(spec) == {"operation", "cases"})
        cases = spec["cases"]
        _require(type(cases) is list and 2 <= len(cases) <= 8)
        for case in cases:
            _single(case)
            _require(case["operation"] == cases[0]["operation"])
        _require(len(cases) <= 4 or cases[0]["operation"] in PARSERS)
    else:
        _single(spec)


def _field(d, key):
    if key in FIELDS:
        return getattr(d, key)
    if key == "date":
        return d.date().isoformat()
    if key == "time":
        return d.time().isoformat()
    if key == "weekday":
        return d.weekday()
    if key == "isoweekday":
        return d.isoweekday()
    if key == "isoformat":
        return d.isoformat()
    if key == "tzname":
        return d.tzname()
    offset = d.utcoffset() if key == "utcoffset" else d.dst()
    return None if offset is None else offset.total_seconds()


def _show(value, field=None):
    if isinstance(value, tzinfo):
        offset = value.utcoffset(None)
        return {
            "type": type(value).__name__,
            "name": value.tzname(None),
            "offset_seconds": int(offset.total_seconds()) if offset is not None else None,
        }
    if isinstance(value, (datetime, date, time)):
        # Formatting a successfully parsed datetime can itself fail, e.g.
        # when a release accepts an offset beyond +/-24 hours. Only the
        # requested readout may turn that into an operation exception.
        observed = _field(value, field) if field else None
        data = {"type": type(value).__name__}
        try:
            data["iso"] = value.isoformat()
            if isinstance(value, (datetime, time)):
                data["zone"] = value.tzname()
                data["zone_type"] = type(value.tzinfo).__name__ if value.tzinfo is not None else None
                data["fold"] = value.fold
        except (ValueError, OverflowError) as exc:
            data["display_exception"] = type(exc).__name__
        if field:
            data["observed"] = observed
        return data
    raise Unavailable("Unexpected result type.")


def _parse(spec):
    from dateutil import parser

    def display(parsed):
        if "format" in spec:
            return {**_show(parsed), "formatted": parsed.strftime(spec["format"])}
        return _show(parsed, spec.get("observe"))

    op = spec["operation"]
    text = spec["text"]
    options = spec["options"].copy()
    if op == "parse":
        options["default"] = _stamp(options["default"]) if "default" in options else REFERENCE
        info = parser.parserinfo(**options.pop("parserinfo", {}))
        # Keep the implementation's own conversion algorithm. Supply only
        # its year reference, as the public constructor consults local time.
        if not hasattr(info, "_year") or not hasattr(info, "_century"):
            raise Unavailable("This parser's date reference cannot be fixed.")
        info._year = REFERENCE.year
        info._century = (REFERENCE.year // 100) * 100
        output = parser.parse(text, parserinfo=info, **options)
        if type(output) is tuple:
            return {**_show(output[0]), "ignored": list(output[1])}
        return display(output)
    if op == "isoparse":
        # At the end of year 9999 a 24:00 rollover is itself an observation.
        # Keep worker resource bounds and serialization errors distinct.
        parse_iso = parser.isoparser(sep=options["sep"]).isoparse if options else parser.isoparse
        try:
            parsed = parse_iso(text)
        except OverflowError as error:
            raise CalendarOverflow from error
        return display(parsed)
    iso = parser.isoparser(sep=options.pop("sep", None))
    methods = {
        "parse_isodate": iso.parse_isodate,
        "parse_isotime": iso.parse_isotime,
        "parse_tzstr": iso.parse_tzstr,
    }
    return _show(methods[op](text, **options), spec.get("observe"))


def _day(module, value):
    if type(value) is int:
        return value
    day = (module.MO, module.TU, module.WE, module.TH, module.FR, module.SA, module.SU)[
        WEEKDAYS.index(value[:2])
    ]
    return day(int(value[3:-1])) if len(value) > 2 else day


def _apply(spec):
    from dateutil import relativedelta as rd

    if "difference" in spec:
        delta = rd.relativedelta(*(_stamp(obj) for obj in spec["difference"]))
    else:
        fields = spec["fields"].copy()
        if "weekday" in fields:
            fields["weekday"] = _day(rd, fields["weekday"])
        delta = rd.relativedelta(**fields)
    if spec.get("normalize"):
        delta = delta.normalized()
    if scale := spec.get("scale"):
        factor = scale["factor"]
        delta = delta * factor if scale["side"] == "right" else factor * delta
    if "apply" in spec:
        base = _stamp(spec["base"])
        op = spec["apply"]
        try:
            result = (
                base - delta if op == "subtract" else delta + base if op == "left_add" else base + delta
            )
        except OverflowError as error:
            raise CalendarOverflow from error
        return _show(result, spec.get("observe"))
    return {
        "type": "relativedelta",
        "repr": repr(delta),
        "days": delta.days,
        "months": delta.months,
        "years": delta.years,
    }


def _rule(spec):
    from dateutil import rrule

    params = spec["options"].copy()
    if spec["operation"] == "rrulestr":
        if "tzdata" in spec:
            params["tzids"] = calendar_zones.mapping(spec["text"])
        if "dtstart" in params:
            params["dtstart"] = _stamp(params["dtstart"])
        return rrule.rrulestr(spec["text"], **params)
    if "until" in params:
        params["until"] = _stamp(params["until"])
    if "wkst" in params:
        params["wkst"] = _day(rrule, params["wkst"])
    if "byweekday" in params:
        weekdays = params["byweekday"]
        params["byweekday"] = (
            [_day(rrule, w) for w in weekdays] if type(weekdays) is list else _day(rrule, weekdays)
        )
    code = (
        rrule.YEARLY,
        rrule.MONTHLY,
        rrule.WEEKLY,
        rrule.DAILY,
        rrule.HOURLY,
        rrule.MINUTELY,
        rrule.SECONDLY,
    )[FREQUENCIES.index(spec["frequency"])]
    return rrule.rrule(code, dtstart=_stamp(spec["start"]), **params)


def _occurrences(spec):
    from itertools import islice

    items = _rule(spec)
    if query := spec.get("query"):
        method, inc = query["method"], query["inclusive"]
        dates = [_stamp(t) for t in query["dates"]]
        if method == "between":
            items = items.between(*dates, inc=inc)
        else:
            observed = items.before(*dates, inc=inc) if method == "before" else items.after(*dates, inc=inc)
            return {"occurrence": None if observed is None else observed.isoformat()}
    results = [v.isoformat() for v in islice(items, 25)]
    if len(results) > 24:
        raise OverflowError("Unexpected recurrence count.")
    return {"occurrences": results}


def _one(spec):
    with warnings.catch_warnings(record=True) as warning_list:
        warnings.simplefilter("always")
        if spec["operation"] in PARSERS:
            result = _parse(spec)
        elif spec["operation"] == "relativedelta":
            result = _apply(spec)
        elif spec["operation"] == "tzstr":
            from dateutil.tz import tzstr

            opts = {key: spec[key] for key in ("posix_offset",) if key in spec}
            zone = tzstr(spec["text"], **opts)
            result = {"constructed": True}
            if "transitions" in spec:
                boundaries = zone.transitions(spec["transitions"])
                result["transitions"] = [v.isoformat() for v in boundaries] if boundaries else None
        elif spec["operation"] == "easter":
            from dateutil.easter import easter

            result = _show(easter(spec["year"], method=spec.get("method", 3)), spec.get("observe"))
        elif spec.get("construct"):
            _rule(spec)
            result = {"constructed": True}
        else:
            result = _occurrences(spec)
    if warning_list:
        result["warnings"] = sorted({w.category.__name__ for w in warning_list})
    return result


def measure(spec):
    validate(spec)
    if spec["operation"] != "series":
        return _one(spec)
    rows = []
    for case in spec["cases"]:
        try:
            rows.append({"value": _one(case)})
        except CalendarOverflow:
            rows.append({"exception": "OverflowError"})
        except (ValueError, TypeError, LookupError, AttributeError) as exc:
            rows.append({"exception": type(exc).__name__})
    return {"cases": rows}


def control():
    from dateutil import parser
    from dateutil.relativedelta import relativedelta

    return parser.parse("2004-02-29", default=REFERENCE) == datetime(2004, 2, 29) and date(
        2024, 1, 31
    ) + relativedelta(months=1) == date(2024, 2, 29)


def infer(text):
    from .calendar_extract import extract

    return extract(text)
