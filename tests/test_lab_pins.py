"""Historical replay uses its own additional wheels, without extending upgrade policy."""

from __future__ import annotations

import email
import io
import re
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from zipfile import ZipFile

from scripts.fetch_examples import notices
from stillbroken.lab import pins
from stillbroken.lab.engine import run
from stillbroken.runner import _pins as original


class AdditionalPins(unittest.TestCase):
    def test_no_replacement_or_reordering(self):
        self.assertEqual(sum(map(len, original.PINS.values())), 25)
        self.assertEqual(sum(map(len, pins.EXTRA.values())), 67)
        self.assertEqual(sum(map(len, pins.PINS.values())), 92)
        for package in original.PACKAGES:
            rows = pins.release_info(package)
            self.assertEqual(
                [r for r in rows if r["version"] in original.PINS[package]], original.release_info(package)
            )
            order = [tuple(map(int, r["version"].split("."))) for r in rows]
            self.assertEqual(order, sorted(set(order)))
            for row in rows:
                self.assertEqual(row["sha256"], pins.PINS[package][row["version"]]["sha256"])
        with patch.dict(pins.EXTRA["click"], {"8.1.8": {"filename": "duplicate"}}):
            with self.assertRaisesRegex(ValueError, "replace"):
                pins._merged()
        with self.assertRaisesRegex(ValueError, "Unknown package"):
            pins.release_info("six")

    def test_historical_dependency_sets_are_explicit(self):
        for package, versions in original.PINS.items():
            for version in versions:
                self.assertEqual(
                    pins.dependencies(package, version), original.dependencies(package, version)
                )
        stack = (("ply", "3.11"), ("decorator", "5.2.1"), ("six", "1.17.0"))
        for version in ("1.4.3", "1.5.3"):
            self.assertEqual(pins.dependencies("jsonpath-ng", version), stack)
        self.assertEqual(pins.dependencies("jsonpath-ng", "1.6.0"), (("ply", "3.11"),))
        self.assertEqual(pins.dependencies("jsonpath-ng", "1.16.0"), ())
        self.assertEqual(pins.dependencies("pydash", "5.0.1"), ())
        self.assertEqual(pins.dependencies("pydash", "7.0.7"), (("typing-extensions", "4.15.0"),))
        with self.assertRaisesRegex(ValueError, "Unknown pinned"):
            pins.dependencies("pydash", "4.9.3")

    def test_legacy_click_requirements_fail_closed(self):
        rows = pins.release_info("click")
        self.assertEqual(rows[0]["version"], "3.3")
        self.assertTrue(all(row["compatible"] for row in rows[:8]))
        self.assertEqual(len(pins.release_info("markdown")), 16)
        dates = pins.release_info("python-dateutil")
        self.assertEqual(len(dates), 9)
        self.assertTrue(all(row["compatible"] for row in dates))
        self.assertEqual([r["version"] for r in dates][-4:], ["2.9.0", "2.9.0.post0", "3.0.0", "4.0.0"])
        self.assertFalse(pins._compatible("python-dateutil", "2.9.0", "!=3.11.*,>=2.7"))
        self.assertFalse(pins._compatible("click", "7.1.2", ">=2.7,!=3.12.*"))
        with patch.object(sys, "platform", "win32"):
            self.assertFalse(pins._compatible("click", "8.0.3", ">=3.6"))

    def test_allowlisted_pure_wheels_only(self):
        for package, versions in pins.EXTRA.items():
            for version, pin in versions.items():
                url = urlsplit(pin["url"])
                self.assertEqual(
                    (url.scheme, url.netloc, url.query, url.fragment),
                    ("https", "files.pythonhosted.org", "", ""),
                )
                self.assertEqual(url.path.rsplit("/", 1)[-1], pin["filename"])
                stem = package.replace("-", "_") + "-" + version
                self.assertIn(
                    pin["filename"].lower(), {stem + "-py3-none-any.whl", stem + "-py2.py3-none-any.whl"}
                )
                self.assertRegex(pin["sha256"], r"^[0-9a-f]{64}$")
                self.assertFalse(pin["yanked"])


@unittest.skipUnless(original.wheel_dir().exists(), "Fetch the offline example wheels first.")
class HistoricalExecution(unittest.TestCase):
    def test_extra_artifacts_and_notices(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(notices().encode("utf-8"), (root / "docs/example-notices.txt").read_bytes())
        for package, versions in pins.EXTRA.items():
            for version, pin in versions.items():
                path = original.wheel_dir() / pin["filename"]
                with self.subTest(package=package, version=version):
                    data = original.verified(path, pin)
                    with ZipFile(io.BytesIO(data)) as wheel:
                        (name,) = [n for n in wheel.namelist() if n.endswith(".dist-info/METADATA")]
                        metadata = email.message_from_bytes(wheel.read(name))
                        self.assertEqual(metadata["Name"].lower().replace("_", "-"), package)
                        self.assertEqual(metadata["Version"], version)
                        self.assertFalse(
                            any(
                                n.lower().endswith((".so", ".dll", ".exe", ".pyd"))
                                for n in wheel.namelist()
                            )
                        )
                        required = {
                            re.split(r"[ (<>=!~]", s, maxsplit=1)[0].lower().replace("_", "-")
                            for s in metadata.get_all("Requires-Dist", [])
                            if ";" not in s
                        }
                        self.assertEqual(required, {n for n, _ in pins.dependencies(package, version)})

    def test_each_added_version_completes_a_real_checked_measurement(self):
        examples = {
            "jsonpath-ng": {"operation": "find", "parser": "both", "path": "$.a", "data": {"a": 9}},
            "click": {"action": "runner", "runner": {}},
            "pydash": {"function": "chunk", "args": [[1, 2, 3], 2], "kwargs": {}},
        }
        for name, spec in examples.items():
            versions = [
                row["version"]
                for row in pins.release_info(name)
                if row["compatible"] and row["version"] in pins.EXTRA[name]
            ]
            result = run(name, spec, versions)
            self.assertEqual(result["observed"], len(versions))
            for row in result["releases"]:
                with self.subTest(package=name, version=row["version"]):
                    self.assertIsNone(row["error"])
                    value = row["result"]["value"]
                    if name == "jsonpath-ng":
                        for parser in ("core", "extended"):
                            self.assertEqual(value[parser]["matches"], [9])
                    elif name == "click":
                        self.assertEqual(value, {"constructed": True})
                    else:
                        self.assertEqual(value, [[1, 2], [3]])
