#!/usr/bin/env python3
"""Start a new investigation with an original report and its two pinned checkouts.

The bundled catalog contains no issue bodies. Download missing public inputs
only when an operator supplies --fetch. Never start inference or approve a run.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from benchmarks.grounding.study import HERE, digest, load as read  # noqa: E402
from benchmarks.repository.trial import require  # noqa: E402
from scripts import replay_prediction as sources  # noqa: E402
from stillbroken import intake  # noqa: E402
from stillbroken.json_input import read_object  # noqa: E402
from workbench import evidence, prediction_cases, server, service  # noqa: E402

PINS = {
    "G": (
        16,
        "826ce6e61d3d5bfb579ce12902286d9b1baeb12ef342223f868b32a7cf5f1ff5",
        "43f3ce2334625043d298aee6ad392801253af1e1562883c42f85a62d01fba7f3",
    ),
    "H": (
        28,
        "c2afdb0c50beffda6a1e8682ce894c1423d059beffe62e78d88ca958ddc867cc",
        "b53ba3e0c71f0b2e48a3d23816cc9bb2a221cad2ac2c8f8eafcc9683483dabbc",
    ),
    "I": (
        14,
        "4132bf46262a41d26efa6aaf2c67752abf28ff309c8a9ffe9a50a7e9a852c083",
        "9267f178b354b828a9bb935fff439afe4777016c09a9509cf10c30153fdeec61",
    ),
    "J": (
        20,
        "a470779116309c1aa59a97145c46a571772cdf7d361067135d70d5338e491192",
        "bed81716a85a77fed27da711a3f30a271b1b2bbb7b2e1f1291e0b648e5c6422f",
    ),
    "K": (
        24,
        "2a7e0e96d6f753a0645cc5e46516dbc9838eaf8a33ae1849b1e2084a8b920da9",
        "985e66b4097fbadd3b795f52d0702f17c7d2b9beddc4543cd35463d14f18fd0b",
    ),
    "L": (
        8,
        "c85f2f1871e19810c5652b986ec5eea4dccd9d8af14417fccb1980c3fc55d2b5",
        "cbfd238575153d4c725471266b0893fd5e7630f3a6a154425ba9e21236e3670e",
    ),
    "M": (
        1,
        "c739b32d18259d2436775eff6869584e1612ae901aa2ccca3935bc9843c83006",
        "f1a9c337f90308f2f0fad973c52eeb90a5572851de1b54ff8f5bb722ae640a53",
    ),
    "N": (
        25,
        "c18430ba8d71aaf85d9886d2c5431af1bc9e60ef8a54469fa8b21428981824a9",
        "81a0483625c0428b361a030a0f339afc29c7270de6a9f99159bac64982e74711",
    ),
    "O": (
        20,
        "a0c681a238f459767665d0ab8ead7c3b0c68853f7052c41b9b2886fb35b0d745",
        "80af21ce999ecd92781484d065abe296c2da01b987e3278badc8fee2dd29fed1",
    ),
}
BAD = "The original report catalog changed."
MISSING = "The report is not cached. Use --fetch to read the public issue and source archives."
DIFFERENT = "The issue differs from its study text. Use Import issue for a new investigation."
UNSAFE = "Invalid file in the local report cache."
LIMITED = "The source exceeded the study limits. This case has no runnable snapshot pair."


def _trial(group):
    if group in "GHIJ":
        return HERE / "claims" / group, "repo-v9"
    return HERE / (group if group == "O" else "revised/" + group), "repo-v10"


def catalog():
    """Check the full roster, including missing sources and reports with no prediction."""
    records = {}
    for group, (count, case_pin, record_pin) in PINS.items():
        folder, arm = _trial(group)
        cases = HERE / group / "cases.json"
        decisions = folder / "records.json"
        require(digest(cases) == case_pin and digest(decisions) == record_pin, BAD)
        refs = [r for r in read(decisions) if r["arm"] == arm]
        ids = {f"{group}{i:02}" for i in range(1, count + 1)}
        rows = read(cases)
        require(
            len(refs) == len(rows) == count
            and {r["case"] for r in rows} == {r["case"] for r in refs} == ids,
            BAD,
        )
        by_id = {r["case"]: r for r in refs}
        for case in rows:
            key = case["case"]
            decision = by_id[key]
            reference = decision["artifact"]
            repo, number = intake.parse_issue_url(case["url"])
            require(
                repo.lower() == case["repo"]
                and number == case["number"]
                and case["skip"] is False
                and sources._REPO.fullmatch(repo)
                and not repo.endswith(".")
                and case["base"] != case["merge"]
                and all(re.fullmatch("[0-9a-f]{40}", case[field]) for field in ("base", "merge"))
                and all(
                    re.fullmatch("[0-9a-f]{64}", case[field])
                    for field in ("sha256", "before_digest", "after_digest")
                )
                and (reference is None or re.fullmatch("[0-9a-f]{64}", reference))
                and (group != "G" or reference is not None)
                and _limited(case) == (decision["status"] == "source_error"),
                BAD,
            )
            records[key] = case, sources._Pins(repo, case["base"], case["merge"]), reference
    return records


def _limited(case):
    return "0" * 64 in (case["before_digest"], case["after_digest"])


def _path(key):
    require(type(key) is str and re.fullmatch(r"[G-O](?:0[1-9]|[12][0-9]|3[0-2])", key), BAD)
    folder = sources.CACHE / "issues"
    for part in (folder.parent.parent, folder.parent, folder):
        require(not part.is_symlink() and (not part.exists() or part.is_dir()), UNSAFE)
    path = folder / (key + ".json")
    require(not path.is_symlink(), UNSAFE)
    if path.exists():
        _regular(path.lstat())
    return path


def _regular(info):
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= intake.MAX_ISSUE_BYTES,
        UNSAFE,
    )


def _text(case, report):
    require(type(report) is dict and set(report) == {"title", "body"}, DIFFERENT)
    text = intake.report_text(report)
    title, body = report["title"].strip(), report["body"].strip()
    require(
        title
        and len(title.splitlines()) == 1
        and not evidence.PRIVATE.search(text)
        and sha256(text.encode()).hexdigest() == case["sha256"],
        DIFFERENT,
    )
    return dict(title=title, body=body)


def _local(path, case):
    with open(
        path, "rb", opener=lambda p, flags: os.open(p, flags | getattr(os, "O_NOFOLLOW", 0))
    ) as stream:
        _regular(os.fstat(stream.fileno()))
        data = stream.read(intake.MAX_ISSUE_BYTES + 1)
    require(len(data) <= intake.MAX_ISSUE_BYTES, UNSAFE)
    return _text(case, read_object(data.decode("utf-8")))


def _store(case, report):
    """Write only the two validated fields. Never overwrite an existing entry."""
    content = _text(case, report)
    path = _path(case["case"])
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.exists():
        require(_local(path, case) == content, DIFFERENT)
        return
    data = (json.dumps(content, ensure_ascii=False) + "\n").encode()
    require(len(data) <= intake.MAX_ISSUE_BYTES, UNSAFE)
    with path.open("xb") as stream:
        if hasattr(os, "fchmod"):
            os.fchmod(stream.fileno(), 0o600)
        stream.write(data)


def options():
    notes = read(HERE / "G/notes.json")
    rows = []
    for key, (case, pins, _) in catalog().items():
        try:
            ready = not _limited(case) and _path(key).is_file() and prediction_cases._present(sources, pins)
        except (OSError, ValueError):
            ready = False
        rows.append(
            dict(
                id=key,
                repo=pins.repo,
                number=case["number"],
                title=notes[key][0] if key in notes else f"{pins.repo} #{case['number']}",
                available=ready,
                limited=_limited(case),
            )
        )
    return rows


def project_for(key, *, fetch=False):
    entry = catalog().get(key)
    require(entry is not None, "Choose an original report from --list.")
    case, pins, reference = entry
    require(not _limited(case), LIMITED)
    path = _path(key)
    report = _local(path, case) if path.is_file() else None
    require(report is not None or fetch is True, MISSING)
    before, after = sources.source_pair(pins, (case["before_digest"], case["after_digest"]), fetch=fetch)
    if report is None:
        payload = intake.fetch_issue(case["url"])
        require(payload["url"] == case["url"], DIFFERENT)
        _store(case, {k: payload[k] for k in ("title", "body")})
        report = _local(path, case)
    # Never load a saved call, answer, trace, fixture result or receipt here.
    return service.Project(
        before,
        after,
        False,
        f"{pins.repo} #{case['number']}",
        pins.base[:8],
        pins.merge[:8],
        starting_issue=dict(id=key, url=case["url"], **report, reference=reference),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("case", nargs="?")
    parser.add_argument(
        "--fetch", action="store_true", help="Download missing public GitHub files for one case."
    )
    parser.add_argument("--port", type=int, default=0)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true")
    mode.add_argument(
        "--open", action="store_true", help="Open the local editor. You decide when to analyze and run."
    )
    mode.add_argument("--serve", action="store_true")
    args = parser.parse_args(argv)
    try:
        require(0 <= args.port < 65536, "Invalid port.")
        if args.list:
            require(not args.fetch and not args.case, "Use --list on its own.")
            for item in options():
                print(
                    item["id"],
                    item["repo"],
                    "#" + str(item["number"]),
                    "source limit" if item["limited"] else "cached" if item["available"] else "missing",
                )
            return 0
        require(args.case and args.case.isascii(), "Choose an original report from --list.")
        if args.open or args.serve:
            server.require_ui()
        project = project_for(args.case.upper(), fetch=args.fetch)
        print(
            args.case.upper(),
            project.name,
            "· report and revisions verified. No check has run.",
            flush=True,
        )
        if args.open or args.serve:
            server.serve(project, port=args.port, launch=args.open)
        return 0
    except (ValueError, intake.ImportFailure) as exc:
        print(
            str(exc)
            if str(exc) in (BAD, MISSING, DIFFERENT, UNSAFE, LIMITED, sources._MISSING)
            else "Could not verify this case. Check the local cache and the public source.",
            file=sys.stderr,
        )
    except (
        OSError,
        HTTPException,
        LookupError,
        RuntimeError,
        TypeError,
        RecursionError,
        tarfile.TarError,
        zlib.error,
    ):
        print("Could not read the project or report. No check has run.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
