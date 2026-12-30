"""Test a fixed Click search policy on remaining issues, separately from execution."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import platform
import re

from . import coverage as audit, coverage_run as run, coverage_expansion as study
from . import coverage_relevance as learned, coverage_search as search
from .coverage_labels import release_labels
from .coverage_score import ARMS, require
from .evidence_data import BASE, ROOT, digest, load, now
from .public_sources import identity

STAGE = "routing"
RESULTS = run.result_path(STAGE)
LOCK = run.lock_path(STAGE)
PRIOR = {"groups": {}}
PLAN = "a3f5a78b85457f676d533101e18dd393c908770eeaa6b91270a1c7c7bfd49f26"
EXCLUSIONS = "aec5e544f946cde5a9f72160afa2502ace898b7b0c94bd91d2d34f1725ac6c83"
BATCHES = 4
ARMS_SEARCH = (*search.METHODS, "unanimous", "highlight")


def sample(name):
    return audit.sample_file(STAGE, name)


def fingerprint(work):
    files = dict(load(search.LOCK)["files"])
    for name in (
        "benchmarks/coverage-search-lock.json",
        "benchmarks/coverage-search.json",
        "benchmarks/coverage-search-exclusions.json",
        "benchmarks/coverage_relevance.py",
        "benchmarks/coverage_routing.py",
        "benchmarks/coverage-ranking-model.json",
        "benchmarks/coverage-ranking-train.json",
        "docs/coverage-routing-plan.md",
        *learned.CODE,
    ):
        files[name] = digest(ROOT / name)
    require(
        files["docs/coverage-routing-plan.md"] == PLAN
        and files["benchmarks/coverage-search-exclusions.json"] == EXCLUSIONS,
        "Protocol changed.",
    )
    source = work / STAGE
    hashes = {**load(source / "freeze.json")["sha256"], "freeze.json": digest(source / "freeze.json")}
    for name, expected in hashes.items():
        require(digest(source / name) == expected, "Input changed.")
        if name not in ("issues.json", "sources.json"):
            require(digest(sample(name)) == expected, "Sampling method changed.")
    raw = load(source / "screened.json")
    return dict(
        files=files,
        triage={STAGE: digest(sample("triage.json"))},
        runtime=platform.python_version(),
        inputs={STAGE: hashes},
        count=len(raw),
        screened={STAGE: digest(source / "screened.json")},
        order=run.checksum(
            [[*identity(r), r["created_at"], r["sha256"], bool(r.get("skip"))] for r in raw]
        ),
    )


def verify(work=None):
    run.verify_sources(STAGE)
    lock = load(LOCK)
    require(
        digest(ROOT / "docs/coverage-routing-plan.md") == PLAN
        and digest(BASE / "coverage-search-exclusions.json") == EXCLUSIONS,
        "Selection changed.",
    )
    require(
        all(lock["files"][k] == v for k, v in load(search.LOCK)["files"].items()),
        "Underlying application changed.",
    )
    if work is not None:
        require(
            fingerprint(work) == {k: v for k, v in lock.items() if k != "frozen"}, "Frozen study changed."
        )
    return lock


def eligible(rows):
    return [r for r in rows if not r["skip"] and not any(k in r for k in ARMS)]


def slices(rows):
    order = sorted(range(len(rows)), key=lambda i: rows[i]["sha256"])
    return [order[len(rows) * i // BATCHES : len(rows) * (i + 1) // BATCHES] for i in range(BATCHES)]


def predict(work):
    lock = verify(work)
    model = learned.verify()
    folder = work / "review-routing"
    folder.mkdir(exist_ok=False)
    pairs = study._items(work, STAGE, {STAGE: lock["count"]})
    started = now()
    checks = {}
    original = {}
    all_rows = run.measure(pairs, original)
    reports = {identity(r): {k: t[k] for k in ("title", "body")} for r, t in pairs if t}
    for row in all_rows:
        for arm in ARMS:
            if arm in row:
                study._propose(row, row[arm], original, checks)
    rows = eligible(all_rows)
    raw = [reports[identity(r)] for r in rows]
    names, pointers = learned.features(raw, model)
    require(names == load(learned.MODEL)["names"], "Feature order changed.")
    lines = search.source_lines(work / "click-tests.tar.gz")
    tests = search.index_source()["tests"]
    packets = []
    for row, report, pointer in zip(rows, raw, pointers, strict=True):
        require(
            pointer["highlight"] == learned.choose(pointer["values"], model), "Cross-runtime disagreement."
        )
        snippets = {}
        for i in pointer["first"].values():
            if i is None:
                continue
            test = tests[i]
            k = search.mask(row, test)
            snippets[k] = dict(
                path=test["path"],
                start=test["line"],
                end=test["end"],
                source="\n".join(lines[test["path"]][test["line"] - 1 : test["end"]]),
            )
        packet = {**report, "tests": dict(sorted(snippets.items()))}
        pointer.update(number=row["number"], packet=run.checksum(packet))
        packets.append(packet)
    verify(work)
    for i, batch in enumerate(slices(rows), 1):
        run.record(folder / f"batch-{i}.json", [packets[j] for j in batch])
    run.record(
        folder / "fit.json",
        {k: {a: b for a, b in checks[k].items() if a != "outcomes"} for k in sorted(checks)},
    )
    run.record(folder / "outputs.json", {k: checks[k]["outcomes"] for k in sorted(checks)})
    run.record(folder / "pointers.json", pointers)
    run.record(
        folder / "predictions.json",
        dict(started=started, finished=now(), groups={STAGE: all_rows}, lock=digest(LOCK)),
    )
    run.record(folder / "predictions-lock.json", {p.name: digest(p) for p in sorted(folder.glob("*.json"))})
    print(f"Sealed {len(all_rows)} reports, {len(checks)} replay proposals, {len(rows)} searches.")


def gate(current, baseline):
    # Integer comparisons avoid deciding inclusive cutoffs on rounded percentages.
    p, n = current["useful"], current["offered"]
    b, m = baseline["useful"], baseline["offered"]
    return {
        "half_useful": n > 0 and 2 * p >= n,
        "ten_points": n > 0 and m > 0 and 10 * (p * m - b * n) >= n * m,
        "half_retained": b > 0 and 2 * p >= b,
    }


def totals(rows, pointers, grades):
    reviews = learned.ratings({"votes": grades})
    tests = search.index_source()["tests"]
    counts = {}
    baseline = set()
    for name in ARMS_SEARCH:
        count = Counter()
        useful = set()
        for row, pointer in zip(rows, pointers, strict=True):
            first = pointer["first"]
            if name == "unanimous":
                idx = first["keyword"] if len(set(first.values())) == 1 else None
            elif name == "highlight":
                idx = pointer["highlight"]
            else:
                idx = first[name]
            if idx is None:
                continue
            key = search.mask(row, tests[idx])
            a, b = [v[key] for v in reviews]
            count["offered"] += 1
            count["direct"] += a == b == "direct"
            count["disputed"] += a != b
            count["unrelated"] += a == b == "miss"
            if {a, b} <= {"direct", "near"}:
                useful.add(row["number"])
        if name == "keyword":
            baseline = useful
        counts[name] = dict(
            total=len(rows),
            offered=count["offered"],
            useful=len(useful),
            direct=count["direct"],
            unrelated=count["unrelated"],
            disputed=count["disputed"],
            gained=len(useful - baseline),
            lost=len(baseline - useful),
            kept=len(baseline & useful),
        )
    decisions = gate(counts["highlight"], counts["keyword"])
    return dict(methods=counts, gates=decisions, passed=all(decisions.values()))


def validate_issues(data, lock):
    require(list(data["groups"]) == [STAGE] and data["lock"] == digest(LOCK), "Study changed.")
    rows = data["groups"][STAGE]
    require(len(rows) == lock["count"], "Changed sample.")
    require(
        run.checksum([[*identity(r), r["created_at"], r["sha256"], r["skip"]] for r in rows])
        == lock["order"],
        "Changed input sequence.",
    )
    labels = audit.check_sample(STAGE, rows, lock, additional_review=True)
    prior = load(BASE / "coverage-search-exclusions.json")
    used = set(prior["issues"]["pallets/click"])
    seen = set(prior["digests"])
    order = []
    keys = set()
    for r, lab in zip(rows, labels, strict=True):
        project, i = identity(r)
        require(project == "pallets/click" and i not in used and r["sha256"] not in seen, "Report overlap.")
        require(r["skip"] == (lab["category"] == "withheld"), "Changed screen.")
        used.add(i)
        seen.add(r["sha256"])
        order.append((audit.stamp(r["created_at"]), i))
        audit.validate_row(r, keys, expanded=True)
    counts = Counter(t.year for t, _ in order)
    require(
        order == sorted(order, reverse=True)
        and set(counts) <= set(range(2014, 2023))
        and max(counts.values()) <= 22,
        "Annual selection changed.",
    )
    require(
        data["scores"] == {STAGE: study.report(rows, STAGE, PRIOR, [STAGE])}, "Changed execution scores."
    )
    study._packets(data, PRIOR)
    return eligible(rows)


def validate_search(data, rows, model):
    pointers = data["leads"]
    tests = search.index_source()["tests"]
    pairs = []
    require(audit._hash(pointers) == data["packet_hashes"]["pointers.json"], "Changed leads.")
    for row, pointer in zip(rows, pointers, strict=True):
        require(
            set(pointer) == {"number", "first", "values", "highlight", "packet"}
            and pointer["number"] == row["number"]
            and re.fullmatch("[a-f0-9]{64}", pointer["packet"]),
            "Unexpected lead data.",
        )
        first = pointer["first"]
        require(tuple(first) == search.METHODS, "Missing search method.")
        ids = list(dict.fromkeys(i for i in first.values() if i is not None))
        require(all(type(i) is int and 0 <= i < len(tests) for i in ids), "Unknown candidate.")
        require(list(pointer["values"]) == list(map(str, ids)), "Changed candidate order.")
        for vec in pointer["values"].values():
            require(
                len(vec) == len(model["weights"])
                and all(type(x) in (int, float) and -1 <= x <= 1 for x in vec),
                "Invalid features.",
            )
        require(learned.choose(pointer["values"], model) == pointer["highlight"], "Changed selection.")
        pairs.append({search.mask(row, tests[i]) for i in ids})
    grades = data["votes"]
    required = {f"{i + 1}{r}" for i in range(BATCHES) for r in "ab"}
    require(set(grades) == set(data["review_hashes"]) == required, "Missing review.")
    for i, indices in enumerate(slices(rows), 1):
        keys = set().union(*(pairs[j] for j in indices))
        require(len(keys) == sum(len(pairs[j]) for j in indices), "Mask collision.")
        for role in "ab":
            name = f"{i}{role}"
            vote = grades[name]
            require(set(vote) == keys and set(vote.values()) <= search.GRADES, "Invalid test rating.")
            require(audit._hash(vote, True) == data["review_hashes"][name], "Changed review.")
    require(data["search"] == totals(rows, pointers, grades), "Changed search outcome.")


def check(data):
    lock = verify()
    times = [
        audit.stamp(t)
        for t in (
            load(learned.source.RESULTS)["scored"],
            lock["frozen"],
            data["started"],
            data["finished"],
            data["scored"],
        )
    ]
    require(times == sorted(times), "Invalid chronology.")
    with release_labels():
        rows = validate_issues(data, lock)
    validate_search(data, rows, learned.verify())
    return data


def finish(work):
    verify(work)
    folder = work / "review-routing"
    with release_labels():
        data = study.graded(folder, PRIOR, [STAGE])
    keys = [f"{i + 1}{r}" for i in range(BATCHES) for r in "ab"]
    data["votes"] = {k: load(folder / f"grade-{k}.json") for k in keys}
    data["review_hashes"] = {k: digest(folder / f"grade-{k}.json") for k in keys}
    data["leads"] = load(folder / "pointers.json")
    data["search"] = totals(eligible(data["groups"][STAGE]), data["leads"], data["votes"])
    run.record(RESULTS, check(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("freeze", "predict", "outcomes", "score"))
    parser.add_argument("work", nargs="?", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if args.check or args.report:
        result = check(load(RESULTS))
        score = result["scores"][STAGE]["revised"]
        print(f"Verified {score['total']} reports and {len(result['leads'])} searches.")
        if args.report:
            print(score)
            print(result["search"])
    elif args.action and args.work:
        if args.action == "freeze":
            learned.verify()
            run.record(LOCK, dict(frozen=now(), **fingerprint(args.work)))
            verify(args.work)
        elif args.action == "predict":
            predict(args.work)
        elif args.action == "outcomes":
            verify(args.work)
            with release_labels():
                study.expose_observations(args.work / "review-routing")
        else:
            finish(args.work)
    else:
        parser.error("Choose a step and work folder, --check or --report.")


if __name__ == "__main__":
    main()
