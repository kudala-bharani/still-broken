"""Calendar adapter tests use synthetic data and pinned upstream releases only."""

from __future__ import annotations

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from stillbroken.lab import engine, service
from stillbroken.lab.contract import validate
from stillbroken.lab.pins import release_info

PACKAGE = "python-dateutil"


def read(text, repo="dateutil/dateutil"):
    return service.plan({"report": {"repository": repo, "body": text}})


class CalendarTests(unittest.TestCase):
    def first(self, text):
        draft = read(text)
        self.assertEqual(draft["package"], PACKAGE)
        self.assertTrue(draft["candidates"])
        for item in draft["candidates"]:
            self.assertTrue(all(source and source in text for source in item["evidence"]))
            validate(PACKAGE, item["spec"])
        return draft["candidates"][0]["spec"]

    def test_isoparse_repl(self):
        text = """from dateutil import parser as p
>>> instant = '2024-03-01T24:00:00Z'
>>> p.isoparse(instant)"""
        spec = self.first(text)
        self.assertEqual(spec, {"operation": "isoparse", "text": "2024-03-01T24:00:00Z", "options": {}})
        self.assertEqual(read(text, None)["package"], PACKAGE)

    def test_iso_date_rollover_and_resource_overflow_stay_distinct(self):
        from stillbroken.lab import worker
        from unittest.mock import Mock

        spec = self.first("isoparse('9999-12-31T24:00:00')")
        releases = engine.run(PACKAGE, spec, ["2.7.0", "2.8.0", "2.9.0.post0", "4.0.0"])["releases"]
        self.assertIn("value", releases[0]["result"])
        self.assertEqual(releases[1]["result"], {"exception": "OverflowError"})
        self.assertTrue(all("result" in row for row in releases))
        adapter = Mock()
        adapter.measure.side_effect = OverflowError
        with self.assertRaises(OverflowError):
            worker._measure(adapter, b"{}")
        adapter.measure.side_effect = None
        adapter.measure.return_value = "a" * 9000
        with self.assertRaises(OverflowError):
            worker._measure(adapter, b"{}")

    def test_date_reference_and_kwargs(self):
        text = """import datetime as d
from dateutil.parser import parse as read_date
default = d.datetime(2000, 2, 29, 12, 30)
ans = read_date(
    'Feb 25',
    default=default,
    dayfirst=False,
    tzinfos={'TEST': 7200},
)
"""
        spec = self.first(text)
        self.assertEqual(
            spec["options"],
            {"default": {"datetime": "2000-02-29T12:30:00"}, "dayfirst": False, "tzinfos": {"TEST": 7200}},
        )
        self.assertIn("2026", read("parse('Mar 4')")["candidates"][0]["limit"])

    def test_parser_instances_and_options(self):
        s = self.first("""from dateutil.parser import isoparser
ip = isoparser(sep='T')
ip.parse_isotime('07:08:09')""")
        self.assertEqual(s, {"operation": "parse_isotime", "text": "07:08:09", "options": {"sep": "T"}})
        self.assertEqual(
            self.first("dateutil.parser.parser().parse('Jul 11',yearfirst=True)")["options"],
            {"yearfirst": True},
        )
        self.assertEqual(
            self.first("parse('01/12/15', parserinfo=parserinfo(dayfirst=True))")["options"],
            {"parserinfo": {"dayfirst": True}},
        )
        self.assertEqual(self.first("`parse('October 10', fuzzy=True)`")["options"]["fuzzy"], True)

    def test_failures_before_working_controls(self):
        spec = self.first("parse('1980-12-19') # works\nparse('1980-13-19') # fails")
        self.assertEqual(spec["text"], "1980-13-19")
        self.assertEqual(self.first("Parser fails on input `2017/01/02`")["text"], "2017/01/02")

    def test_calendar_difference_and_application(self):
        example = """from datetime import date
from dateutil.relativedelta import relativedelta as shift
origin=date(2024,1,31)
delta=shift(months=1)
origin + delta"""
        self.assertEqual(
            self.first(example),
            {
                "operation": "relativedelta",
                "fields": {"months": 1},
                "base": {"date": "2024-01-31"},
                "apply": "add",
            },
        )
        self.assertEqual(
            self.first(example.replace("origin + delta", "delta + origin"))["apply"], "left_add"
        )
        self.assertEqual(
            self.first(example.replace("origin + delta", "origin - delta"))["apply"], "subtract"
        )
        self.assertEqual(
            self.first("relativedelta(year=1999, weekday=TH(-1))")["fields"]["weekday"], "TH(-1)"
        )
        self.assertTrue(self.first("print(relativedelta(days=1.5).normalized())")["normalize"])
        self.assertEqual(len(self.first("relativedelta(date(2024,1,1),date(2022,1,1))")["difference"]), 2)

    def test_recurrence_alias_and_weekday_lists(self):
        text = """from dateutil.rrule import rrule, MONTHLY, MO, FR
from datetime import datetime
start=datetime(2024,2,1)
list(rrule(MONTHLY, dtstart=start, byweekday=(MO(1),FR(-1)), count=4))"""
        spec = self.first(text)
        self.assertEqual(spec["frequency"], "MONTHLY")
        self.assertEqual(spec["options"], {"count": 4, "byweekday": ["MO(1)", "FR(-1)"]})
        self.assertEqual(
            self.first("from dateutil import rrule as rr\nrr.rrule(rr.DAILY, date(2022,1,1), count=4)")[
                "frequency"
            ],
            "DAILY",
        )

    def test_calendar_readout_measures_requested_field(self):
        for code, label, expected in [
            ("dt = parse('2017-08-09')\ndt.year", "year", 2017),
            ("parse('2017-08-09').weekday()", "weekday", 2),
            ("parser.parse('2017-08-09T18:01+02:00').utcoffset()", "utcoffset", 7200),
            ("isoparse('2017-08-09T18:01Z').date()", "date", "2017-08-09"),
            ("d=datetime(2024,1,31)+relativedelta(months=1)\nd.day", "day", 29),
            (
                "from dateutil.parser import parser, parserinfo\np=parser(parserinfo(dayfirst=True))\np.parse('01/02/1990').month",
                "month",
                2,
            ),
        ]:
            with self.subTest(code=code):
                spec = self.first(code)
                self.assertEqual(spec["observe"], label)
                result = engine.run(PACKAGE, spec, ["2.7.0", "4.0.0"])
                for row in result["releases"]:
                    self.assertEqual(row["result"]["value"]["observed"], expected)
        for invalid in ["custom()", "now()", "__class__", "calendar", "tzinfo.name"]:
            self.assertFalse(read("parse('2015-06-01')." + invalid)["candidates"])
            with self.assertRaises(ValueError):
                validate(PACKAGE, {"operation": "parse", "text": "2015", "options": {}, "observe": invalid})
        self.assertFalse(read("parse('2015-01',fuzzy_with_tokens=True).day")["candidates"])

    def test_counted_recurrence_text_read_literally_by_releases(self):
        example = '''from dateutil.rrule import rrulestr as read_rule
rule = read_rule("""DTSTART:20240101T093000
RRULE:FREQ=MONTHLY;BYDAY=-1MO;COUNT=2""")
list(rule)'''
        expected = "DTSTART:20240101T093000\nRRULE:FREQ=MONTHLY;BYDAY=-1MO;COUNT=2"
        spec = self.first(example)
        self.assertEqual(spec, {"operation": "rrulestr", "text": expected, "options": {}})
        result = engine.run(PACKAGE, spec, ["2.7.0", "4.0.0"])
        for row in result["releases"]:
            self.assertEqual(
                row["result"]["value"]["occurrences"], ["2024-01-29T09:30:00", "2024-02-26T09:30:00"]
            )

    def test_recurrence_queries_preserve_inclusive_edges_and_absence(self):
        rule = 'r = rrulestr("FREQ=DAILY;COUNT=3",dtstart=datetime(2025,1,1))\n'
        for query, key, value in [
            ("r.after(datetime(2025,1,2), inc=True)", "occurrence", "2025-01-02T00:00:00"),
            ("r.before(datetime(2025,1,1))", "occurrence", None),
            (
                "r.between(datetime(2025,1,1),datetime(2025,1,3), False)",
                "occurrences",
                ["2025-01-02T00:00:00"],
            ),
        ]:
            with self.subTest(query=query):
                spec = self.first(rule + query)
                self.assertIn("query", spec)
                result = engine.run(PACKAGE, spec, ["2.9.0.post0", "4.0.0"])
                for row in result["releases"]:
                    self.assertEqual(row["result"]["value"][key], value)
        self.assertEqual(
            self.first("rrule(DAILY, datetime(2025,1,1), count=3).after(datetime(2025,1,2))")["query"][
                "method"
            ],
            "after",
        )

    def test_literal_series_retains_all_fields_and_caught_exceptions(self):
        spec = self.first("""for day in (date(2024, 2, 28), date(2024, 2, 29), date(2024, 3, 1)):
    print(day, day + relativedelta(leapdays=1))""")
        self.assertEqual(
            [s["base"]["date"] for s in spec["cases"]], ["2024-02-28", "2024-02-29", "2024-03-01"]
        )
        spec = self.first("""for s in ["2024-01-01", "bad", "2024-01-02"]:
    print(isoparse(s))""")
        row = engine.run(PACKAGE, spec, ["2.8.2"])["releases"][0]["result"]["value"]["cases"]
        self.assertEqual(row[0]["value"]["iso"], "2024-01-01T00:00:00")
        self.assertEqual(row[1], {"exception": "ValueError"})
        self.assertEqual(row[2]["value"]["iso"], "2024-01-02T00:00:00")
        for case in (
            {"operation": "series", "cases": [spec, spec]},
            {"operation": "series", "cases": spec["cases"] * 3},
            {
                "operation": "series",
                "cases": [spec["cases"][0], {"operation": "parse", "text": "May", "options": {}}],
            },
            {
                "operation": "series",
                "cases": [
                    spec["cases"][0],
                    {"operation": "isoparse", "text": "May", "options": {"call": True}},
                ],
            },
        ):
            with self.assertRaises(ValueError):
                validate(PACKAGE, case)
        for loop in (
            "for day in get_items():\n    print(parse(day))",
            "for x in ['aa','bb']:\n    custom(x)\n    print(parse(x))",
            "for x in ['a','b']:\n    print(parse(load(x)))",
            "for d in ['a','b']:\n    print(d, isoparse('2010-01-01'))",
        ):
            self.assertEqual(read(loop)["candidates"], [])

    def test_contrasting_options_and_precision(self):
        spec = self.first("parse('11/02/2024')\nparse('11/02/2024', dayfirst=True)")
        self.assertEqual([s["options"] for s in spec["cases"]], [{}, {"dayfirst": True}])
        self.assertEqual(
            self.first(
                "from dateutil.parser.isoparser import isoparse\nisoparse('2020-01-01T00:00:00.1234567').microsecond"
            )["observe"],
            "microsecond",
        )

    def test_folding_is_measured_in_the_package(self):
        spec = self.first(r"""for spacer in (" ", "\t"):
    s = "RRULE:FREQ=DAILY;\r\n" + spacer + "COUNT=2"
    print(list(rrulestr(s,dtstart=datetime(2026,1,1),unfold=True)))""")
        self.assertIn("\r\n\t", spec["cases"][1]["text"])
        row = engine.run(PACKAGE, spec, ["2.9.0.post0"])["releases"][0]["result"]["value"]["cases"]
        self.assertEqual(len(row[0]["value"]["occurrences"]), 2)
        self.assertEqual(row[1], {"exception": "ValueError"})
        folded = deepcopy(spec["cases"][0])
        folded["text"] = "RRULE:FREQ=DAILY;COUNT=2\r\n 000"
        with self.assertRaises(ValueError):
            validate(PACKAGE, folded)

    def test_zone_fixture_is_pinned_and_never_reads_a_supplied_path(self):
        from stillbroken.lab import calendar_zones
        from stillbroken.runner._pins import wheel_dir
        from zipfile import ZipFile

        with ZipFile(
            wheel_dir() / calendar_zones.PINS["tzdata"][calendar_zones.VERSION]["filename"]
        ) as wheel:
            self.assertTrue(
                all(("tzdata/zoneinfo/" + name) in wheel.namelist() for name in calendar_zones.NAMES)
            )
        template = "DTSTART;TZID={}:20231201T090000\nRRULE:FREQ=DAILY;COUNT=2"
        for tz, offset in (("America/New_York", "-05:00"), ('"America/New_York"', "")):
            text = template.format(tz)
            spec = self.first(f"rrulestr({text!r})")
            self.assertEqual(spec["tzdata"], calendar_zones.VERSION)
            self.assertEqual(spec["text"], text)
            row = engine.run(PACKAGE, spec, ["2.7.0", "4.0.0"])
            for item in row["releases"]:
                self.assertEqual(item["result"]["value"]["occurrences"][0], "2023-12-01T09:00:00" + offset)
        for tz in (
            "../New_York",
            "Europe/../Etc/UTC",
            "Etc/None",
            "/etc/localtime",
            '"Europe/Paris',
            "America/New_York;TZID=Europe/Paris",
            "Etc/UTC;VALUE=BAD",
        ):
            raw = template.format(tz)
            self.assertFalse(read(f"rrulestr({raw!r})")["candidates"])
            with self.assertRaises(ValueError):
                validate(PACKAGE, {**spec, "text": raw})
        for edit in ({"tzdata": "system"}, {"options": {"tzids": {}}}, {"options": {"unfold": True}}):
            with self.assertRaises(ValueError):
                validate(PACKAGE, {**spec, **edit})

    def test_bounded_until_and_construction_only(self):
        spec = self.first("list(rrule(MONTHLY,datetime(2024,1,31),until=datetime(2025,1,31)))")
        self.assertNotIn("count", spec["options"])
        other = self.first("rrulestr('FREQ=DAILY;UNTIL=20240831T120000', dtstart=datetime(2024,8,29))")
        self.assertEqual(other["operation"], "rrulestr")
        for code in (
            "rrule(DAILY,datetime(2024,1,1),until=datetime(2024,1,25))",
            "rrule(SECONDLY,datetime(2024,1,1),until=datetime(2024,1,2))",
            "rrule(YEARLY,datetime(2024,1,1),until=datetime(2024,3,2),bymonth=[1,2,3])",
            "rrule(DAILY,datetime(2024,1,1),until=datetime(2023,1,2))",
            "rrulestr('FREQ=SECONDLY;UNTIL=20240831T120000',dtstart=datetime(2024,8,29))",
        ):
            self.assertFalse(read(code)["candidates"])
        spec = self.first("rrulestr('DTSTART:20010101')")
        self.assertTrue(spec["construct"])
        row = engine.run(PACKAGE, spec, ["2.9.0.post0"])["releases"][0]
        self.assertEqual(row["result"], {"exception": "IndexError"})
        with self.assertRaises(ValueError):
            validate(PACKAGE, {**spec, "text": "FREQ=SECONDLY"})

    def test_calendar_scaling_and_fixed_calculations(self):
        for expression, side in (("2 * delta", "left"), ("delta * 2", "right")):
            spec = self.first("delta=relativedelta(days=1.25)\nprint(" + expression + ")")
            self.assertEqual(spec["scale"], {"side": side, "factor": 2})
            row = engine.run(PACKAGE, spec, ["2.9.0.post0"])["releases"][0]
            self.assertEqual(row["result"]["value"]["days"], 2)
        spec = self.first("from dateutil.easter import easter\nassert easter(2024).weekday() == 6")
        row = engine.run(PACKAGE, spec, ["2.9.0.post0"])["releases"][0]
        self.assertEqual(row["result"]["value"]["observed"], 6)
        spec = self.first(
            'from dateutil.tz import tzstr\ntzstr("EST5EDT,M3.2.0/2,M11.1.0/2").transitions(2024)'
        )
        self.assertEqual(spec["transitions"], 2024)
        row = engine.run(PACKAGE, spec, ["2.9.0.post0"])["releases"][0]
        self.assertEqual(len(row["result"]["value"]["transitions"]), 2)
        for text in (
            "tzstr('/tmp/timezone')",
            "tzstr(':file')",
            "tzstr('UTC',custom=True)",
            "tzstr('GMT').transitions(now())",
            "easter(12000)",
            "easter(2000,method=8)",
            "relativedelta(days=1) * 1000000",
        ):
            self.assertFalse(read(text)["candidates"])

    def test_recurrence_strings_cannot_bypass_bounds(self):
        for rule in (
            "FREQ=DAILY",
            "FREQ=DAILY;COUNT=25",
            "FREQ=DAILY;COUNT=1;count=15000",
            "FREQ=DAILY;INTERVAL=0;COUNT=3",
            "FREQ=DAILY;COUNT=1\nRRULE:FREQ=DAILY",
            "FREQ=DAILY;COUNT=1;BYDAY=99MO",
            "FREQ=SECONDLY;BYMONTH=1;COUNT=1",
            "FREQ=YEARLY;COUNT=1;BYMONTHDAY=0",
            "FREQ=DAILY;COUNT=2;BYDAY=MO;BYDAY=TU",
            "FREQ=DAILY;COUNT=2;WKST=8",
            "FREQ=DAILY;COUNT=1;UNTIL=20290101T000000Z",
            "FREQ=DAILY;COUNT=1;BYHOUR=30",
            "FREQ=DAILY;COUNT=1;UNSUPPORTED=1",
        ):
            with self.subTest(rule=rule):
                spec = {
                    "operation": "rrulestr",
                    "text": rule,
                    "options": {"dtstart": {"datetime": "2025-10-22T00:00:00"}},
                }
                with self.assertRaises(ValueError):
                    validate(PACKAGE, spec)
                self.assertFalse(read(f"rrulestr({rule!r},dtstart=datetime(2025,10,22))")["candidates"])
        for text in (
            "rrulestr('FREQ=DAILY;COUNT=2')",
            "rrulestr('DTSTART;TZID=My/Zone:20241201T010000\\nRRULE:FREQ=DAILY;COUNT=2')",
            "rrulestr('FREQ=DAILY;COUNT=2', dtstart=now(), tzids=lookup)",
            "rrulestr('FREQ=DAILY;COUNT=2', dtstart=date(2025,1,1)).after('today')",
        ):
            self.assertFalse(read(text)["candidates"])

    def test_reject_dynamic_or_host_dependent_inputs(self):
        with patch.object(engine, "run", side_effect=AssertionError):
            for text in (
                "parse(open('input.txt').read())",
                "parse(get_value())",
                "parse(f'{x}')",
                "x = '2025-01-03'\nx = download()\nparse(x)",
                "parse('2024-01-01',default=datetime.now())",
                "parse('March 1',tzinfos={'LOCAL':gettz('my/zone')})",
                "parse('2025-03-01',parserinfo=custom())",
                "parser.parse('2025', **kwargs)",
                "parser.parse('2025-04-01', tzinfos=callable)",
                "datetime(2024,2,3,tzinfo=ZoneInfo('example')) + relativedelta(days=1)",
                "list(rrule(DAILY,count=1))",
                "rrule(MONTHLY,dtstart=datetime(2024,3,1))",
                "rrule(DAILY,dtstart=datetime(2024,3,1),count=300)",
                "rrule(SECONDLY,dtstart=datetime(2024,3,1),count=1,bymonth=[1])",
                "rrulestr(read_file())",
                "parse = my_parse\nparse('abc')",
                "s = '2017'\ns += read_file()\nparse(s)",
                "s = '2017'\ns = bad = read_file()\nparse(s)",
                "del parse\nparse('abc')",
                "def parse(value): return value\nparse('abc')",
                "parse('2019',parserinfo={})",
                "parse('2019',default={'datetime':'2019-09-23T00:00:00'})",
                "rrule('DAILY',dtstart=date(2024,1,1),count=3)",
                "rrule(DAILY,dtstart=date(2024,1,1),count=3,byweekday=['TU'])",
                "from another import parse\nparse('2012/11/30')",
                "The expected output is `12/12/2024`",
                "Add support for new dates\nparse('1999-31-12')",
            ):
                with self.subTest(text=text):
                    self.assertEqual(read(text)["candidates"], [])

    def test_explicit_numeric_date_format(self):
        code = "parser.parse('2024-07-01 02:03:04').strftime('%Y-%m-%d %H:%M:%S')"
        spec = self.first(code)
        self.assertEqual(spec["format"], "%Y-%m-%d %H:%M:%S")
        row = engine.run(PACKAGE, spec, ["2.9.0.post0"])["releases"][0]
        self.assertEqual(row["result"]["value"]["formatted"], "2024-07-01 02:03:04")
        for fmt in ("%B", "%500Y", "%Z", "%Y" * 50, "bad", "%x", "%%"):
            with self.assertRaises(ValueError):
                validate(PACKAGE, {**spec, "format": fmt})
        self.assertFalse(read("parse('2025').strftime(read_pattern())")["candidates"])

    def test_inline_chains_and_numeric_type_distinctions(self):
        prefix = "The problem is parser.parse('2017-02-16')"
        self.assertEqual(self.first(prefix + ".year")["observe"], "year")
        self.assertEqual(self.first(prefix + ".weekday()")["observe"], "weekday")
        for suffix in (".unknown()", ".year.foo", "[0]", ".weekday(3)"):
            self.assertEqual(read(prefix + suffix)["candidates"], [])
        cases = read("relativedelta(days=1)\nrelativedelta(days=1.0)")["candidates"]
        self.assertEqual([type(c["spec"]["fields"]["days"]) for c in cases], [int, float])
        self.assertFalse(
            read("rrule(DAILY,datetime(2025,1,1,0,0,0,500000),until=datetime(2025,1,25))")["candidates"]
        )

    def test_display_failure_does_not_override_a_requested_field(self):
        text = "parse('2020-01-01T12:00:00+2500')"
        for readout in ("", ".year", ".isoformat()"):
            spec = self.first(text + readout)
            row = engine.run(PACKAGE, spec, ["2.9.0.post0"])["releases"][0]
            if readout == ".isoformat()":
                self.assertEqual(row["result"], {"exception": "ValueError"})
            else:
                value = row["result"]["value"]
                self.assertEqual(value["display_exception"], "ValueError")
                if readout:
                    self.assertEqual(value["observed"], 2020)

    def test_parser_options_and_wrappers_are_not_reassigned(self):
        for text in (
            "isoparse('2024-12-25',sep='T')",
            "isoparse(timestr='2024-12-25')",
            "isoparse(repr('2024-12-25'))",
            "parser.parser().parse('12/25/24', parserinfo=parserinfo())",
            "isoparser().isoparse('2020-03-04',sep='T')",
            "s='2001'\ns, x='2010', 0\nparse(s)",
            "z={'T':40}\nz['T']=50\nparse('2025-01-01 12:30 T',tzinfos=z)",
            "z={'T':40}\nz.update(dict(T=50))\nparse('2025-01-01 12:30 T',tzinfos=z)",
        ):
            with self.subTest(text=text):
                self.assertFalse(read(text)["candidates"])
        self.assertEqual(
            self.first("print(isoparser(sep='T').isoparse('2024-12-25'))")["options"], {"sep": "T"}
        )
        spec = self.first("date(9999,12,31) + relativedelta(days=1)")
        run = engine.run(PACKAGE, spec, ["2.7.0", "4.0.0"])
        self.assertTrue(all(r["result"] == {"exception": "OverflowError"} for r in run["releases"]))

    def test_specs_revalidated_after_serialization(self):
        base = {"operation": "parse", "text": "2024-01-01", "options": {}}
        for change in [
            {"operation": "gettz"},
            {"operation": []},
            {"text": None},
            {"text": "d" * 193},
            {"text": "\0now"},
            {"args": []},
            {"options": {"default": {"datetime": "yesterday"}}},
            {"options": {"dayfirst": 1}},
            {"options": {"parserinfo": {"other": True}}},
            {"options": {"tzinfos": {"tz": "host"}}},
            {"options": {"tzinfos": {"a": 366000}}},
            {"operation": "isoparse", "options": {"sep": "00"}},
            {"operation": "isoparse", "options": {"fuzzy": True}},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(PACKAGE, {**base, **change})
        rule = {
            "operation": "rrule",
            "start": {"date": "2025-01-01"},
            "frequency": "MONTHLY",
            "options": {"count": 2},
        }
        for extra in [
            {"byweekday": "x"},
            {"bymonthday": 0},
            {"byhour": False},
            {"count": True},
            {"bysetpos": 1},
            {"byminute": list(range(40))},
        ]:
            with self.assertRaises(ValueError):
                validate(PACKAGE, {**rule, "options": {**rule["options"], **extra}})
        for extra in [
            {"apply": "add"},
            {"base": {"date": "2024-01-01"}},
            {"fields": {"weekday": "DD"}},
            {"fields": {"days": 10**12}},
            {"fields": {"field": 0}},
        ]:
            with self.assertRaises(ValueError):
                validate(PACKAGE, {"operation": "relativedelta", "fields": {}, **extra})

    def test_build_and_other_package_versions(self):
        text = "python-dateutil==2.9.0.post0\nPython 3.12\nisoparse('2024-01-01')"
        self.assertEqual(read(text)["reported"]["version"], "2.9.0.post0")
        self.assertIsNone(read("Python 3.11.1 and pip 22.3")["reported"]["version"])
        self.assertIsNone(read(text + "\npython-dateutil==4.0.0")["reported"]["version"])

    def test_24_hour_end_of_day_with_real_packages(self):
        data = {
            "report": {
                "title": "ISO end of day",
                "body": "dateutil.parser.isoparse('2024-03-01T24:00:00Z')",
            }
        }
        item = service.plan(data)["candidates"][0]
        result = service.investigate({**data, "confirmed": True, "id": item["id"]})
        self.assertEqual(result["observed"], len(release_info(PACKAGE)))
        self.assertEqual(result["distinct"], 2)
        first = result["releases"][0]["result"]["value"]
        self.assertEqual(first["iso"], "2024-03-01T00:00:00+00:00")
        self.assertEqual(result["releases"][-1]["result"]["value"]["iso"], "2024-03-02T00:00:00+00:00")
        self.assertNotIn("decision", result)
        self.assertNotIn("report", json.loads(result["receipt"]))
        self.assertTrue(engine.replay(result["receipt"])["comparison"]["matches"])

    def test_real_fixed_default_calendar_and_recurrence(self):
        cases = [
            ("parse('Feb 15')", "iso", "2026-02-15T00:00:00"),
            ("parse('1995-02-12',default=datetime(2010,1,2,3))", "iso", "1995-02-12T03:00:00"),
            ("isoparser().parse_tzstr('+0200')", "offset_seconds", 7200),
            ("date(2024,1,31)+relativedelta(months=1)", "iso", "2024-02-29"),
            ("relativedelta(date(2024,1,31),date(2023,4,1))", "months", 9),
            (
                "rrule(MONTHLY,dtstart=date(2024,1,31),count=2)",
                "occurrences",
                ["2024-01-31T00:00:00", "2024-03-31T00:00:00"],
            ),
        ]
        for text, key, expected in cases:
            with self.subTest(text=text):
                spec = self.first(text)
                saved = deepcopy(spec)
                result = engine.run(PACKAGE, spec, ["2.7.0", "4.0.0"])
                self.assertEqual(result["observed"], 2)
                for row in result["releases"]:
                    self.assertEqual(row["result"]["value"][key], expected)
                self.assertEqual(spec, saved)
