"""Paired measurements on two more unopened queues, including the earlier workflow."""

from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
import platform

from . import coverage as audit, coverage_run as run
from .coverage_labels import release_labels
from .coverage_previous import archived_measure
from .coverage_score import ARMS, labels, summary, executable, require
from .evidence_data import BASE, ROOT, digest, load, now
from .public_sources import identity

STAGE = "expansion"
LOCK = run.lock_path(STAGE)
RESULTS = run.result_path(STAGE)
NEW = {"continuation": 150, "markdown": 120}
GROUPS = {**run.SAMPLES, **NEW}
ARMS_ALL = (*ARMS, "previous")
FILES = (
    *run.MODEL_INPUTS,
    "benchmarks/coverage-final-lock.json",
    "benchmarks/coverage-final.json",
    "benchmarks/coverage.py",
    "benchmarks/coverage_previous.py",
    "benchmarks/coverage_expansion.py",
    "benchmarks/coverage-exclusions.json",
    "docs/coverage-expansion-plan.md",
)


def existing():
    return audit.read_study("final", audit.read_study("holdout"))


def fingerprint(work, *, names=FILES, groups=GROUPS, fresh=NEW, prior="final"):
    files = [*(ROOT / f for f in names)]
    for ext in ("*.py", "*.json", "*.bin"):
        files.extend(sorted((ROOT / "stillbroken").rglob(ext)))
    data = {}
    screened = {}
    prior_lock = load(run.lock_path(prior))
    for name in groups:
        source = work / name
        if name in fresh:
            freeze = load(source / "freeze.json")
            original = {**freeze["sha256"], "freeze.json": digest(source / "freeze.json")}
            screened[name] = digest(source / "screened.json")
        else:
            original = prior_lock["inputs"][name]
            if name in prior_lock.get("screened", {}):
                screened[name] = digest(source / "screened.json")
                require(screened[name] == prior_lock["screened"][name], "Earlier screening changed.")
        for filename, key in original.items():
            require(digest(source / filename) == key, "Private sampling input changed.")
        data[name] = original
    return {
        "runtime": platform.python_version(),
        "files": {p.relative_to(ROOT).as_posix(): digest(p) for p in files},
        "inputs": data,
        "screened": screened,
        "triage": {
            name: digest(audit.sample_file(name, "triage.json")) for name in groups if name != "development"
        },
    }


def freeze(work):
    existing()
    record = fingerprint(work)
    run.record(LOCK, {"frozen": now(), **record})


def verify(work=None):
    lock = load(LOCK)
    run.verify_sources(STAGE)
    if work is not None:
        require(
            fingerprint(work) == {k: v for k, v in lock.items() if k != "frozen"},
            "Evaluation inputs changed.",
        )
    return lock


def _items(work, group, sizes=GROUPS):
    raw = load(work / group / ("issues.json" if group in run.SAMPLES else "screened.json"))
    require(len(raw) == sizes[group], "Incomplete issue list.")
    if group == "development":
        blocked = {
            identity(r) for r in load(BASE / "coverage-audit.json") if r["blocker"] == "out_of_scope"
        }
    else:
        blocked = {
            identity(r)
            for r in load(audit.sample_file(group, "triage.json"))
            if r["category"] == "withheld"
        }
    rows = [run._normalize(r, group, i, blocked) for i, r in enumerate(raw)]
    if group in {"markdown", "render", "dates", "documents", "calendar"}:
        for row, _ in rows:
            row["stratum"] = "python-dateutil" if group in {"dates", "calendar"} else "markdown"
    return rows


def key(row, item):
    # No workflow, repository, label or order is visible in this identifier.
    return run.checksum([row["sha256"], item["input_sha256"], item["readout_sha256"]])[:12]


def _propose(row, item, source, packet):
    original = item["key"]
    entry = source[original]
    if identity(row)[0] == "python-markdown/markdown":
        entry["upstream_package"] = "markdown"
    if identity(row)[0] == "dateutil/dateutil":
        entry["upstream_package"] = "python-dateutil"
    item["key"] = key(row, item)
    if item["key"] in packet:
        require(packet[item["key"]] == entry, "Masked key collision.")
    else:
        packet[item["key"]] = entry


def _same(a, b):
    # Later blinded workflows use a different review key. Immutable evidence
    # and every other field must still match before prior grades can transfer.
    return {k: v for k, v in a.items() if k not in {"key", "reviews"}} == {
        k: v for k, v in b.items() if k not in {"key", "reviews"}
    }


def _comparison(row, before, group, current, previous, packet, fresh=NEW):
    # The extra triage withholding in the second reserve already had
    # neither proposal nor advice. Do not send the text back to a reader.
    extra_skip = group == "reserve" and row["skip"] and not before["skip"]
    if extra_skip:
        require(set(before) == audit.FIELDS and not before["upgrade"], "Screening affected an observation.")
        require(all(row[k] == before[k] for k in audit.FIELDS - {"skip", "baseline"}), "Changed input.")
        return
    require(all(row[k] == before[k] for k in audit.FIELDS), "Different inputs or original actions.")
    a, b = row.get("fixed", {}), before.get("fixed", {})
    require(_same(a, b), "Different fixed observations.")
    if group in fresh:
        if a:
            _propose(row, a, current, packet)
        if prior := before.get("example"):
            _propose(row, prior, previous, packet)
            row["previous"] = prior
    elif a:
        a.update(key=b["key"], reviews=b["reviews"])
    if example := row.get("example"):
        old = before.get("example")
        if group not in fresh and old and _same(example, old):
            example.update(key=old["key"], reviews=old["reviews"])
        else:
            _propose(row, example, current, packet)


def predict(work):
    collect(work, existing(), GROUPS, NEW, STAGE, "final", verify)


def collect(work, first, sizes, fresh, stage, prior, check_inputs):
    check_inputs(work)
    folder = work / ("review-" + stage)
    folder.mkdir(exist_ok=False)
    started = now()
    packet = {}
    groups = {}
    for name in sizes:
        print(f"Running {name}", flush=True)
        pairs = _items(work, name, sizes)
        if name in fresh:
            old, previous = archived_measure(pairs, prior)
        else:
            old, previous = first["groups"][name], {}
        current = {}
        rows = run.measure(pairs, current)
        for row, before in zip(rows, old, strict=True):
            _comparison(row, before, name, current, previous, packet, fresh)
        groups[name] = rows
    check_inputs(work)
    run.record(
        folder / "fit.json",
        {k: {a: b for a, b in packet[k].items() if a != "outcomes"} for k in sorted(packet)},
    )
    run.record(folder / "outputs.json", {k: packet[k]["outcomes"] for k in sorted(packet)})
    run.record(
        folder / "predictions.json",
        dict(started=started, finished=now(), groups=groups, lock=digest(run.lock_path(stage))),
    )
    run.record(
        folder / "predictions-lock.json",
        {name: digest(folder / name) for name in ("fit.json", "outputs.json", "predictions.json")},
    )


def observations(data):
    for rows in data["groups"].values():
        for row in rows:
            for arm in ARMS_ALL:
                if arm in row:
                    yield row, arm, row[arm]


def _join(folder):
    for file, expected in load(folder / "predictions-lock.json").items():
        require(digest(folder / file) == expected, "A frozen prediction changed.")
    fit = load(folder / "fit.json")
    grades = run._read_grades(folder, ("fit-a.json", "fit-b.json"), fit)
    data = load(folder / "predictions.json")
    accepted = set()
    for _, _, item in observations(data):
        if "reviews" in item:
            continue
        item["reviews"] = [labels(g[item["key"]]) for g in grades]
        if executable(item):
            accepted.add(item["key"])
    return data, accepted


def outcomes(work):
    verify(work)
    expose_observations(work / "review-expansion")


def expose_observations(folder):
    _, keys = _join(folder)
    fit, results = load(folder / "fit.json"), load(folder / "outputs.json")
    run.record(folder / "fit-lock.json", {k: digest(folder / k) for k in ("fit-a.json", "fit-b.json")})
    run.record(folder / "symptoms.json", {k: {**fit[k], "outcomes": results[k]} for k in sorted(keys)})


def select(row, version="example"):
    view = {k: v for k, v in row.items() if k not in ("previous", "example")}
    if version in row:
        view["example"] = row[version]
    return view


def coverage_set(rows):
    return {identity(r) for r in rows if any(executable(r[a]) for a in ARMS if a in r)}


def report(rows, name, prior, fresh=NEW):
    old = [select(r, "previous") for r in rows] if name in fresh else prior["groups"][name]
    before, after = coverage_set(old), coverage_set(rows)
    return {
        "previous": summary(old),
        "revised": summary(rows),
        "paired": {
            "kept": len(before & after),
            "gained": len(after - before),
            "lost": len(before - after),
            "neither": len(rows) - len(before | after),
        },
    }


def finish(work):
    prior = existing()
    verify(work)
    data = graded(work / "review-expansion", prior, NEW)
    verify_report(data, prior)
    run.record(RESULTS, data)


def graded(folder, prior, fresh):
    saved = load(folder / "fit-lock.json")
    require(all(digest(folder / k) == v for k, v in saved.items()), "Original fit judgments changed.")
    data, accepted = _join(folder)
    grades = run._read_grades(folder, ("observed-a.json", "observed-b.json"), accepted)
    for _, _, item in observations(data):
        if item["key"] in accepted:
            for label, grading in zip(item["reviews"], grades, strict=True):
                label["symptom"] = grading[item["key"]]
    data["packet_hashes"] = {
        **load(folder / "predictions-lock.json"),
        **saved,
        **{k: digest(folder / k) for k in ("symptoms.json", "observed-a.json", "observed-b.json")},
    }
    data["scores"] = {name: report(rows, name, prior, fresh) for name, rows in data["groups"].items()}
    data["scored"] = now()
    return data


def _packets(data, prior):
    forecast = deepcopy({k: data[k] for k in ("started", "finished", "groups", "lock")})
    fit, observed = [{}, {}], [{}, {}]
    earlier = {identity(r): r for rows in prior["groups"].values() for r in rows}
    for row, arm, item in observations(forecast):
        original = earlier.get(identity(row), {}).get(arm)
        if original and audit._without_review(original) == audit._without_review(item):
            require(item == original, "An identical record was regraded.")
            continue
        identifier = key(row, item)
        require(identifier == item["key"], "Unknown masked key.")
        for i, decision in enumerate(item.pop("reviews")):
            value = decision["fit"] + "|" + decision["version"]
            require(fit[i].setdefault(identifier, value) == value, "Same candidate has two grades.")
            if "symptom" in decision:
                versions = decision["symptom"]
                require(
                    observed[i].setdefault(identifier, versions) == versions, "Different symptom labels."
                )
    seal = data["packet_hashes"]
    require(audit._hash(forecast) == seal["predictions.json"], "Pre-grade predictions changed.")
    for values, base in ((fit, "fit"), (observed, "observed")):
        for role, items in zip("ab", values, strict=True):
            require(audit._hash(items, True) == seal[f"{base}-{role}.json"], "Judgments changed.")
    return len(fit[0]), len(observed[0])


def verify_report(data, prior):
    lock = verify()
    require(data["lock"] == digest(LOCK), "Source manifest changed.")
    times = [
        audit.stamp(t)
        for t in (prior["scored"], lock["frozen"], data["started"], data["finished"], data["scored"])
    ]
    require(times == sorted(times), "Study timestamps are out of order.")
    require(set(GROUPS) == set(data["groups"]) == set(data["scores"]), "Incomplete comparison.")
    identities, fingerprints = set(), set()
    for name, rows in data["groups"].items():
        require(len(rows) == GROUPS[name], "Incorrect denominator.")
        if name in NEW:
            labels = audit.check_sample(name, [select(row) for row in rows], lock, additional_review=True)
            require(
                all(
                    row["skip"] == (label["category"] == "withheld")
                    for row, label in zip(rows, labels, strict=True)
                ),
                "Withholding changed.",
            )
            if name == "continuation":
                years = {
                    year: sum(int(r["created_at"][:4]) == year for r in rows) for year in range(2014, 2024)
                }
                require(
                    set(years.values()) == {15} and all(identity(r)[0] == "pallets/click" for r in rows),
                    "Unexpected Click selection.",
                )
            else:
                require(
                    all(identity(r)[0] == "python-markdown/markdown" for r in rows),
                    "Unexpected Markdown selection.",
                )
        else:
            for old, row in zip(prior["groups"][name], rows, strict=True):
                for k in audit.FIELDS | {"fixed"}:
                    if name == "reserve" and row["skip"] and not old["skip"] and k in ("skip", "baseline"):
                        continue
                    require(row.get(k) == old.get(k), "Earlier baseline or identity changed.")
                require("previous" not in row, "Unexpected regraded baseline.")
        for row in rows:
            require(
                identity(row) not in identities and row["sha256"] not in fingerprints, "Duplicate input."
            )
            identities.add(identity(row))
            fingerprints.add(row["sha256"])
            audit.validate_row(select(row), set(), expanded=True)
            if name in NEW:
                audit.validate_row(select(row, "previous"), set())
        require(report(rows, name, prior) == data["scores"][name], "Paired score changed.")
    return _packets(data, prior)


def check():
    data = load(RESULTS)
    with release_labels():
        counts = verify_report(data, existing())
    print(f"Checked all paired rows, {counts[0]} masked proposals and {counts[1]} symptom reviews.")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("freeze", "predict", "outcomes", "score"))
    parser.add_argument("work", nargs="?", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    if not args.work or not args.action:
        parser.error("Choose an action and private working directory or --check.")
    with release_labels():
        {"freeze": freeze, "predict": predict, "outcomes": outcomes, "score": finish}[args.action](
            args.work
        )


if __name__ == "__main__":
    main()
