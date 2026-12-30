"""Opt in to a local Qwen model. Only the installer needs internet access."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib import request
import venv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.mlx_worker import LOCK, verify_files  # noqa: E402

DESTINATION = ROOT / ".work" / "agent"


def fetch(path, lock):
    path.mkdir()
    for name, meta in lock["files"].items():
        if name != Path(name).name:
            raise ValueError("Invalid model name.")
        url = f"https://huggingface.co/{lock['model']}/resolve/{lock['revision']}/{name}?download=true"
        print("Fetching", name, flush=True)
        digest = hashlib.sha256()
        with request.urlopen(url, timeout=120) as response, (path / name).open("xb") as out:
            if not response.url.startswith("https://"):
                raise ValueError("Unexpected redirect.")
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                if out.tell() + len(chunk) > meta["bytes"]:
                    raise ValueError("Unexpected download size.")
                out.write(chunk)
            if out.tell() != meta["bytes"] or digest.hexdigest() != meta["sha256"]:
                raise ValueError("Model integrity check failed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install", action="store_true", help="Download model and Python wheels into .work/agent"
    )
    parser.add_argument(
        "--from-files",
        type=Path,
        help="Use previously downloaded weights. Pip still needs access to pinned wheels.",
    )
    args = parser.parse_args()
    directory = DESTINATION
    if not args.install:
        if not (directory / "installed").is_file():
            parser.error("No installation found. Use --install with CPython 3.12 on Apple silicon.")
        verify_files(directory / "weights")
        print("Local model weights verified.")
        return
    if sys.platform != "darwin" or platform.machine() != "arm64" or sys.version_info[:2] != (3, 12):
        parser.error("This optional model setup requires CPython 3.12 on Apple silicon.")
    if directory.exists() or directory.is_symlink() or directory.parent.is_symlink():
        parser.error(
            "The local model directory already exists or is linked. Move it aside before installing."
        )
    requirements = LOCK.with_name("mlx.lock.txt")
    lock = json.loads(LOCK.read_bytes())
    directory.parent.mkdir(exist_ok=True)
    directory.mkdir(mode=0o700)
    try:
        with TemporaryDirectory(dir=directory) as temp:
            env = {"HOME": temp, "TMPDIR": temp, "PATH": "/usr/bin:/bin", "PYTHONNOUSERSITE": "1"}
            print("Installing the pinned local inference runtime…", flush=True)
            runtime = directory / "runtime"
            venv.EnvBuilder(with_pip=True, symlinks=True).create(runtime)
            subprocess.run(
                [
                    str(runtime / "bin/python"),
                    "-IB",
                    "-m",
                    "pip",
                    "--isolated",
                    "--disable-pip-version-check",
                    "--no-cache-dir",
                    "install",
                    "--only-binary=:all:",
                    "--require-hashes",
                    "--no-deps",
                    "-r",
                    str(requirements),
                ],
                env=env,
                check=True,
            )
            path = directory / "weights"
            if args.from_files:
                verify_files(args.from_files)
                shutil.copytree(args.from_files, path, copy_function=shutil.copyfile)
            else:
                fetch(path, lock)
            verify_files(path)
        (directory / "installed").write_text(lock["revision"] + "\n", encoding="ascii")
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    print("Model verified. Relaunch Still Broken? to use it offline.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError):
        sys.exit("Could not install or verify the pinned model. Check your connection and free space.")
