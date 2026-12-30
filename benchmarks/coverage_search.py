"""Audit the first test a maintainer sees when a Click report has no replay."""

from __future__ import annotations

import argparse
from hashlib import sha256
import io
from pathlib import Path
import re
import tarfile

from scripts import index_tests
from stillbroken.intake import report_text
from stillbroken.related import related

from . import coverage as audit, coverage_replication as fifth, coverage_run as run
from .coverage_score import ARMS, require
from .evidence_data import ROOT, digest, load, now
from .public_sources import identity

STAGE = "search"
LOCK = run.lock_path(STAGE)
RESULTS = run.result_path(STAGE)
GROUP = "commands"
BATCH = 47
METHODS = ("keyword", "dense", "hybrid")
GRADES = {"direct", "near", "miss", "unclear"}
PLAN = "1a9e88622d76105c38c2b023ea9a8ff1881239a3b27d99a274cbfddfb121017a"
PIN = index_tests.RELEASES[0]


def selected():
    rows = load(fifth.RESULTS)["groups"][GROUP]
    without = [r for r in rows if not r["skip"] and not any(a in r for a in ARMS)]
    require(len(rows) == 197 and len(without) == 4 * BATCH, "Unexpected fallback denominator.")
    return without


def index_source():
    data = load(index_tests.INDEX)["snapshots"][0]
    require(
        data["package"] == "click" and data["ref"] == PIN.ref and data["sha256"] == PIN.sha256,
        "Wrong static search index.",
    )
    return data


def mask(row, test):
    return run.checksum([row["sha256"], PIN.ref, test["path"], test["name"]])[:12]


def freezes():
    files = dict(load(fifth.LOCK)["files"])
    for name in (
        "benchmarks/coverage_search.py",
        "benchmarks/coverage-replication-lock.json",
        "benchmarks/coverage-replication.json",
        "benchmarks/sampling/coverage-commands-triage.json",
        "docs/coverage-search-plan.md",
        "scripts/index_tests.py",
    ):
        files[name] = digest(ROOT / name)
    require(files["docs/coverage-search-plan.md"] == PLAN, "Protocol changed.")
    return dict(files=files, pool=run.checksum(selected()), source=PIN.sha256)


def verify():
    run.verify_sources(STAGE)
    lock = load(LOCK)
    require({k: v for k, v in lock.items() if k != "frozen"} == freezes(), "Changed population.")
    require(
        audit.stamp(lock["frozen"]) >= audit.stamp(load(fifth.RESULTS)["scored"]), "Earlier study missing."
    )


def source_lines(path):
    raw = path.read_bytes()
    source, _ = index_tests.snapshot(PIN, raw)
    require(source == index_source(), "The pinned archive differs from the published index.")
    paths = {test["path"] for test in source["tests"]}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        return {
            name: archive.extractfile(f"click-{PIN.version}/{name}").read().decode("utf-8").splitlines()
            for name in paths
        }


def first_tests(raw):
    response = related({"report": raw, "package": "click"})
    require(response["ref"] == PIN.ref and response["default"] == "keyword", "Unexpected default.")
    tests = index_source()["tests"]
    result = {}
    for method in METHODS:
        hits = response["results"][method]
        if not hits:
            result[method] = None
            continue
        first = hits[0]
        ids = [
            i for i, t in enumerate(tests) if all(first[k] == t[k] for k in ("path", "name", "line", "end"))
        ]
        require(len(ids) == 1, "Missing test in static index.")
        result[method] = ids[0]
    return result


def predict(work):
    verify()
    path = work / GROUP / "screened.json"
    require(digest(path) == load(fifth.LOCK)["screened"][GROUP], "Original screened text changed.")
    reports = {identity(r): r for r in load(path)}
    lines = source_lines(work / "click-tests.tar.gz")
    tests = index_source()["tests"]
    pending = {}
    rows = []
    started = now()
    for row in selected():
        source = reports[identity(row)]
        raw = {k: source[k] for k in ("title", "body")}
        require(sha256(report_text(raw).encode()).hexdigest() == row["sha256"], "Input drift.")
        methods = first_tests(raw)
        snippets = {}
        for i in methods.values():
            if i is None:
                continue
            test = tests[i]
            k = mask(row, test)
            snippets[k] = dict(
                path=test["path"],
                start=test["line"],
                end=test["end"],
                source="\n".join(lines[test["path"]][test["line"] - 1 : test["end"]]),
            )
        packet = {**raw, "tests": dict(sorted(snippets.items()))}
        rows.append(dict(number=row["number"], first=methods, packet=run.checksum(packet)))
        pending[row["sha256"]] = packet
    verify()
    folder = work / "review-search"
    folder.mkdir(exist_ok=False)
    order = sorted(pending)
    for i in range(4):
        run.record(folder / f"batch-{i + 1}.json", [pending[k] for k in order[i * BATCH : (i + 1) * BATCH]])
    sealed = dict(
        lock=digest(LOCK),
        started=started,
        finished=now(),
        rows=rows,
        packets=[digest(folder / f"batch-{i + 1}.json") for i in range(4)],
    )
    run.record(folder / "predictions.json", sealed)
    run.record(folder / "predictions-lock.json", dict(sha256=digest(folder / "predictions.json")))


def batches(forecast):
    tests = index_source()["tests"]
    sources = selected()
    keys = {}
    for row, entry in zip(sources, forecast["rows"], strict=True):
        require(
            set(entry) == {"number", "first", "packet"} and re.fullmatch("[0-9a-f]{64}", entry["packet"]),
            "Unexpected private fields.",
        )
        require(entry["number"] == row["number"] and tuple(entry["first"]) == METHODS, "Row changed.")
        keys[row["sha256"]] = set()
        for i in entry["first"].values():
            if i is None:
                continue
            require(type(i) is int and 0 <= i < len(tests), "Unknown test.")
            keys[row["sha256"]].add(mask(row, tests[i]))
    order = sorted(keys)
    return [set().union(*(keys[k] for k in order[i * BATCH : (i + 1) * BATCH])) for i in range(4)]


def summarize(forecast, votes):
    tests = index_source()["tests"]
    categories = {r["number"]: r["category"] for r in load(audit.sample_file(GROUP, "triage.json"))}
    pairs = [dict(), dict()]
    for name, values in votes.items():
        pairs["ab".index(name[-1])].update(values)
    scores = {}
    base = set()
    for method in METHODS:
        direct, close = set(), set()
        disagree = missing = both_miss = 0
        for row, entry in zip(selected(), forecast["rows"], strict=True):
            idx = entry["first"][method]
            if idx is None:
                missing += 1
                continue
            key = mask(row, tests[idx])
            a, b = [r[key] for r in pairs]
            n = row["number"]
            if a == b == "direct":
                direct.add(n)
            if {a, b} <= {"direct", "near"}:
                close.add(n)
            disagree += int(a != b)
            both_miss += int(a == b == "miss")
        if method == "keyword":
            base = direct
        scores[method] = dict(
            total=len(selected()),
            returned=len(selected()) - missing,
            missing=missing,
            direct=len(direct),
            at_least_near=len(close),
            disagree=disagree,
            both_miss=both_miss,
            gained=len(direct - base),
            lost=len(base - direct),
            kept=len(direct & base),
            by_category={
                c: dict(
                    total=sum(categories[r["number"]] == c for r in selected()),
                    direct=sum(categories[n] == c for n in direct),
                    at_least_near=sum(categories[n] == c for n in close),
                )
                for c in sorted(set(categories.values()) - {"withheld"})
            },
        )
    return scores


def check(data):
    verify()
    forecast = data["forecast"]
    require(
        set(data) == {"forecast", "forecast_digest", "votes", "hashes", "summary", "scored"},
        "Unexpected fields.",
    )
    require(
        set(forecast) == {"started", "finished", "lock", "rows", "packets"}, "Unexpected packet metadata."
    )
    require(
        len(forecast["packets"]) == 4 and all(re.fullmatch("[0-9a-f]{64}", h) for h in forecast["packets"]),
        "Missing review packet.",
    )
    require(
        forecast["lock"] == digest(LOCK) and audit._hash(forecast) == data["forecast_digest"],
        "Frozen predictions changed.",
    )
    dates = [
        audit.stamp(t)
        for t in (load(LOCK)["frozen"], forecast["started"], forecast["finished"], data["scored"])
    ]
    require(dates == sorted(dates), "Invalid chronology.")
    keys = batches(forecast)
    require(sum(map(len, keys)) == len(set.union(*keys)), "Shared review key.")
    require(
        set(data["votes"]) == set(data["hashes"]) == {f"{i}{role}" for i in range(1, 5) for role in "ab"},
        "Missing reviewer.",
    )
    for name, vote in data["votes"].items():
        require(set(vote) == keys[int(name[0]) - 1] and set(vote.values()) <= GRADES, "Invalid review.")
        require(audit._hash(vote, True) == data["hashes"][name], "Review changed.")
    require(data["summary"] == summarize(forecast, data["votes"]), "Search results changed.")
    return data


def grade(work):
    folder = work / "review-search"
    seal = load(folder / "predictions-lock.json")["sha256"]
    require(digest(folder / "predictions.json") == seal, "Locked search changed.")
    forecast = load(folder / "predictions.json")
    votes = {}
    hashes = {}
    for i, expected in enumerate(forecast["packets"], 1):
        require(digest(folder / f"batch-{i}.json") == expected, "Review inputs changed.")
        for role in "ab":
            file = folder / f"grade-{i}{role}.json"
            votes[f"{i}{role}"] = load(file)
            hashes[f"{i}{role}"] = digest(file)
    data = dict(
        forecast=forecast,
        forecast_digest=seal,
        votes=votes,
        hashes=hashes,
        summary=summarize(forecast, votes),
        scored=now(),
    )
    run.record(RESULTS, check(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("freeze", "predict", "score"))
    parser.add_argument("work", nargs="?", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if args.check or args.report:
        data = check(load(RESULTS))
        print(
            f"Checked {len(selected())} Click abstentions and {sum(len(x) for x in data['votes'].values())} independent ratings."
        )
        if args.report:
            for name, metrics in data["summary"].items():
                print(name, metrics)
    elif args.action == "freeze":
        run.record(LOCK, dict(frozen=now(), **freezes()))
        verify()
    elif args.work and args.action in ("predict", "score"):
        (predict if args.action == "predict" else grade)(args.work)
    else:
        parser.error("Choose --check, --report or an analysis phase and private work folder.")


if __name__ == "__main__":
    main()
