"""Private JSONL bridge for two pinned stock frameworks. Launch via adapters.compare only."""

from __future__ import annotations

import ctypes
import errno
import hashlib
from importlib import metadata
import json
import logging
import os
from pathlib import Path
import resource
import socket
import sys
import sysconfig
from types import SimpleNamespace

_FRAME = 256 * 1024
_PACKAGES = {"aider": ("aider-chat", "0.86.2"), "mini": ("mini-swe-agent", "3.1.0")}


def _audit(event, args):
    if event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.fork", "os.forkpty"}:
        raise FileNotFoundError(errno.ENOENT, "Commands disabled")
    if event.startswith("socket.") or event in {"urllib.Request", "webbrowser.open"}:
        raise PermissionError(errno.EPERM, "Offline")


def _contain():
    if sys.platform != "darwin" or not (
        sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
    ):
        raise PermissionError
    venv = Path(sys.executable).parent.parent.resolve(strict=True)
    stdlib = Path(sysconfig.get_path("stdlib")).resolve(strict=True)
    site = (venv / "lib" / stdlib.name / "site-packages").resolve(strict=True)
    if (
        not site.is_relative_to(venv)
        or stdlib.name != f"python{sys.version_info.major}.{sys.version_info.minor}"
    ):
        raise PermissionError
    for key, value in (
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_CPU, 20),
        (resource.RLIMIT_NOFILE, 128),
        (resource.RLIMIT_NPROC, 1),
    ):
        _, hard = resource.getrlimit(key)
        cap = value if hard == resource.RLIM_INFINITY else min(hard, value)
        resource.setrlimit(key, (cap, cap))

    # No read access to the checkout, regular home, shell or global packages.
    # The parent sends the evidence packet only after these restrictions pass.
    profile = b"""
    (version 1)
    (deny default (with no-log))
    (allow file-read* (subpath (param "LIB")) (subpath (param "PACKAGES"))
                      (subpath (param "EMPTY")) (subpath "/usr/lib")
                      (subpath "/System/Library") (subpath "/usr/share/zoneinfo")
                      (literal "/dev/urandom"))
    (deny file-read* (subpath (param "GLOBAL")))
    (allow file-map-executable (subpath (param "LIB")) (subpath (param "PACKAGES"))
                               (subpath "/usr/lib") (subpath "/System/Library"))
    (allow sysctl-read)
    """
    params = (ctypes.c_char_p * 9)(
        b"LIB",
        os.fsencode(stdlib.parent),
        b"PACKAGES",
        os.fsencode(site),
        b"EMPTY",
        os.fsencode(Path.cwd()),
        b"GLOBAL",
        os.fsencode(stdlib / "site-packages"),
        None,
    )
    install = ctypes.CDLL("/usr/lib/libsandbox.dylib").sandbox_init_with_parameters
    pointers = ctypes.POINTER(ctypes.c_char_p)
    install.argtypes = [ctypes.c_char_p, ctypes.c_uint64, pointers, pointers]
    install.restype = ctypes.c_int
    message = ctypes.c_char_p()
    if install(profile, 0, params, ctypes.byref(message)) != 0:
        raise PermissionError
    for path, flags in ((__file__, os.O_RDONLY), (os.devnull, os.O_WRONLY)):
        try:
            os.close(os.open(path, flags))
        except OSError as error:
            if error.errno not in (errno.EPERM, errno.EACCES):
                raise
        else:
            raise PermissionError
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.EACCES):
            raise
    else:
        raise PermissionError

    sys.addaudithook(_audit)
    # -S prevents executable .pth startup hooks. Import only this venv after confinement.
    sys.path.append(str(site))
    logging.disable(logging.CRITICAL)


class _Channel:
    def __init__(self):
        self.reader = os.fdopen(os.dup(0), "rb")
        self.writer = os.fdopen(os.dup(1), "wb")
        with open(os.devnull, "rb+") as sink:
            for fd in (0, 1, 2):
                os.dup2(sink.fileno(), fd)

    def send(self, packet):
        raw = (
            json.dumps(packet, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode() + b"\n"
        )
        if len(raw) > _FRAME:
            raise ValueError
        self.writer.write(raw)
        self.writer.flush()

    def receive(self):
        data = self.reader.readline(_FRAME + 1)
        if len(data) > _FRAME or not data.endswith(b"\n"):
            raise ValueError
        return json.loads(data)

    def complete(self, messages):
        plain = [{"role": item["role"], "content": item["content"]} for item in messages]
        self.send({"kind": "model", "messages": plain})
        return self.receive()

    def step(self, raw):
        self.send({"kind": "step", "raw": raw})
        return self.receive()


def _mini(channel, *, system, task, steps):
    from minisweagent.agents.default import DefaultAgent

    class PipeModel:
        config = {}
        context_window = 12288

        def get_template_vars(self, **kwargs):
            return {}

        def serialize(self):
            return {}

        def format_message(self, **message):
            return message

        def query(self, messages, **kwargs):
            text = channel.complete(messages)["text"]
            return {
                "role": "assistant",
                "content": text,
                "extra": {"cost": 0.0, "actions": [{"raw": text}]},
            }

        def format_observation_messages(self, message, outputs, template_vars=None):
            (observation,) = outputs
            if observation["finished"]:
                return [
                    {"role": "exit", "content": "", "extra": {"exit_status": "Submitted", "submission": ""}}
                ]
            return [{"role": "user", "content": observation["feedback"]}]

    class ReadOnlyEnvironment:
        config = {}

        def get_template_vars(self, **kwargs):
            return {}

        def serialize(self):
            return {}

        def execute(self, action, cwd=""):
            if cwd or set(action) != {"raw"}:
                raise ValueError
            return channel.step(action["raw"])

    # Only these constant strings are Jinja templates. Report text is always data.
    agent = DefaultAgent(
        PipeModel(),
        ReadOnlyEnvironment(),
        system_template="{{ protocol }}",
        instance_template="{{ task }}",
        step_limit=steps,
        cost_limit=0,
        context={"context_class": "full"},
        output_path=None,
    )
    result = agent.run(task=task, protocol=system)
    return {"Submitted": "ok", "LimitsExceeded": "step_limit"}[result["exit_status"]]


def _aider(channel, *, system, task, steps):
    from aider.coders import Coder
    from aider.io import InputOutput
    from aider.models import Model

    class PipeModel(Model):
        def get_model_info(self, model):
            return {"max_input_tokens": 12288, "input_cost_per_token": 0, "output_cost_per_token": 0}

        def validate_environment(self):
            return {"keys_in_environment": [], "missing_keys": []}

        def token_count(self, messages):
            # No provider tokenizer. The local MLX worker performs the actual context check.
            return None

        def send_completion(self, messages, functions, stream, temperature=None):
            if stream or functions:
                raise ValueError
            result = channel.complete(messages)
            response = SimpleNamespace(content=result["text"], tool_calls=None, reasoning_content=None)
            usage = SimpleNamespace(
                prompt_tokens=result["input_tokens"], completion_tokens=result["output_tokens"]
            )
            completion = SimpleNamespace(
                choices=[SimpleNamespace(message=response, finish_reason="stop")], usage=usage
            )
            return hashlib.sha256(json.dumps(messages).encode()), completion

    model = PipeModel("local-mlx", weak_model=False, editor_model=False)
    model.weak_model = model
    model.system_prompt_prefix = system
    io = InputOutput(pretty=False, yes=False, fancy_input=False, dry_run=True, notifications=False)
    coder = Coder.create(
        main_model=model,
        edit_format="ask",
        io=io,
        stream=False,
        dry_run=True,
        use_git=False,
        map_tokens=0,
        auto_commits=False,
        dirty_commits=False,
        auto_lint=False,
        auto_test=False,
        detect_urls=False,
        suggest_shell_commands=False,
        chat_language="English",
        analytics=SimpleNamespace(event=lambda *args, **kwargs: None),
    )
    if coder.edit_format != "ask" or coder.repo or coder.abs_fnames or coder.abs_read_only_fnames:
        raise ValueError

    # Use stock AskCoder prompt construction, non-streaming send and history.
    # The CLI's edit, URL, shell and command postprocessing are never entered.
    user = task
    for _ in range(steps):
        coder.init_before_message()
        coder.cur_messages.append({"role": "user", "content": user})
        messages = coder.format_messages().all_messages()
        list(coder.send(messages))
        coder.add_assistant_reply_to_cur_messages()
        observation = channel.step(coder.partial_response_content)
        if observation["finished"]:
            return "ok"
        user = observation["feedback"]
    return "step_limit"


def _main():
    channel = _Channel()
    phase = "unavailable"
    try:
        arm = sys.argv[1]
        distribution, version = _PACKAGES[arm]
        _contain()
        if metadata.version(distribution) != version:
            raise ValueError
        channel.send({"kind": "ready", "arm": arm, "version": version})
        init = channel.receive()
        phase = "agent_error"
        status = {"aider": _aider, "mini": _mini}[arm](channel, **init)
        channel.send({"kind": "done", "status": status})
    except Exception:
        channel.send({"kind": "error", "status": phase})


if __name__ == "__main__":
    _main()
