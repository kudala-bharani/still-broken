"""Single-use trusted bootstrap for a bounded package observation.

Only standard-library imports here. Both backends start this file under python
-IBS in a fresh process. No staged module enters sys.path before containment.
"""

from __future__ import annotations

import importlib
import inspect
import itertools
import json
import keyword
import math
import os
from pathlib import Path
import re
import sys

SPEC_BYTES = 16 * 1024
RESULT_BYTES = 32 * 1024
MAX_ITEMS = 128
MAX_DEPTH = 12
MAX_NODES = 2_048
MEMORY_BYTES = 384 * 1024 * 1024
CPU_SECONDS = 4
UNAVAILABLE = "Isolation unavailable."
UNSUPPORTED = "Unsupported return value."
IMPORT = "Package import failed."
SYMBOL = "Public symbol unavailable."
METHOD = "Public method unavailable."
ARGUMENTS = "Call arguments do not match."
CONSTRUCTOR = "Constructor failed."
RUNTIME = "Probe could not complete."
ERRORS = (IMPORT, RUNTIME, SYMBOL, METHOD, ARGUMENTS, CONSTRUCTOR, UNSUPPORTED)


def encode(value, limit=RESULT_BYTES) -> bytes:
    # A repeated reference to a large string must not cause a giant allocation
    # in the host while checking the byte budget of an otherwise small tree.
    output = bytearray()
    encoder = json.JSONEncoder(allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    for item in encoder.iterencode(value):
        output.extend(item.encode("utf-8"))
        _require(len(output) <= limit)
    return bytes(output)


def _require(condition):
    if not condition:
        raise ValueError("Invalid request.")


def _public(name, *, nested=False) -> bool:
    return (
        type(name) is str
        and len(name) <= 128
        and name.isascii()
        and name.isidentifier()
        and not name.startswith("__" if nested else "_")
        and not keyword.iskeyword(name)
    )


def _scalar(value, limit):
    if value is None or type(value) is bool:
        return value
    if type(value) is int:
        _require(value.bit_length() <= 53)
    elif type(value) is float:
        _require(math.isfinite(value))
    elif type(value) is str:
        _require(len(value) <= limit)
    else:
        raise ValueError("Unsupported type.")
    return value


def _input(value, depth=0, nodes=None):
    """Tuple and byte literals only. No expressions or object hooks."""
    if nodes is None:
        nodes = itertools.count()
    _require(depth <= MAX_DEPTH and next(nodes) < MAX_NODES)
    if type(value) in (list, dict):
        _require(len(value) <= MAX_ITEMS)
        if type(value) is list:
            return [_input(item, depth + 1, nodes) for item in value]
        if "$kind" in value:
            if value["$kind"] == "bytes":
                _require(set(value) == {"$kind", "hex"})
                raw = value["hex"]
                _require(type(raw) is str and len(raw) <= SPEC_BYTES)
                _require(re.fullmatch(r"(?:[0-9a-f]{2})*", raw))
                return bytes.fromhex(raw)
            _require(set(value) == {"$kind", "items"} and value["$kind"] == "tuple")
            _require(type(value["items"]) is list and len(value["items"]) <= MAX_ITEMS)
            return tuple(_input(item, depth + 1, nodes) for item in value["items"])
        _require(all(type(key) is str and len(key) <= SPEC_BYTES for key in value))
        return {key: _input(item, depth + 1, nodes) for key, item in value.items()}
    return _scalar(value, SPEC_BYTES)


def validate_spec(spec) -> None:
    """Validate the complete public call grammar, without importing the target."""
    _require(type(spec) is dict and len(spec) <= 8)
    required = {"module", "function", "args", "kwargs"}
    allowed = required | {"observe", "method", "method_args", "method_kwargs"}
    _require(required <= spec.keys() <= allowed)
    module = spec["module"]
    _require(type(module) is str and len(module) <= 512)
    package, *parts = module.split(".")
    _require(_public(package) and package not in sys.stdlib_module_names)
    for part in parts:
        _require(_public(part, nested=True))
    _require(_public(spec["function"]))
    if "method" in spec:
        _require(_public(spec["method"]))
    else:
        _require("method_args" not in spec and "method_kwargs" not in spec)
    for prefix in ("", "method_"):
        args, kwargs = spec.get(prefix + "args", []), spec.get(prefix + "kwargs", {})
        _require(type(args) is list and type(kwargs) is dict and len(kwargs) <= MAX_ITEMS)
        _require(all(map(_public, kwargs)))
        _input(args)
        _input(kwargs)
    if "observe" in spec:
        mode = spec["observe"]
        _require(type(mode) is str and len(mode) <= 133)
        _require(mode in ("str", "list", "sorted") or (mode.startswith("attr:") and _public(mode[5:])))
    encode(spec, SPEC_BYTES)


def _output(value, depth=0, nodes=None):
    """Preserve tuple/list, bytes/str and dict key types without arbitrary repr()."""
    if nodes is None:
        nodes = itertools.count()
    _require(depth <= MAX_DEPTH and next(nodes) < MAX_NODES)
    if type(value) is bytes:
        _require(len(value) <= RESULT_BYTES // 2)
        return {"$kind": "bytes", "hex": value.hex()}
    if type(value) not in (list, tuple, dict):
        return _scalar(value, RESULT_BYTES)
    _require(len(value) <= MAX_ITEMS)

    def child(item):
        return _output(item, depth + 1, nodes)

    if type(value) is dict:
        if "$kind" in value or any(type(key) is not str for key in value):
            return {"$kind": "dict", "items": [[child(k), child(v)] for k, v in value.items()]}
        _require(all(len(k) <= RESULT_BYTES for k in value))
        return {key: child(item) for key, item in value.items()}
    items = [child(item) for item in value]
    return items if type(value) is list else {"$kind": "tuple", "items": items}


class _UnsupportedObservation(ValueError):
    pass


def _observe(value, mode):
    if mode is None:
        return value
    if mode == "str":
        return str(value)
    if mode.startswith("attr:"):
        return getattr(value, mode[5:])
    try:
        iterator = iter(value)
    except TypeError:
        raise _UnsupportedObservation from None
    items = list(itertools.islice(iterator, MAX_ITEMS + 1))
    if len(items) > MAX_ITEMS:
        raise _UnsupportedObservation
    if mode == "sorted" and items:
        kind = type(items[0])
        if kind not in (bytes, bool, float, int, str) or not all(type(v) is kind for v in items):
            raise _UnsupportedObservation
        items.sort()
    return items


def _local(symbol, root: Path) -> bool:
    """Allow package re-exports, but never imported stdlib functions or classes."""
    if not (inspect.isfunction(symbol) or inspect.isclass(symbol) or inspect.ismethod(symbol)):
        return False
    filename = inspect.getfile(symbol)
    path = Path(os.path.abspath(filename))
    return path.suffix == ".py" and path.is_relative_to(root) and path.is_file()


def _call(function, args, kwargs):
    args, kwargs = _input(args), _input(kwargs)
    try:
        inspect.signature(function).bind(*args, **kwargs)
    except (TypeError, ValueError):
        return None, {"status": "error", "detail": ARGUMENTS}
    try:
        return function(*args, **kwargs), None
    except (OSError, ImportError, MemoryError, RecursionError):
        return None, {"status": "error", "detail": RUNTIME}
    except Exception as exc:
        name = type(exc).__name__
        if re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,79}", name):
            return None, {"status": "exception", "exception": name}
        return None, {"status": "error", "detail": RUNTIME}


def _measure(root: Path, spec: dict) -> dict:
    sys.path.append(str(root))
    try:
        module = importlib.import_module(spec["module"])
    except BaseException:
        return {"status": "error", "detail": IMPORT}
    try:
        target = root / spec["module"].replace(".", "/")
        _require(Path(module.__file__) in (target.with_suffix(".py"), target / "__init__.py"))
        function = vars(module)[spec["function"]]
        _require(_local(function, root))
        if "method" in spec:
            _require(inspect.isclass(function))
    except BaseException:
        return {"status": "error", "detail": SYMBOL}
    if "method" in spec:
        try:
            member = inspect.getattr_static(function, spec["method"])
            _require(inspect.isfunction(member) and _local(member, root))
        except BaseException:
            return {"status": "error", "detail": METHOD}
    value, error = _call(function, spec["args"], spec["kwargs"])
    if error:
        if "method" in spec and error["status"] == "exception":
            return {"status": "error", "detail": CONSTRUCTOR}
        return error
    if "method" in spec:
        try:
            _require(isinstance(value, function))
            method = getattr(value, spec["method"])
            _require(inspect.ismethod(method) and method.__self__ is value and _local(method, root))
        except BaseException:
            return {"status": "error", "detail": METHOD}
        value, error = _call(method, spec.get("method_args", []), spec.get("method_kwargs", {}))
        if error:
            return error
    try:
        observed = _observe(value, spec.get("observe"))
    except (_UnsupportedObservation, AttributeError):
        return {"status": "error", "detail": UNSUPPORTED}
    except (OSError, ImportError, MemoryError, RecursionError):
        return {"status": "error", "detail": RUNTIME}
    except Exception as exc:
        name = type(exc).__name__
        if re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,79}", name):
            return {"status": "exception", "exception": name}
        return {"status": "error", "detail": RUNTIME}
    try:
        result = {"status": "ok", "value": _output(observed)}
        encode(result)
        return result
    except BaseException:
        return {"status": "error", "detail": UNSUPPORTED}


def _macos(root: Path) -> None:
    """Enter Seatbelt in the single-threaded trusted bootstrap, before import."""
    import ctypes as c
    import errno
    import socket
    import sysconfig

    _require(sys.platform == "darwin")
    lib = Path(sysconfig.get_path("stdlib")).resolve(strict=True)
    _require(lib.name == f"python{sys.version_info.major}.{sys.version_info.minor}")
    profile = b"""
    (version 1)
    (deny default (with no-log))
    (allow file-read* (subpath (param "ROOT")) (subpath (param "LIB")))
    (allow file-map-executable (subpath (param "DYN")))
    (deny file-read* (subpath (param "SITE")))
    """
    # Parameters are bound by the OS. Paths never become profile syntax.
    params = (c.c_char_p * 9)(
        b"LIB",
        os.fsencode(lib),
        b"SITE",
        os.fsencode(lib / "site-packages"),
        b"DYN",
        os.fsencode(lib / "lib-dynload"),
        b"ROOT",
        os.fsencode(root),
        None,
    )
    install = c.CDLL("/usr/lib/libsandbox.dylib").sandbox_init_with_parameters
    install.argtypes = [c.c_char_p, c.c_uint64, c.POINTER(c.c_char_p), c.POINTER(c.c_char_p)]
    install.restype = c.c_int
    message = c.c_char_p()
    _require(install(profile, 0, params, c.byref(message)) == 0)

    # Verify a known-readable file outside the stage, a device write and a
    # loopback bind all get denied. These checks neither send nor receive data.
    for name, flags in ((root.parent / "request.json", os.O_RDONLY), (os.devnull, os.O_WRONLY)):
        try:
            os.close(os.open(name, flags))
        except OSError as exc:
            _require(exc.errno in (errno.EACCES, errno.EPERM))
        else:
            raise PermissionError
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
    except OSError as exc:
        _require(exc.errno in (errno.EACCES, errno.EPERM))
    else:
        raise PermissionError


def _mounts(inventory: str) -> None:
    """Decline extra image volumes, host paths or runtime-injected secrets."""
    metadata = {"/etc/hosts", "/etc/hostname", "/etc/resolv.conf", "/run/.containerenv"}
    virtual = {"sysfs", "proc", "devpts", "mqueue", "tmpfs", "devtmpfs", "cgroup2"}
    required = {"/", "/payload"}
    for line in inventory.splitlines():
        fields, info = line.split(" - ", 1)
        target = fields.split()[4]
        if target in required:
            required.remove(target)
        elif target not in metadata:
            _require(target.split("/")[1] in ("proc", "sys", "dev"))
            _require(info.split()[0] in virtual)
    _require(not required)


def _container(root: Path) -> None:
    """Check actual enforcement before importing any staged code (Linux v2)."""
    _require(sys.platform == "linux" and os.geteuid() == os.getegid() == 65534)
    _require(root == Path("/payload/source"))
    for path in (root, Path("/")):
        _require(os.statvfs(path).f_flag & os.ST_RDONLY)
    _mounts(Path("/proc/self/mountinfo").read_text())
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    _require(all(int(status[field], 16) == 0 for field in ("CapEff", "CapBnd", "CapPrm", "CapAmb")))
    _require(int(status["NoNewPrivs"]) == 1 and int(status["Seccomp"]) == 2)
    _require(all(device.name == "lo" for device in Path("/sys/class/net").iterdir()))
    cgroup = Path("/sys/fs/cgroup")
    _require(0 < int((cgroup / "memory.max").read_text()) <= MEMORY_BYTES)
    _require(0 < int((cgroup / "pids.max").read_text()) <= 32)
    quota, period = (cgroup / "cpu.max").read_text().split()
    _require(0 < int(quota) <= int(period))


def _contain(backend: str, root: Path) -> None:
    import resource

    _require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    limits = {
        resource.RLIMIT_CPU: CPU_SECONDS,
        resource.RLIMIT_NOFILE: 48,
        resource.RLIMIT_CORE: 0,
        resource.RLIMIT_FSIZE: 0,
        resource.RLIMIT_NPROC: 1,
    }
    if backend == "container":
        limits[resource.RLIMIT_AS] = MEMORY_BYTES
    for kind, cap in limits.items():
        _, hard = resource.getrlimit(kind)
        cap = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
        resource.setrlimit(kind, (cap, cap))
    if backend == "macos":
        _macos(root)
    elif backend == "container":
        _container(root)
    else:
        raise ValueError


def _main() -> None:
    # Suppress Python prints, native writes, warnings and tracebacks. Keep one
    # bounded result channel. Its contents are untrusted even on a clean exit.
    result_fd = os.dup(1)
    with open(os.devnull, "rb+") as sink:
        for fd in (0, 1, 2):
            os.dup2(sink.fileno(), fd)
    try:
        root = Path.cwd().resolve(strict=True)
        request = (root.parent / "request.json").read_bytes()
        _require(len(request) <= SPEC_BYTES)
        spec = json.loads(request)
        validate_spec(spec)
        os.environ.clear()
        os.environ.update({"TZ": "UTC", "LANG": "C.UTF-8"})
        _contain(sys.argv[1], root)
    except BaseException:
        response = {"status": "unavailable", "detail": UNAVAILABLE}
    else:
        try:
            response = _measure(root, spec)
        except BaseException:
            response = {"status": "error", "detail": RUNTIME}
    data = encode(response)
    while data:
        data = data[os.write(result_fd, data) :]
    # No package-defined exit handlers or background work after the observation.
    os._exit(0)


if __name__ == "__main__":
    _main()
