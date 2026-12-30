"""Host side of one local, fail-closed package measurement.

There is deliberately no direct Python backend. See docs/repository-isolation.md
for the OS boundaries, required configuration and remaining trust assumptions.
"""

from __future__ import annotations

from collections.abc import Mapping
import ctypes
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time

from . import probe_worker as worker

validate_spec = worker.validate_spec
MAX_FILES = 2_000
MAX_BYTES = 16 * 1024 * 1024
MAX_FILE_BYTES = 1024 * 1024
_BACKENDS = ("auto", "macos", "docker", "podman")
_TIMEOUT = {"status": "timeout", "detail": "Probe exceeded its time limit."}
_CANCELLED = {"status": "cancelled", "detail": "Probe cancelled."}
_UNAVAILABLE = {"status": "unavailable", "detail": worker.UNAVAILABLE}
_FAILURE = {"status": "error", "detail": worker.RUNTIME}
_ENV = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin", "TZ": "UTC", "LANG": "C"}
_WORKER = Path(worker.__file__).resolve()


def _source_files(files: Mapping, module: str) -> dict[str, bytes]:
    if not isinstance(files, Mapping) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError
    sources, seen = {}, set()
    total = 0
    for path, data in files.items():
        if type(path) is not str or len(path) > 768 or not path.endswith(".py"):
            raise ValueError
        parts = path[:-3].split("/")
        if len(parts) > 28 or any(not part.isidentifier() or len(part) > 128 for part in parts):
            raise ValueError
        key = path[:-3].removesuffix("/__init__").casefold()
        if key in seen or "__pycache__" in parts or len(sources) >= MAX_FILES:
            raise ValueError
        if type(data) is not bytes or len(data) > MAX_FILE_BYTES or b"\x00" in data:
            raise ValueError
        total += len(data)
        if total > MAX_BYTES:
            raise ValueError
        seen.add(key)
        sources[path] = data
    target = module.replace(".", "/")
    if target + ".py" not in sources and target + "/__init__.py" not in sources:
        raise ValueError
    return sources


def _stage(payload: Path, sources: dict[str, bytes], request: bytes, container: bool, stop) -> bool:
    # The parent temporary directory is mode 0700. Only this child, never the
    # checkout or its metadata, is made traversable by the container user.
    root = payload / "source"
    root.mkdir(parents=True)
    paths = {payload, root}
    for path, data in sources.items():
        if stop():
            return False
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(data)
        if container:
            dest.chmod(0o444)
            folder = dest.parent
            while folder not in paths:
                paths.add(folder)
                folder = folder.parent
    (payload / "request.json").write_bytes(request)
    if container:
        for directory in paths:
            directory.chmod(0o755)
        (payload / "request.json").chmod(0o444)
        (payload / "probe_worker.py").write_bytes(_WORKER.read_bytes())
        (payload / "probe_worker.py").chmod(0o444)
    return True


def _docker_socket():
    for path in (
        Path("/var/run/docker.sock"),
        Path(f"/run/user/{os.getuid()}/docker.sock"),
        Path.home() / ".docker/run/docker.sock",
    ):
        if path.is_socket():
            return str(path)
    return None


def _backend(name):
    if name != "auto":
        return name
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "linux" and not (shutil.which("docker") and _docker_socket()):
        return "podman" if shutil.which("podman") else "docker"
    return "docker"


def _command(backend: str, payload: Path):
    """Return an argv, an allowlisted environment and a per-run cleanup argv."""
    if backend == "macos":
        if sys.platform != "darwin" or sys.implementation.name != "cpython":
            return None
        return [sys.executable, "-IBS", "-X", "utf8", str(_WORKER), "macos"], dict(_ENV), None

    image = os.environ.get("STILLBROKEN_BOX_IMAGE", "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        return None
    if sys.platform not in ("linux", "darwin") or any(c in str(payload) for c in ',"\r\n'):
        return None
    cli = shutil.which(backend)
    if not cli or not os.path.isabs(cli):
        return None
    env = dict(_ENV)
    if backend == "docker":
        socket = _docker_socket()
        if not socket:
            return None
        # Ignore remote contexts, desktop config, proxy injection and credentials.
        prefix = [cli, "--host", "unix://" + socket]
        env["HOME"] = env["DOCKER_CONFIG"] = str(payload.parent)
        options = []
    elif backend == "podman" and sys.platform == "linux":
        prefix = [cli, "--remote=false"]
        env["HOME"] = str(Path.home())
        env["XDG_RUNTIME_DIR"] = f"/run/user/{os.getuid()}"
        image = image.removeprefix("sha256:")
        options = ["--http-proxy=false", "--read-only-tmpfs=false", "--image-volume=ignore"]
    else:
        return None
    name = "stillbroken-" + secrets.token_hex(16)
    argv = [
        *prefix,
        "run",
        "--rm",
        "--name",
        name,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--ipc=none",
        "--cgroupns=private",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--log-driver=none",
        "--no-healthcheck",
        "--pids-limit=32",
        "--memory=384m",
        "--memory-swap=384m",
        "--cpus=1",
        *options,
        "--mount",
        f"type=bind,src={payload},dst=/payload,ro",
        "--workdir=/payload/source",
        "--entrypoint=/usr/local/bin/python3",
        image,
        "-IBS",
        "-X",
        "utf8",
        "/payload/probe_worker.py",
        "container",
    ]
    return argv, env, [*prefix, "rm", "--force", name]


def _mac_monitor():
    """Darwin lacks a hard address-space limit. Observe resident bytes and threads."""
    info = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo
    info.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    info.restype = ctypes.c_int
    buf = ctypes.create_string_buffer(128)

    def within_limits(pid):
        # Darwin <sys/proc_info.h>, PROC_PIDTASKINFO, struct proc_taskinfo.
        if info(pid, 4, 0, buf, len(buf)) < 96:
            return None
        rss = struct.unpack_from("=Q", buf, 8)[0]
        threads = struct.unpack_from("=i", buf, 84)[0]
        return rss <= worker.MEMORY_BYTES and threads <= 32

    return within_limits


def _unique(pairs):
    data = dict(pairs)
    if len(pairs) != len(data):
        raise ValueError
    return data


def _observation(value, depth=0):
    """Verify the result grammar in the parent too. At most 32 KiB ever read."""
    if depth > worker.MAX_DEPTH:
        return False

    def valid(child):
        return _observation(child, depth + 1)

    if type(value) is list:
        return len(value) <= worker.MAX_ITEMS and all(map(valid, value))
    if type(value) is dict:
        if "$kind" not in value:
            return len(value) <= worker.MAX_ITEMS and all(map(valid, value.values()))
        if value["$kind"] == "bytes":
            return (
                set(value) == {"$kind", "hex"}
                and type(value["hex"]) is str
                and re.fullmatch(r"(?:[0-9a-f]{2})*", value["hex"]) is not None
            )
        items = value.get("items")
        if set(value) != {"$kind", "items"} or type(items) is not list or len(items) > worker.MAX_ITEMS:
            return False
        if value["$kind"] == "tuple":
            return all(map(valid, items))
        return value["$kind"] == "dict" and all(
            type(pair) is list and len(pair) == 2 and all(map(valid, pair)) for pair in items
        )
    return (
        value is None
        or type(value) in (str, bool)
        or (type(value) is int and value.bit_length() <= 53)
        or (type(value) is float and math.isfinite(value))
    )


def _response(raw: bytes) -> dict:
    # A package shares its worker interpreter. No worker message, log text,
    # traceback, filename or extra field is trusted as a diagnostic.
    try:
        if not raw or len(raw) > worker.RESULT_BYTES:
            return _FAILURE
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if type(data) is not dict or len(data) != 2:
            return _FAILURE
        status = data["status"]
        if (
            status == "ok"
            and _observation(data["value"])
            and len(worker.encode(data)) <= worker.RESULT_BYTES
        ):
            return data
        if status == "exception" and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", data["exception"]):
            return data
        if status == "error" and data["detail"] in worker.ERRORS:
            return data
        if data == _UNAVAILABLE:
            return _UNAVAILABLE
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    return _FAILURE


def _terminate(proc, cleanup, env):
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            # Darwin can reject a signal to an already exiting process group.
            # A live direct child must still be stopped before cleanup.
            try:
                proc.wait(timeout=0.03)
            except subprocess.TimeoutExpired:
                proc.kill()
        proc.wait(timeout=1)
    if cleanup:
        # The engine may outlive the CLI. Never target a user-supplied name.
        try:
            subprocess.run(
                cleanup,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass


def _execute(command, root, stop):
    argv, env, cleanup = command
    monitor = None if cleanup else _mac_monitor()
    proc = subprocess.Popen(
        argv,
        env=env,
        cwd=root,
        close_fds=True,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    result = bytearray()
    clean = False
    try:
        fd = proc.stdout.fileno()
        os.set_blocking(fd, False)
        while not (reason := stop()):
            try:
                chunk = os.read(fd, worker.RESULT_BYTES + 1 - len(result))
            except BlockingIOError:
                chunk = None
            if chunk:
                result.extend(chunk)
                if len(result) > worker.RESULT_BYTES:
                    return _FAILURE
                continue
            code = proc.poll()
            if code is not None:
                if chunk is None:
                    # One more read after process exit to avoid a write/poll race.
                    try:
                        result.extend(os.read(fd, worker.RESULT_BYTES + 1 - len(result)))
                    except BlockingIOError:
                        return _FAILURE
                if code == 0:
                    clean = True
                    return _response(bytes(result))
                if code in (-signal.SIGXCPU, 128 + signal.SIGXCPU):
                    return _TIMEOUT
                return _UNAVAILABLE if cleanup and code in (125, 126, 127) else _FAILURE
            if monitor:
                within_limits = monitor(proc.pid)
                if within_limits is False:
                    return _FAILURE
                if within_limits is None:
                    # On Darwin the task can disappear before waitpid reports
                    # exit. Drain its reply after reaping it. Fail closed for a
                    # live child that cannot be monitored.
                    try:
                        proc.wait(timeout=0.03)
                    except subprocess.TimeoutExpired:
                        return _FAILURE
                    continue
            time.sleep(0.01)
        return reason
    finally:
        proc.stdout.close()
        if not clean:
            _terminate(proc, cleanup, env)


def run(files: Mapping[str, bytes], spec: dict, *, backend="auto", timeout=6.0, cancel=None) -> dict:
    """Perform exactly one observation in a new worker or decline to execute."""
    started = time.monotonic()
    chosen = "none"

    def finish(result):
        return dict(result, backend=chosen, duration_ms=round((time.monotonic() - started) * 1000))

    def stop():
        if cancel is not None:
            try:
                if cancel():
                    return _CANCELLED
            except Exception:
                return _CANCELLED
        if time.monotonic() >= deadline:
            return _TIMEOUT
        return None

    try:
        if type(backend) is not str or backend not in _BACKENDS:
            raise ValueError
        if type(timeout) not in (int, float) or not 0 < timeout <= 60:
            raise ValueError
        deadline = started + timeout
        if reason := stop():
            return finish(reason)
        validate_spec(spec)
        request = worker.encode(spec)
    except (ValueError, TypeError, RecursionError):
        return finish({"status": "error", "detail": "Invalid request."})
    try:
        sources = _source_files(files, spec["module"])
    except (ValueError, TypeError, RuntimeError):
        return finish({"status": "error", "detail": "Invalid snapshot."})
    try:
        chosen = _backend(backend)
        with tempfile.TemporaryDirectory(prefix="stillbroken-box-") as tmp:
            payload = Path(tmp).resolve() / "payload"
            command = _command(chosen, payload)
            if command is None:
                return finish(_UNAVAILABLE)
            if not _stage(payload, sources, request, chosen != "macos", stop):
                return finish(stop() or _CANCELLED)
            result = stop() or _execute(command, payload / "source", stop)
        return finish(result)
    except (AttributeError, OSError, RuntimeError, subprocess.SubprocessError, ValueError):
        return finish(_UNAVAILABLE)


def available(*, backend="auto") -> dict:
    """Run a harmless in-box canary. Finding a binary alone is insufficient."""
    check = run(
        {"stillbrokencheck.py": b"def probe():\n    return True\n"},
        {"module": "stillbrokencheck", "function": "probe", "args": [], "kwargs": {}},
        backend=backend,
    )
    ready = check["status"] == "ok" and check["value"] is True
    return {
        "available": ready,
        "backend": check["backend"],
        "detail": "Isolated probe verified." if ready else worker.UNAVAILABLE,
    }
