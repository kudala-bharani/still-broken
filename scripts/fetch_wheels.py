#!/usr/bin/env python3
"""Bootstrap the release lab. Fetch only the exact public artifacts in the manifest."""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

# The fetch step is runnable without installing the rest of the application.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stillbroken" / "runner"))
from _pins import PINS, verified, wheel_dir  # noqa: E402


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Artifact redirects are not permitted.")


def fetch(pin: dict, verify_only: bool) -> str:
    name = pin["filename"]
    url = urllib.parse.urlsplit(pin["url"])
    if (
        url.scheme != "https"
        or url.netloc != "files.pythonhosted.org"
        or not url.path.endswith("/" + name)
        or Path(name).name != name
        or not name.endswith(".whl")
        or url.query
        or url.fragment
    ):
        raise ValueError("Unexpected artifact URL or filename in the lock file.")
    target = wheel_dir() / name
    if target.exists() or target.is_symlink() or verify_only:
        verified(target, pin)
        return "verified " + name
    opener = urllib.request.build_opener(NoRedirect)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / name
        with opener.open(pin["url"], timeout=20) as response:
            staged.write_bytes(response.read(pin["size"] + 1))
        verified(staged, pin)
        # Publish atomically. Preserve a pre-existing file if another process won.
        try:
            os.link(staged, target)
        except FileExistsError:
            verified(target, pin)
    return "fetched  " + name


def main() -> int:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--verify-only", action="store_true", help="Never use the network.")
    verify = args.parse_args().verify_only
    pins = [p for versions in PINS.values() for p in versions.values()]
    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(fetch, p, verify): p for p in pins}
        for result, pin in jobs.items():
            try:
                label = " (yanked, historical comparison only)" if pin["yanked"] else ""
                print(result.result() + label)
            except (OSError, ValueError) as error:
                print(f"{pin['filename']}: {error}", file=sys.stderr)
                failed += 1
    print(f"{len(pins) - failed}/{len(pins)} artifacts verified.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
