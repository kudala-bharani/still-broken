"""Checks for the independent F setup diagnostic. No downloads or project execution."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmarks.followup import wheel_study as study


def fake_release(name):
    version = study.VERSIONS[name]
    wheel = name.replace("-", "_") + "-" + version + "-py3-none-any.whl"
    return {
        "info": {"name": name, "version": version},
        "urls": [
            {
                "packagetype": "bdist_wheel",
                "yanked": False,
                "filename": wheel,
                "size": 4,
                "digests": {"sha256": hashlib.sha256(b"mock").hexdigest()},
                "url": "https://files.pythonhosted.org/packages/aa/bb/" + "c" * 60 + "/" + wheel,
            }
        ],
    }


class WheelStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lock = study.verify_lock()
        cls.card = study._json(study.CARD, study.CARD_HASH)

    def test_public_denominators_without_private_files_or_workers(self):
        with (
            patch.object(study, "_archive", side_effect=AssertionError),
            patch.object(study, "_download", side_effect=AssertionError),
            patch.object(study.predicates, "run", side_effect=AssertionError),
        ):
            n = study.verify(self.card, self.lock)
        self.assertEqual((n["reports"], n["proposals"], n["blocked"], n["expected"]), (32, 19, 10, 3))
        self.assertEqual((n["wheels"], n["rejected"], n["workers"]), (11, 6, 18))
        self.assertEqual(n["ready"] + n["rejected_wheel"] + n["no_bundle"], n["blocked"])
        self.assertEqual((n["both_stable"], n["tests_run"], n["fail_pass"]), (1, 1, 0))

    def test_rejected_files_never_count_as_optional(self):
        data = deepcopy(self.card)
        data["metadata"]["accepted"]["mdurl"] = False
        with self.assertRaisesRegex(ValueError, "Unsupported bundle"):
            study.verify(data, self.lock)
        data = deepcopy(self.card)
        del data["metadata"]["setup"]["F18"]
        with self.assertRaisesRegex(ValueError, "selection"):
            study.verify(data, self.lock)

    def test_observations_and_tests_must_agree(self):
        for changes in (
            {"tests": ["fail", "pass"]},
            {"tests": []},
            {"expected": None},
            {"probes": 2},
            {"statuses": [["error", "error"]] * 2},
            {"observations": [["import", "import"]] * 2},
            {"raw": "private input"},
        ):
            with self.subTest(change=tuple(changes)), self.assertRaises(ValueError):
                data = deepcopy(self.card)
                data["measurements"]["F19"].update(changes)
                study.totals(self.lock, data["metadata"], data["measurements"])

    def test_snapshot_identity_and_complete_accounting(self):
        data = deepcopy(self.card)
        data["metadata"]["setup"]["F13"]["assisted"] = data["metadata"]["setup"]["F13"]["original"]
        with self.assertRaisesRegex(ValueError, "snapshot"):
            study.verify(data, self.lock)
        data = deepcopy(self.card)
        del data["measurements"]["F28"]
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            study.verify(data, self.lock)

    def test_release_identity_and_approved_host(self):
        data = fake_release("mdurl")
        info, url = study._release("mdurl", data)
        self.assertTrue(url.endswith(info["filename"]))
        for wrong in (
            url.replace("https://", "http://"),
            url.replace("files.pythonhosted.org", "pypi.org"),
            url.replace("files.pythonhosted.org", "files.pythonhosted.org.invalid"),
            url + "?redirect=1",
            url.replace("/aa/", "/../"),
        ):
            with self.subTest(url=wrong), self.assertRaises(ValueError):
                study._url_path(wrong, info["filename"])
        data["urls"][0]["yanked"] = True
        with self.assertRaises(ValueError):
            study._release("mdurl", data)
        with (
            patch.object(study, "HTTPSConnection", side_effect=AssertionError),
            self.assertRaises(ValueError),
        ):
            study._download("example.invalid", "/", 80)

    def test_invalid_download_is_not_staged(self):
        name = next(iter(study.VERSIONS))
        data = fake_release(name)
        info, _ = study._release(name, data)
        with (
            TemporaryDirectory() as folder,
            patch.object(study, "_download", side_effect=[json.dumps(data).encode(), b"oops"]),
            self.assertRaisesRegex(ValueError, "hash mismatch"),
        ):
            try:
                study.fetch(Path(folder), {name: info})
            finally:
                self.assertFalse((Path(folder) / info["filename"]).exists())

    def test_an_existing_first_run_cannot_be_overwritten(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(study.sys, "platform", "darwin"),
            patch.object(study.platform, "python_version", return_value=self.lock["python"]),
            patch.object(study.predicates, "run", side_effect=AssertionError),
        ):
            (Path(folder) / "wheel-study" / "first").mkdir(parents=True)
            with self.assertRaises(FileExistsError):
                study.run(Path(folder), self.lock, {}, {"F13": ()})
