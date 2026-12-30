"""Protocol, resource and launch contracts. No OS sandbox or daemon required."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench import isolate, probe_worker as worker


FILES = {"sample.py": b"def echo(value):\n    return value\n"}
SPEC = {"module": "sample", "function": "echo", "args": [1], "kwargs": {}}
IMAGE = "sha256:" + "a" * 64


class ProtocolTests(unittest.TestCase):
    def test_public_grammar_and_nested_byte_tuple_literals(self):
        typed = {"$kind": "tuple", "items": [None, {"$kind": "bytes", "hex": "00ff"}]}
        spec = dict(
            SPEC,
            module="sample._core",
            args=[typed],
            method="take",
            method_args=[True],
            method_kwargs={"count": 4},
            observe="attr:total",
        )
        self.assertIsNone(isolate.validate_spec(spec))
        self.assertEqual(worker._input(typed), (None, b"\x00\xff"))
        self.assertEqual(worker._output(worker._input(typed)), typed)
        self.assertEqual(worker._input({"$kind": "bytes", "hex": ""}), b"")

    def test_no_expression_selector_private_member_or_untyped_python_values(self):
        invalid = [
            None,
            [],
            {},
            {"module": "sample"},
            dict(SPEC, code="something"),
            dict(SPEC, module="os.path"),
            dict(SPEC, module="sample.__init__"),
            dict(SPEC, module="_sample"),
            dict(SPEC, module="sample..sub"),
            dict(SPEC, module="sample/sub"),
            dict(SPEC, function="_hidden"),
            dict(SPEC, function="run()"),
            dict(SPEC, function="nested.method"),
            dict(SPEC, function="class"),
            dict(SPEC, method="__str__"),
            dict(SPEC, method_args=[]),
            dict(SPEC, method_kwargs={}),
            dict(SPEC, method="public", method_args=None),
            dict(SPEC, kwargs={"_secret": 1}),
            dict(SPEC, kwargs={1: 2}),
            dict(SPEC, observe="attr:__dict__"),
            dict(SPEC, observe="attr:a.b"),
            dict(SPEC, observe=None),
            dict(SPEC, observe="repr"),
            dict(SPEC, args=(1,)),
            dict(SPEC, args=[(1,)]),
            dict(SPEC, args=[b"abc"]),
            dict(SPEC, args=[float("nan")]),
            dict(SPEC, args=[float("inf")]),
            dict(SPEC, args=[2**53]),
            dict(SPEC, args=["\ud800"]),
            dict(SPEC, args=[{"$kind": "tuple", "items": {}}]),
            dict(SPEC, args=[{"$kind": "tuple", "items": [], "other": 1}]),
            dict(SPEC, args=[{"$kind": "dict", "items": []}]),
            dict(SPEC, args=[{"$kind": "bytes", "hex": "0"}]),
            dict(SPEC, args=[{"$kind": "bytes", "hex": "ab cd"}]),
            dict(SPEC, args=[{"$kind": "bytes", "hex": "AF"}]),
            dict(SPEC, args=[{"$kind": "bytes", "hex": "ab", "other": 1}]),
        ]
        for index, spec in enumerate(invalid):
            with self.subTest(case=index), self.assertRaises(ValueError):
                isolate.validate_spec(spec)

    def test_byte_depth_branch_and_node_budgets(self):
        cycle = []
        cycle.append(cycle)
        for args in (cycle, [0] * 129, [[1] * 128] * 20, ["🌍" * 4096], ["x" * 8192] * 128):
            with self.assertRaises(ValueError):
                isolate.validate_spec(dict(SPEC, args=args))

    def test_only_normalized_bounded_sources_get_staged(self):
        bad = [
            {},
            {"other.py": b""},
            {"sample.py": "text"},
            {"sample.py": b"\0"},
            {"sample.py": b"x" * (isolate.MAX_FILE_BYTES + 1)},
            {**FILES, "sample/__init__.py": b""},
            {**FILES, "SAMPLE.py": b""},
            {**FILES, **{f"p{i}.py": b"" for i in range(isolate.MAX_FILES)}},
            {**FILES, **{f"p{i}.py": b"a" * isolate.MAX_FILE_BYTES for i in range(17)}},
        ]
        for name in (
            "../item.py",
            "pkg/../item.py",
            "./item.py",
            "pkg//item.py",
            "/item.py",
            "a\\b.py",
            "__pycache__/item.py",
            "a.pyc",
            ".env",
            "a.so",
            "pkg-a.py",
            "a/" * 30 + "b.py",
        ):
            bad.append({**FILES, name: b""})
        with patch.object(isolate, "_stage") as stage, patch.object(isolate.subprocess, "Popen") as launch:
            for index, files in enumerate(bad):
                with self.subTest(case=index):
                    self.assertEqual(isolate.run(files, SPEC)["detail"], "Invalid snapshot.")
            stage.assert_not_called()
            launch.assert_not_called()

    def test_stage_is_a_copy_without_checkout_material(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = Path(tmp) / "payload"
            request = worker.encode(SPEC)
            files = {**FILES, "pkg/_core.py": b"pass"}
            self.assertTrue(isolate._stage(payload, files, request, True, lambda: None))
            staged = {str(p.relative_to(payload)): p for p in payload.rglob("*") if p.is_file()}
            self.assertEqual(
                staged.keys(),
                {"request.json", "probe_worker.py", "source/sample.py", "source/pkg/_core.py"},
            )
            self.assertEqual(staged["source/sample.py"].read_bytes(), FILES["sample.py"])
            self.assertEqual(staged["request.json"].read_bytes(), request)
            self.assertTrue(all(p.stat().st_mode & 0o777 == 0o444 for p in staged.values()))

    def test_reject_untrusted_result_fields_values_and_diagnostics(self):
        invalid = [
            b"",
            b"\xff",
            b"[]",
            b'{"status":"ok","value":0,"value":1}',
            b'{"status":"ok","value":NaN}',
            b'{"status":"ok","value":1e999}',
            b'{"status":"ok","value":"\\ud800"}',
            b'{"status":"ok","value":{"$kind":"type"}}',
            b'{"status":"ok","value":{"$kind":"bytes","hex":"0"}}',
            b'{"status":"error","detail":"private path"}',
            b'{"status":"exception","exception":"ValueError: private"}',
            b'{"status":"exception","exception":"ValueError","private":true}',
            json.dumps({"status": "ok", "value": [1] * 129}).encode(),
            json.dumps({"status": "ok", "value": "x" * worker.RESULT_BYTES}).encode(),
        ]
        for raw in invalid:
            self.assertEqual(isolate._response(raw), {"status": "error", "detail": worker.RUNTIME})
        for value in (None, 0.5, True, b"bytes", ("one", (2,)), {(1,): [False]}, {"$kind": "tuple"}):
            expected = {"status": "ok", "value": worker._output(value)}
            self.assertEqual(isolate._response(worker.encode(expected)), expected)

    def test_invalid_options_or_missing_isolation_never_start_a_process(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(isolate.subprocess, "Popen") as launch:
            for kwargs in (
                {"backend": "raw"},
                {"timeout": False},
                {"timeout": float("nan")},
                {"timeout": 0},
            ):
                self.assertEqual(isolate.run(FILES, SPEC, **kwargs)["detail"], "Invalid request.")
            self.assertEqual(isolate.run(FILES, SPEC, cancel=lambda: True)["status"], "cancelled")
            for name in ("docker", "podman"):
                self.assertEqual(isolate.run(FILES, SPEC, backend=name)["status"], "unavailable")
            with patch.object(isolate.sys, "platform", "linux"):
                self.assertFalse(isolate.available()["available"])
                self.assertEqual(isolate.run(FILES, SPEC, backend="macos")["status"], "unavailable")
            launch.assert_not_called()


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.proc = Mock(pid=12345)
        self.proc.stdout.fileno.return_value = 99
        self.enterContext(patch.object(isolate.subprocess, "Popen", return_value=self.proc))
        self.enterContext(patch.object(os, "set_blocking"))
        self.read = self.enterContext(patch.object(os, "read"))
        self.monitor = Mock(return_value=None)
        self.enterContext(patch.object(isolate, "_mac_monitor", return_value=self.monitor))
        self.stop = self.enterContext(patch.object(isolate, "_terminate"))

    def execute(self):
        return isolate._execute((["worker"], {}, None), Path("/unused"), lambda: None)

    def test_drain_reply_if_task_disappears_just_before_exit(self):
        self.proc.poll.side_effect = [None, 0]
        self.read.side_effect = [BlockingIOError, b'{"status":"ok","value":42}', b""]
        self.assertEqual(self.execute(), {"status": "ok", "value": 42})
        self.proc.wait.assert_called_once_with(timeout=0.03)
        self.stop.assert_not_called()

    def test_stop_unmonitorable_live_task(self):
        self.proc.poll.return_value = None
        self.read.side_effect = BlockingIOError
        self.proc.wait.side_effect = isolate.subprocess.TimeoutExpired("worker", 0.03)
        self.assertEqual(self.execute()["status"], "error")
        self.stop.assert_called_once()

    def test_stop_on_memory_or_thread_budget_without_waiting_for_exit(self):
        self.proc.poll.return_value = None
        self.read.side_effect = BlockingIOError
        self.monitor.return_value = False
        self.assertEqual(self.execute()["status"], "error")
        self.proc.wait.assert_not_called()
        self.stop.assert_called_once()

    def test_stop_oversized_output_before_parsing(self):
        self.read.return_value = b"x" * (worker.RESULT_BYTES + 1)
        self.assertEqual(self.execute()["status"], "error")
        self.stop.assert_called_once()


class ContainerLaunchTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(isolate.sys, "platform", "linux"))
        self.enterContext(patch.object(isolate, "_docker_socket", return_value="/run/docker.sock"))
        self.enterContext(
            patch.object(isolate.shutil, "which", side_effect=lambda name: "/usr/bin/" + name)
        )
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "STILLBROKEN_BOX_IMAGE": IMAGE,
                    "DOCKER_HOST": "tcp://remote.invalid",
                    "CONTAINER_HOST": "ssh://remote.invalid",
                    "HTTPS_PROXY": "private",
                    "TOKEN": "private",
                },
            )
        )
        self.payload = Path("/tmp/test stage/payload")

    def test_only_local_immutable_images_and_single_read_only_mount(self):
        for name in ("docker", "podman"):
            argv, env, cleanup = isolate._command(name, self.payload)
            self.assertNotIn("private", str(env))
            self.assertNotIn("remote.invalid", str((argv, env)))
            self.assertEqual(argv.count("--mount"), 1)
            self.assertIn(f"type=bind,src={self.payload},dst=/payload,ro", argv)
            for flag in (
                "--pull=never",
                "--read-only",
                "--network=none",
                "--ipc=none",
                "--cgroupns=private",
                "--cap-drop=ALL",
                "--user=65534:65534",
                "--security-opt=no-new-privileges",
                "--log-driver=none",
                "--pids-limit=32",
                "--cpus=1",
                "--memory=384m",
                "--memory-swap=384m",
                "--rm",
                "-IBS",
            ):
                self.assertIn(flag, argv)
            self.assertEqual(cleanup[-3:], ["rm", "--force", argv[argv.index("--name") + 1]])
            if name == "docker":
                self.assertIn("unix:///run/docker.sock", argv)
                self.assertIn(IMAGE, argv)
                self.assertEqual(env["DOCKER_CONFIG"], str(self.payload.parent))
            else:
                self.assertIn("--remote=false", argv)
                self.assertIn("--http-proxy=false", argv)
                self.assertIn("--read-only-tmpfs=false", argv)
                self.assertIn(IMAGE.split(":")[1], argv)

    def test_no_tag_remote_endpoint_or_ambiguous_mount(self):
        self.assertIsNone(isolate._command("docker", Path("/tmp/mount,unsafe")))
        with patch.object(isolate, "_docker_socket", return_value=None):
            self.assertIsNone(isolate._command("docker", self.payload))
        for image in ("", "python:latest", "registry.invalid/local@" + IMAGE, "sha256:abc", IMAGE.upper()):
            with patch.dict(os.environ, {"STILLBROKEN_BOX_IMAGE": image}):
                self.assertIsNone(isolate._command("docker", self.payload))

    def test_container_refuses_additional_mounts(self):
        root = "11 12 0:1 / / ro - overlay root ro\n"
        payload = "13 14 8:1 /somewhere /payload ro - ext4 device ro\n"
        proc = "15 16 0:3 / /proc rw - proc proc rw\n"
        worker._mounts(root + payload + proc)
        for inventory in (root, payload, root + payload * 2):
            with self.assertRaises(ValueError):
                worker._mounts(inventory)
        for target in ("/run/secrets", "/home", "/payload/source", "/dev/extra", "/proc/extra"):
            with self.assertRaises(ValueError):
                worker._mounts(root + payload + payload.replace("/payload", target))

    def test_container_checks_actual_limits_before_import(self):
        root = Path("/payload/source")
        status = "CapEff: 0\nCapPrm: 0\nCapBnd: 0\nCapAmb: 0\nNoNewPrivs: 1\nSeccomp: 2"
        files = {
            "status": status,
            "memory.max": str(worker.MEMORY_BYTES),
            "mountinfo": "11 12 0:1 / / ro - overlay root ro\n13 14 8:1 /somewhere /payload ro - ext4 device ro",
            "pids.max": "32",
            "cpu.max": "1 1",
        }
        devices = [Path("lo")]
        self.enterContext(patch.object(Path, "read_text", lambda path: files[path.name]))
        self.enterContext(patch.object(Path, "iterdir", lambda _: iter(devices)))
        self.enterContext(patch.object(os, "geteuid", return_value=65534))
        self.enterContext(patch.object(os, "getegid", return_value=65534))
        flags = SimpleNamespace(f_flag=os.ST_RDONLY)
        self.enterContext(patch.object(os, "statvfs", return_value=flags))
        worker._container(root)
        for key, value in (
            ("memory.max", "max"),
            ("pids.max", "33"),
            ("cpu.max", "2 1"),
            ("status", status.replace("CapEff: 0", "CapEff: 1")),
            ("status", status.replace("NoNewPrivs: 1", "NoNewPrivs: 0")),
            ("status", status.replace("Seccomp: 2", "Seccomp: 0")),
        ):
            with patch.dict(files, {key: value}), self.assertRaises(ValueError):
                worker._container(root)
        devices.append(Path("eth0"))
        with self.assertRaises(ValueError):
            worker._container(root)
        devices.pop()
        flags.f_flag = 0
        with self.assertRaises(ValueError):
            worker._container(root)
