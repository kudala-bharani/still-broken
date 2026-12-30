"""Optional one-user on-device inference process. Its transport is a pair of pipes."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys

LOCK = Path(__file__).with_name("model.lock.json")


def verify_files(directory: Path) -> None:
    frozen = json.loads(LOCK.read_bytes())
    if directory.is_symlink() or {p.name for p in directory.iterdir()} != set(frozen["files"]):
        raise ValueError("Unexpected model directory.")
    for name, meta in frozen["files"].items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != meta["bytes"]:
            raise ValueError("Missing model files.")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != meta["sha256"]:
                raise ValueError("A local model file changed.")


def offline(event, args):
    # Prevent accidental network use in Python dependencies in addition to
    # offline hub settings. This is not a sandbox for untrusted dependencies.
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto", "urllib.Request"}:
        raise PermissionError("The model works offline.")


def answer(model, tokenizer, request, generate):
    messages = request["messages"]
    if not 1 <= len(messages) <= 24 or not 1 <= request["tokens"] <= 768:
        raise ValueError
    safe = []
    for message in messages:
        role, text = message["role"], message["content"]
        if role not in ("system", "assistant", "user"):
            raise ValueError
        # Neither text from a report nor text from a project can insert a
        # tokenizer control token into the message framing.
        safe.append({"role": role, "content": text.replace("<|", "< |").replace("|>", "| >")})
    prompt = tokenizer.apply_chat_template(safe, tokenize=True, add_generation_prompt=True)
    if len(prompt) > 12288:
        return {"error": "context"}
    parts = []
    for response in generate(model, tokenizer, prompt=prompt, max_tokens=request["tokens"]):
        parts.append(response.text)
    return {
        "text": "".join(parts),
        "input_tokens": response.prompt_tokens,
        "output_tokens": response.generation_tokens,
    }


def main():
    directory = Path(sys.argv[1]).resolve()
    sys.addaudithook(offline)
    os.environ.update(
        {
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "DO_NOT_TRACK": "1",
            "TOKENIZERS_PARALLELISM": "false",
        }
    )
    verify_files(directory)
    from mlx_lm import load, stream_generate

    model, tokenizer = load(
        str(directory), tokenizer_config={"trust_remote_code": False, "local_files_only": True}
    )
    while raw := sys.stdin.buffer.readline(256 * 1024 + 1):
        if len(raw) > 256 * 1024 or not raw.endswith(b"\n"):
            return
        try:
            result = answer(model, tokenizer, json.loads(raw), stream_generate)
        except Exception:
            result = {"error": "model"}
        print(json.dumps(result, allow_nan=False, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
