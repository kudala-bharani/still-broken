"""Read-only revision tests. All Git writes create isolated, disposable test fixtures."""

from collections import Counter
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from workbench import git_tree, index


def _fixture(root, object_format="sha1"):
    root.mkdir()
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(root.parent),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "test@localhost",
        "GIT_COMMITTER_EMAIL": "test@localhost",
    }

    def git(*args):
        return (
            subprocess.check_output(
                ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", *args],
                cwd=root,
                env=env,
                stderr=subprocess.DEVNULL,
            )
            .decode()
            .strip()
        )

    git("init", "--template=", "-b", "main", "--object-format=" + object_format)
    package = root / "src" / "books"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("from .amount import total\n")
    code = package / "amount.py"
    code.write_text("def total(price): return price\n")
    code.chmod(0o755)
    (root / "test_amount.py").write_text(
        "from books import total\ndef test_price(): assert total(2) == 2\n"
    )
    (root / "credentials.py").write_text("value = 'excluded by path'")
    (root / "fixtures").mkdir()
    (root / "fixtures" / "untrusted.py").write_text("def trap(): pass")
    (root / "shortcut.py").symlink_to("src/books/amount.py")
    (root / ".gitattributes").write_text("*.py filter=never diff=never\n")
    git("add", "--all")
    git("commit", "-m", "initial")
    old = git("rev-parse", "HEAD")
    git("branch", "release/one", old)
    git("tag", "-a", "v1.0", old, "-m", "release")
    code.write_text("def total(price, fee=0): return price + fee\n")
    git("add", "--all")
    git("update-index", "--add", "--cacheinfo", "160000," + old + ",external")
    git("commit", "-m", "fee")
    new = git("rev-parse", "HEAD")
    git("pack-refs", "--all", "--prune")
    git("repack", "-a", "-d")
    return old, new


def _inventory(root):
    return {
        f.relative_to(root): (f.lstat().st_mtime_ns, f.read_bytes())
        for f in root.rglob("*")
        if not f.is_symlink() and f.is_file()
    }


@unittest.skipUnless(Path("/usr/bin/git").is_file() and hasattr(os, "O_NOFOLLOW"), "Requires system Git")
class GitSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="stillbroken-git-fixture-")
        cls.addClassCleanup(folder.cleanup)
        cls.template = Path(folder.name) / "template"
        cls.old, cls.new = _fixture(cls.template)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="stillbroken-refs-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "project with spaces"
        shutil.copytree(self.template, self.root, symlinks=True)
        self.meta = self.root / ".git"

    def test_packed_branches_annotated_tag_history_and_abbreviated_id(self):
        for ref, expected in (
            ("HEAD", self.new),
            ("refs/heads/main", self.new),
            ("HEAD~1", self.old),
            ("release/one", self.old),
            ("v1.0", self.old),
            (self.old[:10], self.old),
            (self.new, self.new),
        ):
            with self.subTest(revision=ref):
                snapshot, resolved = git_tree.scan_ref(self.root, ref)
                self.assertEqual(resolved, expected)
                self.assertEqual(set(snapshot.files), {"books/__init__.py", "books/amount.py"})
                self.assertEqual(snapshot.symbols[0]["aliases"], ["books.total"])
                self.assertEqual(snapshot.info()["tests"], 1)
                self.assertEqual(snapshot.info()["skipped"]["symlink"], 1)
                if expected == self.new:
                    self.assertEqual(snapshot.info()["skipped"]["submodule"], 1)
                self.assertEqual(b"fee" in snapshot.files["books/amount.py"], expected == self.new)

    def test_worktree_independence_and_shared_snapshot_digest(self):
        snapshot, _ = git_tree.scan_ref(self.root, "main")
        self.assertEqual(snapshot.digest, index.scan(self.root).digest)
        code = self.root / "src/books/amount.py"
        code.write_text("raise RuntimeError('working copy')\n")
        (self.root / "local.py").write_text("def local(): pass")
        unchanged, _ = git_tree.scan_ref(self.root, "HEAD")
        self.assertEqual(snapshot.digest, unchanged.digest)
        self.assertNotEqual(snapshot.digest, index.scan(self.root).digest)

    def test_git_config_hooks_attributes_replacements_and_inherited_env_are_ignored(self):
        sentinel = self.root.parent / "unexpected"
        (self.meta / "config").write_text(
            f'[core]\n\tfsmonitor = {sentinel}\n[filter "never"]\n\tsmudge = touch {sentinel}\n'
            f'[diff "never"]\n\ttextconv = touch {sentinel}\n[malformed\n'
        )
        hook = self.meta / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\ntouch '" + str(sentinel) + "'\n")
        hook.chmod(0o755)
        replaced = self.meta / "refs" / "replace"
        replaced.mkdir()
        (replaced / self.new).write_text(self.old + "\n")
        before = _inventory(self.root)
        inherited = {
            "GIT_DIR": "/nonexistent",
            "GIT_OBJECT_DIRECTORY": "/nonexistent",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": "/nonexistent",
            "GIT_TRACE": str(sentinel),
            "GIT_CONFIG_GLOBAL": str(self.meta / "config"),
            "PATH": "/nonexistent",
        }
        with patch.dict(os.environ, inherited):
            snapshot, resolved = git_tree.scan_ref(self.root, "HEAD")
        self.assertEqual(resolved, self.new)
        self.assertIn(b"fee", snapshot.files["books/amount.py"])
        self.assertEqual(_inventory(self.root), before)
        self.assertFalse(sentinel.exists())

    def test_unsafe_revisions_are_rejected_before_git(self):
        with patch.object(git_tree, "_git") as run:
            for revision in (
                "",
                None,
                "--help",
                "-p",
                "HEAD@{1}",
                "HEAD^",
                "HEAD~1001",
                "HEAD:src/a.py",
                "release//x",
                "v1..2",
                "refs/remotes/origin/main",
                "a/b.lock",
                "a/.b",
                "a\nb",
                "text; ls",
                "HEAD && true",
                "a\x00b",
                "../outside",
                "a" * 200,
            ):
                with self.subTest(revision=revision), self.assertRaises(ValueError):
                    git_tree.scan_ref(self.root, revision)
            run.assert_not_called()

    def test_detached_head_and_ambiguous_names(self):
        (self.meta / "HEAD").write_text(self.new + "\n")
        tag = self.meta / "refs" / "tags" / "main"
        tag.parent.mkdir(exist_ok=True)
        tag.write_text(self.old + "\n")
        with self.assertRaisesRegex(ValueError, "both a branch"):
            git_tree.scan_ref(self.root, "main")
        self.assertEqual(git_tree.scan_ref(self.root, "refs/tags/main")[1], self.old)
        self.assertEqual(git_tree.scan_ref(self.root, "HEAD")[1], self.new)
        with self.assertRaisesRegex(ValueError, "unavailable locally"):
            git_tree.scan_ref(self.root, "HEAD~2")

    def test_non_root_bare_pointer_and_symlink_metadata_are_rejected(self):
        pointer = self.root.parent / "pointer"
        pointer.mkdir()
        (pointer / ".git").write_text(f"gitdir: {self.meta}\n")
        link = self.root.parent / "link"
        link.symlink_to(self.root, target_is_directory=True)
        for path in (self.root / "src", self.meta, pointer, link):
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                git_tree.scan_ref(path, "HEAD")
        head = self.meta / "HEAD"
        head.rename(self.root / "outside")
        head.symlink_to(self.root / "outside")
        with self.assertRaises(ValueError):
            git_tree.scan_ref(self.root, "HEAD")

    def test_object_store_alternates_and_symlinks_are_rejected(self):
        alternate = self.meta / "objects" / "info" / "alternates"
        alternate.parent.mkdir(exist_ok=True)
        alternate.write_text("/outside/objects")
        with self.assertRaisesRegex(ValueError, "alternate"):
            git_tree.scan_ref(self.root, "main")
        alternate.unlink()
        (self.meta / "objects" / "extra").symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "regular files"):
            git_tree.scan_ref(self.root, "main")

    def test_bounded_tree_output_deadline_and_snapshot_byte_limit(self):
        with patch.object(git_tree, "_MAX_TREE_BYTES", 10):
            with self.assertRaisesRegex(ValueError, "read budget"):
                git_tree.scan_ref(self.root, "HEAD")
        with patch.object(git_tree, "_MAX_SECONDS", 0):
            with self.assertRaisesRegex(ValueError, "time limit"):
                git_tree.scan_ref(self.root, "HEAD")
        with patch.object(index, "MAX_BYTES", 1):
            snapshot, _ = git_tree.scan_ref(self.root, "HEAD")
            self.assertTrue(snapshot.info()["truncated"])
            self.assertEqual(snapshot.info()["skipped"]["total_bytes"], 3)
            self.assertFalse(snapshot.files)

    def test_unsafe_git_tree_names_and_wrong_blob_bytes_are_rejected(self):
        oid = self.new.encode()
        head = b"100644 blob " + oid + b" 1\t"
        paths = (b"../file.py", b"/outside.py", b"a/./b.py", b"bad\xff.py", b"a\nb.py", b"valid.py")
        data = b"".join(head + path + b"\0" for path in paths)
        skipped = Counter()
        candidates = git_tree._tree(data, skipped)
        self.assertEqual(candidates, {"valid.py": (oid, 1)})
        self.assertEqual(sum(skipped.values()), 5)
        with patch.object(git_tree, "_git", return_value=oid + b" blob 1\nx\n"):
            with self.assertRaisesRegex(ValueError, "integrity"):
                git_tree._blobs({}, candidates, ("valid.py",), 1.0)

    def test_sha256_object_store_when_supported(self):
        repo = self.root.parent / "sha256"
        try:
            old, _ = _fixture(repo, "sha256")
        except subprocess.CalledProcessError:
            self.skipTest("System Git lacks SHA-256 repository support")
        snapshot, resolved = git_tree.scan_ref(repo, "v1.0")
        self.assertEqual(len(resolved), 64)
        self.assertEqual(resolved, old)
        self.assertEqual(snapshot.symbols[0]["signature"], "total(price)")
