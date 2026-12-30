"""Build the public replay data and browser search index from the checked local records."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from scripts import verified_drafts  # noqa: E402
from scripts.export_search import export_search  # noqa: E402
from workbench.contract import format_outcome  # noqa: E402

CASES = ("O16", "G02", "G01")


def public_cases() -> list[dict]:
    """Select verified test files and receipts without including the original reports."""
    entries = verified_drafts.entries()
    refs = {}
    for group in sorted({key[0] for key in CASES}):
        folder, _ = verified_drafts.audit(group)
        refs.update((row["case"], row) for row in verified_drafts.load(folder / "cases.json"))

    result = []
    for key in CASES:
        item, row = entries[key], refs[key]
        repository = f"https://github.com/{item['repo']}"
        issue = f"{repository}/issues/{item['number']}"
        if row["url"] != issue or type(row["pr"]) is not int or row["pr"] <= 0:
            raise ValueError(f"Invalid GitHub reference for {key}")
        result.append(
            {
                "id": key,
                "repo": item["repo"],
                "number": item["number"],
                "issueUrl": issue,
                "prUrl": f"{repository}/pull/{row['pr']}",
                "base": item["base"],
                "merge": item["merge"],
                "call": item["call"],
                "before": format_outcome(item["receipt"]["snapshots"][0]["outcome"]),
                "expected": item["expected"],
                "test": item["test"],
                "receipt": item["receipt"],
            }
        )
    return result


def encode(value: object) -> bytes:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return (text + "\n").encode("utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, metavar="OUTPUT_DIRECTORY")
    output = parser.parse_args().output
    assets = {
        "cases.json": encode(public_cases()),
        "search.json": encode(export_search()),
        "search.js": (ROOT / "web/tour/search.js").read_bytes(),
    }
    source = ROOT / "showcase"
    for name in ("index.html", "screen.css", "app.js"):
        assets[name] = (source / name).read_bytes()
    for name in (
        "demo.mp4",
        "demo.vtt",
        "poster.jpg",
        "favicon.svg",
        "circuit.svg",
        "geist.woff2",
        "mono.woff2",
    ):
        assets["assets/" + name] = (source / "assets" / name).read_bytes()
    assets[".nojekyll"] = b""
    for name in ("embedding-notices.txt", "test-notices.txt", "web-notices.txt"):
        assets[name] = (ROOT / "docs" / name).read_bytes()

    output.mkdir(parents=True, exist_ok=True)
    if output.resolve() != output.absolute() or (output / "assets").is_symlink():
        raise ValueError("Use a real, dedicated output directory.")
    (output / "assets").mkdir(exist_ok=True)
    for name, data in assets.items():
        path = output / name
        if path.is_symlink():
            raise ValueError(f"Refusing to overwrite a link for {name}")
        path.write_bytes(data)
        print(f"{name} · {len(data):,} bytes")


if __name__ == "__main__":
    main()
