"""Exercise the launchers in a disposable app with a recording, browser-free entrypoint."""

from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from stat import S_IMODE
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from stillbroken.intake import MAX_TEXT
from workbench import __main__ as cli
from workbench import examples, service

ROOT = Path(__file__).resolve().parents[1]
START = "Launch Still Broken.command"
PICKER = "Open Python Project.command"


@unittest.skipUnless(Path("/bin/sh").is_file(), "Requires a POSIX shell")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.app = self.root / "App isn't in the working directory"
        self.first = self.root / "-Today's list [$1] $(exit 1) &"
        self.other = self.root / "other project"
        for folder in (
            self.app / "web/dist",
            self.app / "scripts",
            self.app / "workbench",
            self.first,
            self.other,
        ):
            folder.mkdir(parents=True)
        shutil.copyfile(ROOT / START, self.app / START)
        (self.app / "web/dist/index.html").touch()
        for name in ("fetch_wheels", "fetch_examples"):
            (self.app / "scripts" / f"{name}.py").write_text(
                "import sys\nassert sys.argv[1:] == ['--verify-only']\n", encoding="utf-8"
            )
        (self.app / "scripts/verify.py").write_text("print('verifier')\n", encoding="utf-8")
        (self.app / "workbench/__init__.py").touch()
        (self.app / "workbench/__main__.py").write_text(
            "import json, sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="utf-8"
        )
        self.apple = self.root / "fake picker"
        self.apple.write_text(
            """#!/bin/sh
cat >/dev/null
case "$#" in
  0) echo "$MODE" ;;
  *) case "$2" in
    *second*) echo "$SECOND" ;;
    *) echo "$FIRST" ;;
    esac ;;
esac
""",
            encoding="utf-8",
        )
        self.apple.chmod(0o700)
        picker = (ROOT / PICKER).read_text(encoding="utf-8")
        self.assertIn("/usr/bin/osascript", picker)
        (self.app / PICKER).write_text(
            picker.replace("/usr/bin/osascript", '"$PICKER_BIN"'), encoding="utf-8"
        )

    def launch(self, *args, command=START, status=0, **picker):
        env = dict(
            os.environ,
            PATH=os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"],
            CDPATH=str(self.other),
            PICKER_BIN=str(self.apple),
            FIRST=str(self.first),
            SECOND=str(self.other),
            MODE="",
        )
        env.update(picker)
        result = subprocess.run(
            ["/bin/sh", self.app / command, *args],
            cwd=self.root,
            env=env,
            capture_output=True,
            timeout=15,
            text=True,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout.strip().splitlines()

    def test_helpers_and_offline_readiness(self):
        (self.app / "web/dist/index.html").unlink()
        self.assertTrue(Path(self.launch("--python")[0]).is_file())
        self.launch("--check", status=1)
        (self.app / "web/dist/index.html").touch()
        self.assertIn("files are ready", self.launch("--check")[-1])
        self.assertEqual(self.launch("--verify")[-1], "verifier")
        (self.app / "scripts/fetch_wheels.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        self.launch("--check", status=1)

    def test_project_start_needs_the_ui_but_no_historical_downloads(self):
        for name in ("fetch_wheels", "fetch_examples"):
            (self.app / f"scripts/{name}.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        self.launch("--check", status=1)
        self.launch("--verify", status=1)
        self.launch(status=1)
        local = self.launch("--project", self.first.name, "--literal-only")
        self.assertEqual(
            json.loads(local[-1]), ["serve", "--project", str(self.first), "--literal-only", "--open"]
        )
        (self.app / "web/dist/index.html").unlink()
        self.launch("--project", self.first.name, status=1)

    def test_oversize_tables_remain_relative_to_the_checkout(self):
        args = [
            "--project",
            self.first.name,
            "--literal-table",
            "pkg/terms.py",
            "--dependency-wheel",
            "link.whl",
            "--literal-table",
            "pkg/data.py",
            "--render-tables",
        ]
        self.assertEqual(
            json.loads(self.launch(*args)[-1]),
            [
                "serve",
                "--literal-table",
                "pkg/terms.py",
                "--dependency-wheel",
                str(self.root / "link.whl"),
                "--literal-table",
                "pkg/data.py",
                "--render-tables",
                "--project",
                str(self.first),
                "--open",
            ],
        )
        for bad in (
            ("--literal-table", "pkg/terms.py"),
            ("--project", self.first.name, "--render-tables"),
            ("--project", self.first.name, "--literal-table", "--help"),
            ("--project", self.first.name, "--literal-table", "pkg/../file.py"),
            ("--project", self.first.name, "--literal-table", "pkg/data.py", "--wheel-modules-only"),
            ("--project", self.first.name, *(["--literal-table", "pkg/data.py"] * 4)),
        ):
            self.launch(*bad, status=2)

    def test_default_and_automated_modes(self):
        self.assertEqual(json.loads(self.launch()[-1]), ["serve", "--open"])
        self.assertEqual(json.loads(self.launch("--no-open")[-1]), ["serve", "--port", "0"])

    def test_pass_both_relative_paths_as_inert_arguments(self):
        actual = self.launch(
            "--no-open",
            "--project",
            self.first.name,
            "--against",
            self.other.name,
            "--backend",
            "podman",
            "--literal-only",
            command=PICKER,
        )
        self.assertEqual(
            json.loads(actual[-1]),
            [
                "serve",
                "--project",
                str(self.first),
                "--against",
                str(self.other),
                "--backend=podman",
                "--literal-only",
                "--port",
                "0",
            ],
        )

    def test_preserves_individual_wheels_and_explicit_version_opt_in(self):
        first = self.first / "a ' $(exit 1)\nwheel.whl"
        other = self.other / "lib.whl"
        actual = self.launch(
            "--dependency-wheel",
            str(first.relative_to(self.root)),
            "--project",
            self.first.name,
            "--version-files",
            "--distribution-metadata",
            "my_lib",
            "--wheel-modules-only",
            "--dependency-wheel",
            str(other),
            "--no-open",
        )
        self.assertEqual(
            json.loads(actual[-1]),
            [
                "serve",
                "--dependency-wheel",
                str(first),
                "--dependency-wheel",
                str(other),
                "--wheel-modules-only",
                "--version-files",
                "--distribution-metadata",
                "my_lib",
                "--project",
                str(self.first),
                "--port",
                "0",
            ],
        )

    def test_invalid_options_never_open_a_window(self):
        for args in (
            ("--base-ref", "HEAD"),
            ("--version-files",),
            ("--project", self.first.name, "--wheel-modules-only"),
            ("--wheel-modules-only", "--check"),
            ("--distribution-metadata", "my_lib"),
            ("--project", self.first.name, "--distribution-metadata", "--help"),
            ("--project", self.first.name, "--distribution-metadata", "a;echo"),
            (
                "--project",
                self.first.name,
                "--distribution-metadata",
                "a",
                "--distribution-metadata",
                "b",
            ),
            ("--version-files", "--check"),
            ("--dependency-wheel", "lib.whl"),
            ("--project", self.first.name, "--dependency-wheel", "lib.whl", "--against"),
            ("--project", self.first.name, "--dependency-wheel", "lib.whl", "--dependency-wheel"),
            ("--project", self.first.name, *(["--dependency-wheel", "lib.whl"] * 9)),
            ("--against", self.first.name),
            ("--project", ""),
            ("--project", self.first.name, "--against"),
            ("--project", "../missing"),
            ("--project", self.first.name, "--against", self.other.name, "--base-ref", "HEAD"),
            ("--check", "--no-open"),
            ("--no-open", "--python"),
            ("--unknown",),
        ):
            with self.subTest(args=args):
                self.assertEqual(self.launch(*args, status=2), [])

    def test_picker_branches_and_cancel(self):
        base = ["serve", "--project", str(self.first)]
        for mode, options in (
            ("git", ["--base-ref=HEAD"]),
            ("one", []),
            ("pair", ["--against", str(self.other)]),
        ):
            with self.subTest(mode=mode):
                result = self.launch(command=PICKER, MODE=mode)
                self.assertEqual(json.loads(result[-1]), [*base, *options, "--open"])
        for cancellation in ({"MODE": ""}, {"MODE": "git", "FIRST": ""}, {"MODE": "pair", "SECOND": ""}):
            self.assertEqual(self.launch(command=PICKER, **cancellation), [])


class WorkbenchCliTests(unittest.TestCase):
    def invoke(self, *flags):
        return cli.invoke(cli._parser().parse_args(list(flags)))

    def test_a_fresh_port_for_each_project_by_default(self):
        with patch.object(cli.server, "serve") as serve:
            self.invoke("serve", "--literal-only")
            self.assertEqual(serve.call_args.kwargs["port"], 8477)
            self.assertFalse(serve.call_args.kwargs["with_model"])
            self.assertTrue(serve.call_args.args[0].example)
            self.invoke("serve", "--project", str(examples.FIXTURES / "before"))
            self.assertEqual(serve.call_args.kwargs["port"], 0)
            self.assertFalse(serve.call_args.args[0].example)
            self.invoke("serve", "--port", "8192", "--open")
            self.assertEqual(serve.call_args.kwargs["port"], 8192)
            self.assertTrue(serve.call_args.kwargs["launch"])
            with self.assertRaises(ValueError):
                self.invoke("serve", "--port", "65536")
            with self.assertRaises(ValueError):
                self.invoke("serve", "--base-ref", "")
            self.assertEqual(serve.call_count, 3)

    def test_no_implicit_approval_or_empty_directory(self):
        for args in (("verify", "receipt.json", "--r"), ("serve", "--project", ""), ("serve", "--o")):
            with (
                self.subTest(args=args),
                redirect_stderr(StringIO()),
                self.assertRaises(SystemExit) as err,
            ):
                cli._parser().parse_args(args)
            self.assertEqual(err.exception.code, 2)

    def test_stdin_literals_and_size_limit(self):
        args = "analyze", "--literal-only"
        with patch.object(cli.model, "LocalModel") as model:
            with patch.object(sys, "stdin", StringIO(examples.REPORTS[0]["body"])):
                result, code = self.invoke(*args)
            self.assertEqual(code, 0)
            self.assertEqual(result["plan"]["expected"], {"status": "ok", "value": 30})
            with (
                patch.object(sys, "stdin", StringIO("example".ljust(MAX_TEXT + 1))),
                self.assertRaises(ValueError),
            ):
                self.invoke(*args)
            model.assert_not_called()

    def test_receipt_preview_never_executes_code_and_exports_are_private(self):
        spec = {
            "module": "shiftlog",
            "function": "elapsed_minutes",
            "args": ["23:45", "00:15"],
            "kwargs": {},
        }
        expected = {"status": "ok", "value": 30}
        project = service.open_project()
        observations = [{"status": "ok", "value": -1410}, expected] * 2
        replays = [
            {"status": "exception", "exception": "AssertionError"},
            {"status": "ok", "value": None},
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(cli.service, "open_project", return_value=project),
        ):
            receipt, test = Path(tmp) / "receipt.json", Path(tmp) / "test_time.py"
            flags = "check", "--call", "shiftlog.elapsed_minutes('23:45','00:15')", "--want", "30"
            with patch.object(cli.isolate, "run", side_effect=observations + replays):
                outcome, status = self.invoke(*flags, "--receipt", str(receipt), "--test", str(test))
            self.assertEqual(status, 0)
            self.assertEqual(outcome["receipt"]["spec"], spec)
            self.assertEqual(test.read_text(encoding="utf-8"), outcome["test"]["source"])
            for file in (receipt, test):
                self.assertEqual(S_IMODE(file.stat().st_mode) & 0o077, 0)
            with patch.object(cli.service, "execute") as execute:
                preview, code = self.invoke("verify", str(receipt))
                self.assertEqual((preview["stage"], code), ("preview", 0))
                with self.assertRaises(ValueError):
                    self.invoke(*flags, "--test", str(test))
                execute.assert_not_called()
                execute.return_value = outcome
                replayed, code = self.invoke("verify", str(receipt), "--run")
                self.assertEqual((replayed["replayed"], code), (True, 0))
                execute.assert_called_once()


if __name__ == "__main__":
    unittest.main()
