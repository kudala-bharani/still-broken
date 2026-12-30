"""Regression checks using synthetic inputs and the public sample metadata."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import unittest

if __package__:
    from . import screen, verify
else:
    import screen
    import verify


class SamplingTests(unittest.TestCase):
    def test_inner_whitespace_and_case_change_digests(self):
        text = "First\n\nSecond\r\nLine"
        expected = sha256(text.encode()).hexdigest()
        self.assertEqual(screen.fingerprint(" First ", " Second\r\nLine\t"), expected)
        self.assertNotEqual(screen.fingerprint("First", "Second\nLine"), expected)
        self.assertNotEqual(screen.fingerprint("first", "Second\r\nLine"), expected)
        self.assertEqual(screen.fingerprint("First", None), screen.fingerprint("First", " "))

    def test_limits_and_withholding(self):
        self.assertFalse(screen.withhold("Valid", None))
        self.assertTrue(screen.withhold("A" * 513, ""))
        self.assertTrue(screen.withhold("Abcd", "x" * 31_977))
        self.assertTrue(screen.withhold("Report", "Embedded\0byte"))
        self.assertTrue(screen.withhold("Report", "Security advisory"))
        self.assertTrue(screen.withhold("Report", "Cryptography"))
        self.assertFalse(screen.withhold("Report", "Hashable tuple"))

    def test_explicit_references_keep_first_occurrence(self):
        slug = "demo/package"
        body = "Fixes #7. Resolves DEMO/package#5. Closes other/package#3. See #6. Fixed #7."
        self.assertEqual(screen.references(slug, "Closes #8", body), [8, 7, 5])

    def test_frozen_archive_and_manifest(self):
        groups = verify.verify()
        self.assertEqual([group["selected"] for group in groups.values()], [72, 10, 25])

    def test_bad_metadata_fails_even_before_scoring(self):
        data = verify.read("manifest.json")["groups"]["A"]
        first = data["rows"][0]
        collisions = (
            ({(first["repo"], first["number"])}, set()),
            (set(), {first["sha256"]}),
        )
        for ids, hashes in collisions:
            with self.assertRaises(ValueError):
                verify.check_group("A", data, ids, hashes)
        for field, value in (
            ("url", "file:///example"),
            ("created_at", verify.CUTOFF),
            ("sha256", data["rows"][1]["sha256"]),
            ("title", "Undisclosed"),
        ):
            changed = deepcopy(data)
            changed["rows"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify.check_group("A", changed, set(), set())
        changed = deepcopy(data)
        changed["rows"][0], changed["rows"][1] = changed["rows"][1], changed["rows"][0]
        with self.assertRaises(ValueError):
            verify.check_group("A", changed, set(), set())

    def test_local_replay_rejects_edits_missing_ids_and_prs(self):
        key = dict(repo="demo/package", number=1, created_at="2001-02-03T04:05:06Z")
        expected = [dict(key, skip=False, sha256=screen.fingerprint("Valid", None))]
        issue = dict(key, title="Valid", body=None)
        self.assertEqual(verify.compare(expected, [issue]), 1)
        for records in ([], [issue, issue], [dict(issue, title="Edited")], [dict(issue, pull_request={})]):
            with self.assertRaises(ValueError):
                verify.compare(expected, records)
        self.assertEqual(verify.compare([dict(expected[0], skip=True)], []), 0)
        with self.assertRaises(ValueError):
            verify.compare([dict(expected[0], skip=True)], [issue])


if __name__ == "__main__":
    unittest.main()
