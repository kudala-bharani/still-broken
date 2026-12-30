"""Small, text-free views for the post-replication comparisons."""

from __future__ import annotations

import argparse
from pathlib import Path
import platform

from stillbroken.lab import service
from . import coverage as audit, coverage_run as run, public_sources
from . import coverage_mdhistory as history, coverage_routing as routing
from . import coverage_search as search, coverage_relevance as reader
from .coverage_score import ARMS, reproductions, require, summary
from .evidence_data import BASE, load, digest
from .coverage_run import record
from .coverage_labels import release_labels

CARD = BASE / "coverage-followups-card.json"
YEAR = BASE / "coverage-2026-card.json"
# List a report on its original trial only, before subsequent learning from misses.
FIRST = {
    "holdout": ("development", "holdout"),
    "final": ("reserve", "followup"),
    "expansion": ("continuation", "markdown"),
    "transfer": ("archive", "render", "dates"),
    "replication": ("commands", "documents", "calendar"),
    "consumers": ("click", "jsonpath-ng", "pydash", "markdown", "python-dateutil"),
    "routing": ("routing",),
    "mdhistory": ("mdhistory",),
}


def reference(row):
    return {k: row[k] for k in ("repo", "number", "sha256")}


def year_view():
    """Exploratory calendar breakdown, preserving each first-pass reader and denominator."""
    seen, hashes, sources, recent = set(), set(), {}, {}
    reused = earlier = 0
    with release_labels():
        for stage, names in FIRST.items():
            path = run.result_path(stage)
            sources[path.name] = digest(path)
            trial = load(path)
            for group in names:
                rows = trial["groups"][group]
                for row in rows:
                    require(public_sources.identity(row) not in seen, "Repeated issue.")
                    require(row["sha256"] not in hashes, "Duplicate issue text.")
                    seen.add(public_sources.identity(row))
                    hashes.add(row["sha256"])
                dated = [r for r in rows if r["created_at"].startswith("2026-")]
                if group == "development":
                    reused, earlier = len(rows), len(dated)
                    continue
                if not dated and stage != "consumers":
                    continue
                label = "consumers/" + group if stage == "consumers" else group
                require(label not in recent, "Repeated sample label.")
                score = summary(dated)
                recent[label] = {
                    "trial": stage,
                    "total": len(dated),
                    "original": score["original"],
                    "withheld": score["withheld"],
                    "proposed": score["example"]["presented"],
                    "matched": score["combined"],
                    "observed": score["symptom_observed"],
                    "on_named": score["example"]["symptom_on_affected"],
                    "issues": [{**reference(r), "created": r["created_at"]} for r in dated],
                }
    return {
        "year": 2026,
        "exploratory": True,
        "unique": len(seen),
        "development": reused,
        "development_in_year": earlier,
        "unseen": len(seen) - reused,
        "unseen_in_year": sum(g["total"] for g in recent.values()),
        "samples": recent,
        "sources": sources,
    }


def build():
    rank = routing.check(load(routing.RESULTS))
    with release_labels():
        markdown = history.verify_results(load(history.RESULTS))
    tests = search.index_source()["tests"]
    a, b = reader.ratings(rank)
    leads = []
    for row, entry in zip(routing.eligible(rank["groups"][routing.STAGE]), rank["leads"], strict=True):
        if entry["highlight"] is None:
            continue
        test = tests[entry["highlight"]]
        key = search.mask(row, test)
        leads.append(
            {
                **reference(row),
                "test": test["name"],
                "url": f"https://github.com/{search.PIN.repo}/blob/{search.PIN.ref}/{test['path']}#L{test['line']}-L{test['end']}",
                "grades": [a[key], b[key]],
                "first": [m for m, v in entry["first"].items() if v == entry["highlight"]],
            }
        )
    sample = next(r for r in leads if r["number"] == 1064)
    require(
        sample["grades"] == ["direct", "direct"] and "keyword" not in sample["first"], "Example changed."
    )
    require(
        next(r for r in leads if r["number"] == 1823)["grades"] == ["miss", "miss"],
        "Counterexample changed.",
    )
    main = rank["scores"][routing.STAGE]["revised"]
    comparisons = {}
    for group, rows in markdown["groups"].items():
        s = markdown["scores"][group]
        cases = []
        for row in rows:
            if row["number"] in s["added_symptoms"]:
                item = row["example"]
                confirmed = reproductions(item)
                cases.append(
                    {**reference(row), "observed": [v for v in item["observed"] if v in confirmed]}
                )
        comparisons[group] = {**s, "examples": cases}
    return dict(
        click=dict(score=main, search=rank["search"], leads=leads),
        markdown=comparisons,
        dates={
            k: dict(start=min(r["created_at"][:10] for r in g), end=max(r["created_at"][:10] for r in g))
            for k, g in [*rank["groups"].items(), *markdown["groups"].items()]
        },
        sources={
            p.name: digest(p) for p in (routing.RESULTS, search.RESULTS, reader.MODEL, history.RESULTS)
        },
    )


def check():
    result = build()
    require(result == load(CARD), "Follow-up view changed.")
    year = year_view()
    require(year == load(YEAR), "First-pass totals or year subsets changed.")
    print(f"Checked {year['unique']} distinct reports, Click suggestions and Markdown releases.")
    return result


def _repeat_search(source, entry):
    names, [current] = reader.features([source], reader.verify())
    require(names == load(reader.MODEL)["names"], "Incompatible search feature order.")
    require(current == {key: entry[key] for key in ("first", "values", "highlight")}, "Ranking changed.")
    if current["highlight"] is None:
        print("The local model withheld a highlight.")
    else:
        test = search.index_source()["tests"][current["highlight"]]
        print(f"Highlight  {test['path']}:{test['line']}-{test['end']}  {test['name']}")


def _repeat_history(source, row, default, destination):
    payload = {"report": {"title": source["title"], "body": source["body"], "repository": source["repo"]}}
    chosen = service.plan(payload)["candidates"][0]
    result = service.investigate(
        {**payload, "id": chosen["id"], "confirmed": True, "versions": history.VERSIONS}
    )
    values = {r["version"]: r["result"] for r in result["releases"]}
    standard = {key: v for key, v in values.items() if key not in history.ARCHIVE}
    require(run.checksum(standard) == default["readout_sha256"], "Default readings changed.")
    require(run.checksum(values) == row["example"]["readout_sha256"], "Archive readings changed.")
    require(list(values) == history.VERSIONS, "Release set differs.")
    print(f"Matched the 16 default releases and the {len(values)}-release comparison.")
    seen = reproductions(row["example"])
    if seen:
        print("Both reviewers saw the symptom on", ", ".join(k for k in values if k in seen))
    if destination is not None:
        service.preview_receipt({"receipt": result["receipt"]})
        with destination.open("x", encoding="utf-8") as stream:
            stream.write(result["receipt"])
        print("Saved a receipt containing the example inputs and observations.")


def replay(issue, destination=None):
    """Read only a sealed, unscreened public report. Verify its source before local execution."""
    owner, sep, num = issue.casefold().partition("#")
    require(sep and num.isascii() and num.isdecimal(), "Use owner/project#123.")
    target = (owner, int(num))
    if owner == search.PIN.repo.casefold():
        study = routing
    else:
        study = history
    data = load(study.RESULTS)
    row = next(
        (r for rows in data["groups"].values() for r in rows if public_sources.identity(r) == target), None
    )
    require(row and not row["skip"], "Unknown or withheld issue.")
    num = str(row["number"])
    archive = study is history and "example" in row
    require(
        destination is None or archive, "Only a measured Markdown example can produce an archive receipt."
    )
    runtime = load(study.LOCK)["runtime"]
    require(runtime == platform.python_version(), f"Use the recorded CPython {runtime}.")
    source = public_sources.fetch([row])[target]
    inputs = {k: row[k] for k in audit.FIELDS}
    inputs.update(baseline=None, upgrade=None)
    [actual] = run.measure([(inputs, source)], {})
    expected = {k: row[k] for k in audit.FIELDS}
    for arm in ARMS:
        if arm in row:
            item = data["standard"][num] if arm == "example" and archive else row[arm]
            expected[arm] = audit._without_review(item)
    require(actual == expected, "Changed action, proposal or default observation.")
    print(f"Replayed {row['repo']}#{row['number']} from the matching title and body.")
    if archive:
        _repeat_history(source, row, expected["example"], destination)
    if study is routing:
        entry = next((r for r in data["leads"] if r["number"] == row["number"]), None)
        if entry is not None:
            _repeat_search(source, entry)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    flags = p.add_mutually_exclusive_group()
    flags.add_argument("--write", action="store_true")
    flags.add_argument("--check", action="store_true")
    flags.add_argument(
        "--replay",
        metavar="OWNER/REPO#N",
        help="Re-read a public GitHub issue and verify the recorded decision.",
    )
    p.add_argument("--receipt", type=Path, help="Write a new 26-release Markdown receipt for this replay.")
    args = p.parse_args()
    if args.receipt is not None and not args.replay:
        p.error("--receipt requires --replay.")
    if args.write:
        if not CARD.exists():
            record(CARD, build())
        if not YEAR.exists():
            record(YEAR, year_view())
    check()
    if args.replay:
        replay(args.replay, args.receipt)
