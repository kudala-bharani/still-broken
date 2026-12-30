"""Group D checks use neutral metadata, synthetic reports and invented archives only."""

from hashlib import sha256
import io
import json
import os
import sys
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from benchmarks.followup import archives, expected, inputs, precise, structured
from benchmarks.repository.sampling import screen


class NeutralInputs(TestCase):
    def test_frozen_order_and_membership_offline(self):
        with (
            mock.patch.object(inputs.request, "build_opener", side_effect=AssertionError),
            mock.patch.object(inputs, "_read_file", side_effect=AssertionError),
        ):
            items = inputs.rows()
        self.assertEqual([r["case"] for r in items], [f"D{i:02}" for i in range(1, 23)])
        self.assertEqual(len({r["repo"] for r in items}), 11)
        self.assertEqual(len({r["base"] for r in items}), 22)
        self.assertEqual(len({r["sha256"] for r in items}), 22)
        for row, base in zip(items, inputs._pinned("bases.json"), strict=True):
            self.assertEqual(set(row), inputs.sampling.FIELDS | {"case", "base"})
            self.assertEqual({key: row[key] for key in base}, base)

    def test_changed_public_artifacts_rejected_before_selection(self):
        for name in inputs.PINS:
            with (
                self.subTest(name=name),
                mock.patch.dict(inputs.PINS, {name: "0" * 64}),
                self.assertRaisesRegex(ValueError, "Changed group D"),
            ):
                inputs.rows()

    def test_order_and_prior_collisions_are_independent_checks(self):
        manifest = inputs._pinned("manifest.json")
        bases = inputs._pinned("bases.json")
        row = manifest["rows"][0]
        checks = [
            ({(row["repo"], row["number"])}, set(), set()),
            (set(), {row["sha256"]}, set()),
            (set(), set(), {manifest["repositories"][0]["repository_id"]}),
        ]
        for excluded in checks:
            with self.assertRaises(ValueError):
                inputs._ordered(manifest, bases, excluded)
        bases[0], bases[1] = bases[1], bases[0]
        with self.assertRaises(ValueError):
            inputs._ordered(manifest, bases, (set(), set(), set()))


class Workspace(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))


class SyntheticReports(Workspace):
    def setUp(self):
        super().setUp()
        self.alt = self.root / "reports.json"
        issue = {"repo": "example/demo", "number": 7, "created_at": "2025-01-01T00:00:00Z"}
        self.raw = {**issue, "title": "Synthetic issue", "body": None, "extra": "discard"}
        row = {**issue, "case": "D01", "sha256": screen.fingerprint(self.raw["title"], None), "skip": False}
        self.enterContext(mock.patch.object(inputs, "rows", return_value=[row]))
        self.result = {"D01": {"title": "Synthetic issue", "body": ""}}

    def test_runtime_digest_then_fingerprint(self):
        runtime = self.root / "transfer/private/runtime.json"
        runtime.parent.mkdir(parents=True)
        runtime.write_text(json.dumps([self.raw]))
        with self.assertRaisesRegex(ValueError, "Runtime packet changed"):
            inputs.reports(self.root)
        with mock.patch.object(inputs, "RUNTIME", sha256(runtime.read_bytes()).hexdigest()):
            self.assertEqual(inputs.reports(self.root), self.result)
        runtime.write_text(json.dumps([dict(self.raw, title="Different issue")]))
        with (
            mock.patch.object(inputs, "RUNTIME", sha256(runtime.read_bytes()).hexdigest()),
            self.assertRaisesRegex(ValueError, "Issue text changed"),
        ):
            inputs.reports(self.root)

    def test_alternate_array_drops_metadata_and_accepts_github_urls(self):
        remote = dict(self.raw, html_url="https://github.com/Example/Demo/issues/7")
        remote.pop("repo")
        for row in (self.raw, remote):
            self.alt.write_text(json.dumps([row]))
            self.assertEqual(inputs.reports(self.root, self.alt), self.result)

    def test_rejects_missing_duplicate_edited_pull_request_and_linked_files(self):
        for raw in (
            [],
            [self.raw, self.raw],
            [dict(self.raw, body="changed")],
            [dict(self.raw, pull_request={})],
        ):
            self.alt.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                inputs.reports(self.root, self.alt)
        self.alt.write_text(json.dumps([self.raw]))
        alias = self.root / "alias"
        alias.symlink_to(self.alt)
        with self.assertRaisesRegex(ValueError, "ordinary file"):
            inputs.reports(self.root, alias)
        alias.unlink()
        os.link(self.alt, alias)
        with self.assertRaisesRegex(ValueError, "ordinary file"):
            inputs.reports(self.root, self.alt)


def archive(prefix, *entries, comment=None):
    data = io.BytesIO()
    headers = {"comment": comment} if comment else {}
    with tarfile.open(fileobj=data, mode="w:gz", pax_headers=headers) as tar:
        for path, value in entries:
            member = tarfile.TarInfo(f"{prefix}/{path}")
            member.mode = 0o777
            if value in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                member.type = value
                member.linkname = "../outside"
                tar.addfile(member)
            else:
                member.size = len(value)
                tar.addfile(member, io.BytesIO(value))
    return data.getvalue()


class ArchiveStaging(Workspace):
    def setUp(self):
        super().setUp()
        base = inputs._pinned("bases.json")[0]
        self.repo, self.sha = base["repo"], base["base"]
        self.target = inputs.location(self.root, self.repo, self.sha)
        self.prefix = f"{self.target.name}-{self.sha}"
        self.url = f"https://codeload.github.com/{self.repo}/tar.gz/{self.sha}"
        self.open = self.enterContext(mock.patch.object(inputs.request, "build_opener")).return_value.open
        self.source = ("pkg/item.py", b"raise RuntimeError('must never run')\n")

    def response(self, data, url=None):
        stream = io.BytesIO(data)
        stream.status = 200
        stream.url = url or self.url
        stream.getheader = lambda key: str(len(data))
        self.open.return_value = stream

    def download(self):
        return archives.download(inputs, self.root, self.repo, self.sha)

    def test_explicit_gzip_reader_and_identical_first_parent_indexes(self):
        for provider in (inputs, expected, precise, structured):
            base = provider._pinned("bases.json")[0]
            repo, sha = base["repo"], base["base"]
            with self.subTest(provider=provider.__name__), TemporaryDirectory() as temp:
                root = Path(temp)
                target = provider.location(root, repo, sha)
                data = archive(f"{target.name}-{sha}", self.source, comment=sha)
                url = f"https://codeload.github.com/{repo}/tar.gz/{sha}"
                self.response(data, url=url)
                with mock.patch.object(archives.gzip, "GzipFile", wraps=archives.gzip.GzipFile) as opened:
                    self.assertEqual(archives.download(provider, root, repo, sha), target)
                self.assertEqual(opened.call_args.kwargs["mode"], "rb")
                self.assertEqual((target / self.source[0]).read_bytes(), self.source[1])
                with self.assertRaises(ValueError):
                    archives.download(provider, root, repo, "f" * 40)
                if sys.version_info[:2] == (3, 12):
                    # Exercise the historical downloader unchanged on the study runtime.
                    self.response(data, url=url)
                    prior = provider.download(root / "reference", repo, sha)
                    for name in ("archive.sha256", "index.sha256"):
                        self.assertEqual(
                            (target.parent / name).read_bytes(), (prior.parent / name).read_bytes()
                        )
                    self.assertEqual((prior / self.source[0]).read_bytes(), self.source[1])

    def test_only_regular_python_files_and_verified_cache(self):
        data = archive(
            self.prefix,
            self.source,
            ("hard.py", tarfile.LNKTYPE),
            ("soft.py", tarfile.SYMTYPE),
            ("hidden/.skip.py", b"ignored"),
            ("docs.txt", b"ignored"),
            ("too_large.py", bytes(512 * 1024 + 1)),
            comment=self.sha,
        )
        self.assertEqual(inputs.snapshots.python_files(data, self.sha), dict([self.source]))
        self.response(data)
        self.assertEqual(self.download(), self.target)
        self.assertEqual(self.download(), self.target)
        self.open.assert_called_once_with(self.url, timeout=45)
        path = self.target / self.source[0]
        self.assertEqual([p for p in self.target.rglob("*") if p.is_file()], [path])
        self.assertFalse(path.stat().st_mode & 0o111)
        self.assertEqual(
            (self.target.parent / "archive.sha256").read_text(), sha256(data).hexdigest() + "\n"
        )
        path.write_text("x = 1\n")
        with self.assertRaisesRegex(ValueError, "Cached index changed"):
            self.download()

    def test_large_non_source_payload_uses_bounded_disk_staging(self):
        data = archive(self.prefix, ("fixture.dat", bytes(inputs.snapshots.LIMIT + 1)), self.source)
        self.response(data)
        self.assertEqual(self.download(), self.target)
        self.assertFalse((self.target / "fixture.dat").exists())

    def test_no_partial_tree_after_oversize_wrong_root_traversal_duplicate_or_redirect(self):
        good = archive(self.prefix, self.source)
        for limit in ("MAX_DOWNLOAD", "MAX_EXPANDED"):
            self.response(good)
            with mock.patch.object(inputs, limit, 1), self.assertRaises(ValueError):
                self.download()
        for data in (
            archive("different-" + self.sha, self.source),
            archive(self.prefix, self.source, comment="1" * 40),
            archive(self.prefix, self.source, ("../oops.py", b"pass")),
            archive(self.prefix, self.source, self.source),
            archive(self.prefix, ("only.py", tarfile.LNKTYPE)),
            good[:-3],
        ):
            self.response(data)
            with self.assertRaises((ValueError, FileExistsError, EOFError)):
                self.download()
        self.response(good, "https://example.org")
        with self.assertRaisesRegex(ValueError, "Unexpected archive"):
            self.download()
        with self.assertRaises(ValueError):
            inputs._NoRedirect().redirect_request()
        self.assertEqual(list((self.root / "trees").iterdir()), [])

    def test_cached_links_and_workspace_links_fail_closed(self):
        (self.root / "trees").symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.download()
        (self.root / "trees").unlink()
        self.response(archive(self.prefix, self.source))
        self.download()
        path = self.target / "alias.py"
        os.link(self.target / self.source[0], path)
        with self.assertRaises(ValueError):
            self.download()
        path.unlink()
        path.symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.download()

    def test_pin_gate_before_any_network_or_filesystem_work(self):
        fake = "a" * 40
        for repo, sha, override in (
            ("example/demo", self.sha, None),
            ("../demo", self.sha, None),
            (self.repo, "../", (self.repo, "../")),
            (self.repo, fake, None),
            (self.repo, fake, (self.repo, self.sha)),
            (self.repo, self.sha, ("example/demo", self.sha)),
        ):
            with self.assertRaises(ValueError):
                archives.download(inputs, self.root, repo, sha, merge_pin=override)
        self.open.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_synthetic_external_pair_is_passed_only_to_the_pinned_endpoint(self):
        fake = "a" * 40
        with mock.patch.object(archives, "_stage", side_effect=ValueError("synthetic stop")) as stage:
            with self.assertRaisesRegex(ValueError, "synthetic stop"):
                archives.download(inputs, self.root, self.repo, fake, merge_pin=(self.repo, fake))
        self.assertEqual(stage.call_args.args[0], f"https://codeload.github.com/{self.repo}/tar.gz/{fake}")
        self.open.assert_not_called()
