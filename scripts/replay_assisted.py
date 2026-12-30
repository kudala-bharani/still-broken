#!/usr/bin/env python3
"""Inspect a retrospective reproduction or replay it against the local, pinned cache."""

from __future__ import annotations
import argparse
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from benchmarks.grounding import original_recovery as archive  # noqa: E402
from benchmarks.grounding import wheel_recovery  # noqa: E402
from benchmarks.grounding.outcomes import validate  # noqa: E402
from benchmarks.grounding.study import HERE, load  # noqa: E402
from workbench import contract, isolate, server, service  # noqa: E402

CACHE = ROOT / ".work/assisted"
MISSING = (
    "The local assisted replay cache is missing. The evidence and test are still available in preview."
)


def entries():
    archive.audit()
    return archive.read()["records"] + wheel_recovery.read()["records"]


def _cases():
    return {r["case"]: r for group in ("paired/G", "revised/K") for r in load(HERE / group / "cases.json")}


def select(key, records):
    for item in records:
        if key.casefold() == item["id"].casefold() or (item["case"] == key.upper() and item["primary"]):
            return item
    raise ValueError("Choose an example using --list.")


def _path(cache, *parts, folder=False):
    current = cache
    validate(not cache.parent.is_symlink() and not cache.is_symlink() and cache.is_dir(), MISSING)
    for name in parts:
        validate(name not in ("", ".", "..") and Path(name).name == name, "Bad replay path.")
        current = current / name
        validate(not current.is_symlink(), "Unexpected link in the local replay cache.")
    validate(current.is_dir() if folder else current.is_file(), MISSING)
    return current


def _project(item, cache):
    label = item["case"]
    case = _cases()[label]
    roots = []
    receipt = item["receipt"]
    support = receipt.get("compatibility", {}).get("base", {})
    for field in ("base", "merge"):
        parts = ["trees", item[field], case["url"].split("/")[4]]
        if label == "G13":
            parts.extend(("src", "validators"))
        roots.append(_path(cache, *parts, folder=True))
    paths = []
    for wh in support.get("wheels", []):
        path = _path(cache, "wheels", wh["filename"])
        validate(
            path.stat().st_nlink == 1
            and path.stat().st_size <= 16 * 1024 * 1024
            and sha256(path.read_bytes()).hexdigest() == wh["sha256"],
            "Changed local wheel.",
        )
        paths.append(path)
    project = service.open_project(
        *roots,
        dependency_wheels=tuple(paths),
        wheel_modules_only=any(w.get("modules_only") for w in support.get("wheels", [])),
        distribution_name=support.get("distribution"),
        table_paths=tuple(t["path"] for t in support.get("tables", [])),
        render_tables=support.get("mode") == "rendered_tables",
    )
    spec, expected = service.inspect_receipt(project, receipt)
    draft = service.draft(contract.Catalog(project.base), spec, expected)
    alternative = service.draft(contract.Catalog(project.target), spec, expected)
    validate(
        draft["test"] == alternative["test"] == item["test"]
        and draft["call"] == alternative["call"] == item["call"],
        "The regenerated draft differs from the saved check.",
    )
    replay = dict(
        id=item["case"] if item["primary"] else item["id"],
        url=case["url"],
        summary=explain(item),
        source="assisted",
        draft=draft,
        base=item["base"],
        merge=item["merge"],
        receipt=contract.wire(receipt).decode(),
    )
    return replace(
        project,
        name=f"{case['repo']} #{case['number']}",
        base_label=item["base"][:8],
        target_label=item["merge"][:8],
        replay=replay,
    )


def explain(item):
    if item["case"] == "G15" and not item["reported"]:
        return "This diagnostic checks the benchmark pair with temporary version metadata and a dependency. The starting revision already includes the sorting change."
    if item["case"] == "G16" and item["mode"] == "tables":
        return (
            "This attempt used the original oversized dictionary bytes and reached the worker memory limit."
        )
    if item["case"] == "K08":
        return wheel_recovery.NOTE + ("" if item["primary"] else " This run also supplied texttable.")
    return archive.LABELS[item["case"]]


def options():
    """Check availability without inspecting source or replaying any operation."""
    notes = load(HERE / "G/notes.json")
    notes["K08"] = [wheel_recovery.TITLE]
    cases = _cases()
    rows = []
    for item in entries():
        if not item["primary"]:
            continue
        key = item["case"]
        case = cases[key]
        available = False
        try:
            for field in ("base", "merge"):
                _path(CACHE, "trees", item[field], case["url"].split("/")[4], folder=True)
            for wheel in item["receipt"].get("compatibility", {}).get("base", {}).get("wheels", []):
                _path(CACHE, "wheels", wheel["filename"])
            available = True
        except (ValueError, OSError):
            pass
        rows.append(
            dict(
                id=key,
                title=notes[key][0],
                repo=case["repo"],
                number=case["number"],
                summary=explain(item),
                base=item["base"],
                merge=item["merge"],
                available=available,
            )
        )
    return sorted(rows, key=lambda r: r["id"])


def project_for(key):
    return _project(select(key, entries()), CACHE)


def _preview(item):
    m = item["receipt"].get("measurement", item["receipt"])
    return dict(
        id=item["id"],
        case=item["case"],
        featured=item["primary"],
        verdict=m["verdict"],
        replay=[s["test"] for s in m["snapshots"]],
        call=item["call"],
        expected=item["expected"],
        test_sha256=item["test"]["sha256"],
        earlier_revision=item["reported"],
        notes=explain(item),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "case", nargs="?", help="One of G05, G13, G14, G15, G16 or K08, or an exact setup ID."
    )
    parser.add_argument("--backend", choices=("auto", "macos", "docker", "podman"), default="auto")
    parser.add_argument("--port", type=int, default=0)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--list", action="store_true", help="Show every configuration, including inconclusive attempts."
    )
    group.add_argument(
        "--run", action="store_true", help="Approve isolated execution using the local cache."
    )
    group.add_argument("--open", action="store_true", help="Open this check in the local reviewer.")
    group.add_argument(
        "--serve", action="store_true", help="Serve this check locally without opening a browser."
    )
    args = parser.parse_args(argv)
    try:
        validate(0 <= args.port < 65536, "Invalid local port.")
        rows = entries()
        if args.list:
            print(json.dumps([_preview(r) for r in rows], indent=2))
            return 0
        validate(args.case and args.case.isascii(), "Choose a case using --list.")
        item = select(args.case, rows)
        details = dict(assisted=True, strict_credit=False, **_preview(item))
        if not (args.open or args.serve or args.run):
            print(
                json.dumps(
                    dict(
                        **details,
                        base=item["base"],
                        merge=item["merge"],
                        test=item["test"],
                        receipt=item["receipt"],
                    ),
                    indent=2,
                )
            )
            return 0
        project = _project(item, CACHE)
        if args.open or args.serve:
            server.require_ui()
            server.serve(project, port=args.port, launch=args.open, backend=args.backend, with_model=False)
            return 0
        validate(isolate.available(backend=args.backend)["available"], "No isolated worker is available.")
        spec, expected = service.inspect_receipt(project, item["receipt"])
        result = service.execute(project, spec, expected, backend=args.backend)
        same = contract.wire(result["receipt"]) == contract.wire(item["receipt"])
        verified = (
            same
            and result["verdict"] == "changed_to_expected"
            and (result["test"] or {}).get("verified") is True
        )
        print(
            json.dumps(
                dict(
                    **details,
                    matched_receipt=same,
                    reproduced_change=verified,
                    measured=result["verdict"],
                    sha256=result["receipt"]["sha256"],
                ),
                indent=2,
            )
        )
        return 0 if same else 1
    except (ValueError, OSError, KeyError, TypeError, IndexError) as error:
        print(
            error if isinstance(error, ValueError) else "This replay requires the original local cache.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
