"""Compare Markdown wheel sets on identical reports, grades, inputs and CPython."""

from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
import platform

from stillbroken.lab import pins, service
from . import coverage as audit, coverage_expansion as study, coverage_run as run
from . import coverage_replication as fifth
from .coverage_score import ARMS, check_item, executable, labels, reproductions, require, summary
from .coverage_labels import release_labels
from .evidence_data import BASE, ROOT, load, digest, now
from .public_sources import identity

STAGE = "mdhistory"
LOCK, RESULTS = run.lock_path(STAGE), run.result_path(STAGE)
OLD = "revisited"
PLAN = "1643614d70eaff3c8ac139f9c32a69cc0c3fc33400ee9f52d555efb73d7b40d2"
EXCLUDED = "26f8664233fbe4cb31aecf4f1e5374152dc12e440a68d03987cba9f81fc0a770"
ARCHIVE = list(pins.ARCHIVE["markdown"])
VERSIONS = [v["version"] for v in pins.release_info("markdown", include_archive=True)]
RUNTIME = "3.11.18"


def sample(name):
    return audit.sample_file(STAGE, name)


def earlier():
    return {
        identity(r): r
        for r in load(fifth.RESULTS)["groups"]["documents"]
        if "example" in r and executable(r["example"])
    }


def fingerprint(work):
    require(platform.python_version() == RUNTIME, "Run the paired reader on CPython 3.11.18.")
    require(
        all(v["compatible"] for v in pins.release_info("markdown", include_archive=True)),
        "Incompatible archive.",
    )
    older = load(fifth.LOCK)
    files = {name: digest(ROOT / name) for name in older["files"]}
    changed = {k for k in files if files[k] != older["files"][k]}
    require(
        changed == {f"stillbroken/lab/{name}.py" for name in ("engine", "service", "pins")},
        "Check reader changes.",
    )
    for name in (
        "benchmarks/coverage_mdhistory.py",
        "benchmarks/coverage-replication.json",
        "benchmarks/coverage-replication-lock.json",
        "benchmarks/coverage-routing-exclusions.json",
        "docs/coverage-history-plan.md",
        "stillbroken/lab/markdown-archive.lock.json",
    ):
        files[name] = digest(ROOT / name)
    require(
        files["docs/coverage-history-plan.md"] == PLAN
        and files["benchmarks/coverage-routing-exclusions.json"] == EXCLUDED,
        "Wrong protocol.",
    )
    require(
        digest(work / "documents" / "screened.json") == older["screened"]["documents"],
        "Changed prior inputs.",
    )
    path = work / STAGE
    hashes = {**load(path / "freeze.json")["sha256"], "freeze.json": digest(path / "freeze.json")}
    for name, expected in hashes.items():
        require(digest(path / name) == expected, "Input drifted.")
        if name not in ("issues.json", "sources.json"):
            require(digest(sample(name)) == expected, "Public metadata changed.")
    rows = load(path / "screened.json")
    return dict(
        runtime=RUNTIME,
        files=files,
        inputs={STAGE: hashes},
        triage={STAGE: digest(sample("triage.json"))},
        screened=digest(path / "screened.json"),
        count=len(rows),
        order=run.checksum(
            [[*identity(r), r["created_at"], r["sha256"], bool(r.get("skip"))] for r in rows]
        ),
    )


def verify(work=None):
    run.verify_sources(STAGE)
    lock = load(LOCK)
    require(lock["runtime"] == RUNTIME and len(ARCHIVE) == 10 and len(VERSIONS) == 26, "Archive changed.")
    if work is not None:
        require(
            fingerprint(work) == {k: v for k, v in lock.items() if k != "frozen"}, "Sealed inputs changed."
        )
    return lock


def readings(packet, versions):
    values = {v: group["observation"] for group in packet["outcomes"] for v in group["versions"]}
    return {v: values.get(v) for v in versions}


def predict(work):
    lock = verify(work)
    folder = work / "review-mdhistory"
    folder.mkdir(exist_ok=False)
    previous = earlier()
    old = [
        pair
        for pair in study._items(work, "documents", {"documents": 120})
        if identity(pair[0]) in previous
    ]
    fresh = study._items(work, STAGE, {STAGE: lock["count"]})
    for row, _ in fresh:
        row["stratum"] = "markdown"
    started = now()
    packets = {}
    fixed = {}
    prior = {}
    rows = {}
    standard = {}
    for group, pairs in ((OLD, old), (STAGE, fresh)):
        original = {}
        rows[group] = run.measure(pairs, original)
        for row, raw in pairs:
            for arm in ARMS:
                if arm not in row:
                    continue
                item = row[arm]
                original_packet = original[item["key"]]
                if arm == "example":
                    require(item["package"] == "markdown", "Unexpected example package.")
                    standard[str(row["number"])] = deepcopy(item)
                    normal = readings(original_packet, [v for v in VERSIONS if v not in ARCHIVE])
                    require(run.checksum(normal) == item["readout_sha256"], "Default readout changed.")
                    payload = {
                        "report": {"title": raw["title"], "body": raw["body"], "repository": raw["repo"]}
                    }
                    draft = service.plan(payload)["candidates"][0]
                    require(draft["spec"] == original_packet["check"]["inputs"], "Different operation.")
                    extra = service.investigate(
                        {**payload, "confirmed": True, "id": draft["id"], "versions": ARCHIVE}
                    )
                    more = {r["version"]: r["result"] for r in extra["releases"]}
                    combined = {v: (more if v in more else normal)[v] for v in VERSIONS}
                    revised = {}
                    run._store(
                        row,
                        arm,
                        raw,
                        (original_packet["check"], item["operation"], item["reported"], combined, combined),
                        revised,
                    )
                    item = row[arm]
                    study._propose(row, item, revised, packets)
                else:
                    study._propose(row, item, original, packets)
                key = item["key"]
                if group == OLD:
                    old_item = previous[identity(row)][arm]
                    require(old_item["input_sha256"] == item["input_sha256"], "Different archived check.")
                    prior[key] = [
                        {k: v for k, v in grade.items() if k != "symptom"} for grade in old_item["reviews"]
                    ]
                else:
                    fixed[key] = {k: v for k, v in packets[key].items() if k != "outcomes"}
    verify(work)
    run.record(folder / "fit.json", dict(sorted(fixed.items())))
    run.record(folder / "details.json", dict(sorted(packets.items())))
    run.record(
        folder / "predictions.json",
        dict(
            started=started,
            finished=now(),
            lock=digest(LOCK),
            groups=rows,
            standard=standard,
            retained=prior,
        ),
    )
    run.record(
        folder / "predictions-lock.json",
        {k: digest(folder / k) for k in ("fit.json", "details.json", "predictions.json")},
    )
    print("Blinded", len(fixed), "new proposals and retained", len(prior), "fit reviews.")


def join(folder):
    for name, expected in load(folder / "predictions-lock.json").items():
        require(digest(folder / name) == expected, "Prediction drift.")
    decisions = run._read_grades(folder, ("fit-a.json", "fit-b.json"), load(folder / "fit.json"))
    data = load(folder / "predictions.json")
    accepted = set()
    for _, _, item in study.observations(data):
        key = item["key"]
        if key in data["retained"]:
            item["reviews"] = deepcopy(data["retained"][key])
        else:
            item["reviews"] = [labels(x[key]) for x in decisions]
        if executable(item):
            accepted.add(key)
    return data, accepted


def expose(folder):
    _, accepted = join(folder)
    packets = load(folder / "details.json")
    run.record(folder / "fit-lock.json", {k: digest(folder / k) for k in ("fit-a.json", "fit-b.json")})
    run.record(folder / "symptoms.json", {k: packets[k] for k in sorted(accepted)})


def subset(data, group):
    rows = deepcopy(data["groups"][group])
    for row in rows:
        if "example" not in row:
            continue
        item = row["example"]
        reduced = deepcopy(data["standard"][str(row["number"])])
        for k in ("operation", "package", "input_sha256", "reported"):
            require(item[k] == reduced[k], "Selection drift.")
        for k in ("observed", "failed"):
            require(reduced[k] == [v for v in item[k] if v not in ARCHIVE], "Common releases changed.")
        reduced["reviews"] = item["reviews"]
        for review in reduced["reviews"]:
            if review.get("symptom"):
                review["symptom"] = [v for v in review["symptom"] if v not in ARCHIVE]
            if not executable(reduced):
                review.pop("symptom", None)
        row["example"] = reduced
    return rows


def findings(data, group):
    rows = data["groups"][group]
    small = subset(data, group)
    previous = earlier()
    new_signs = []
    different = []
    for a, b in zip(small, rows, strict=True):
        if "example" in a:
            if reproductions(b["example"]) and not reproductions(a["example"]):
                new_signs.append(b["number"])
            if (
                group == OLD
                and a["example"]["readout_sha256"] != previous[identity(a)]["example"]["readout_sha256"]
            ):
                different.append(a["number"])
    return dict(
        standard=summary(small),
        extended=summary(rows),
        added_symptoms=new_signs,
        common_readout_changed=different,
    )


def verify_results(data):
    lock = verify()
    require(data["lock"] == digest(LOCK) and tuple(data["groups"]) == (OLD, STAGE), "Missing study groups.")
    times = [
        audit.stamp(t)
        for t in (
            load(fifth.RESULTS)["scored"],
            lock["frozen"],
            data["started"],
            data["finished"],
            data["scored"],
        )
    ]
    require(times == sorted(times), "Study chronology changed.")
    old = data["groups"][OLD]
    prior = earlier()
    require(len(old) == 17 and [identity(r) for r in old] == list(prior), "Wrong diagnostic group.")
    for row in old:
        prev = prior[identity(row)]
        require(
            prev["sha256"] == row["sha256"]
            and prev["example"]["input_sha256"] == row["example"]["input_sha256"],
            "Reused check changed.",
        )
    fresh = data["groups"][STAGE]
    require(0 < len(fresh) == lock["count"] <= 120, "Sample shortfall changed.")
    require(
        run.checksum([[*identity(r), r["created_at"], r["sha256"], r["skip"]] for r in fresh])
        == lock["order"],
        "Input order changed.",
    )
    ordered = []
    ex = load(BASE / "coverage-routing-exclusions.json")
    used = set(ex["issues"]["python-markdown/markdown"])
    seen = set(ex["digests"])
    for r, t in zip(fresh, audit.check_sample(STAGE, fresh, lock, additional_review=True), strict=True):
        repo, n = identity(r)
        require(repo == "python-markdown/markdown" and n not in used and r["sha256"] not in seen, "Reuse.")
        used.add(n)
        seen.add(r["sha256"])
        require(r["skip"] == (t["category"] == "withheld"), "Screening mismatch.")
        ordered.append((audit.stamp(r["created_at"]), n))
    require(ordered == sorted(ordered, reverse=True), "Order changed.")
    for group in data["groups"]:
        keys = set()
        for row in subset(data, group):
            audit.validate_row(row, keys, expanded=True)
        require(findings(data, group) == data["scores"][group], "Paired results changed.")
    saved = data["hashes"]
    forecast = deepcopy(
        {k: data[k] for k in ("started", "finished", "lock", "groups", "standard", "retained")}
    )
    fits, obs = [{}, {}], [{}, {}]
    for row, arm, item in study.observations(forecast):
        check_item(item, packages={"click", "pydash", "jsonpath-ng", "markdown"})
        key = item["key"]
        require(key == study.key(row, item), "Incorrect check key.")
        if arm == "example":
            require(set(item["observed"] + item["failed"]) == set(VERSIONS), "Missing wheel.")
            for name in ("observed", "failed"):
                require(item[name] == [v for v in VERSIONS if v in item[name]], "Wrong wheel order.")
        for i, review in enumerate(item.pop("reviews")):
            core = {k: review[k] for k in ("fit", "version")}
            if identity(row) in prior:
                old_review = prior[identity(row)][arm]["reviews"][i]
                require(
                    core == forecast["retained"][key][i] == {k: old_review[k] for k in core}, "Changed fit."
                )
            else:
                fits[i][key] = core["fit"] + "|" + core["version"]
            if "symptom" in review:
                obs[i][key] = review["symptom"]
    require(audit._hash(forecast) == saved["predictions.json"], "Pre-review measurements changed.")
    for name, votes in (("fit", fits), ("observed", obs)):
        for role, vote in zip("ab", votes, strict=True):
            require(audit._hash(vote, True) == saved[f"{name}-{role}.json"], "Reviewer record changed.")
    return data


def finish(folder):
    hashes = load(folder / "fit-lock.json")
    require(all(digest(folder / k) == v for k, v in hashes.items()), "Fit changed.")
    data, accepted = join(folder)
    obs = run._read_grades(folder, ("observed-a.json", "observed-b.json"), accepted)
    for _, _, item in study.observations(data):
        if item["key"] in accepted:
            for i, review in enumerate(item["reviews"]):
                review["symptom"] = obs[i][item["key"]]
    data.update(
        scored=now(),
        hashes={
            **load(folder / "predictions-lock.json"),
            **hashes,
            **{k: digest(folder / k) for k in ("symptoms.json", "observed-a.json", "observed-b.json")},
        },
    )
    data["scores"] = {group: findings(data, group) for group in data["groups"]}
    run.record(RESULTS, verify_results(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("freeze", "predict", "outcomes", "score"))
    parser.add_argument("work", nargs="?", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    with release_labels():
        if args.check or args.report:
            data = verify_results(load(RESULTS))
            print(
                "Verified paired historical measurements on 17 earlier matches and",
                len(data["groups"][STAGE]),
                "new reports.",
            )
            if args.report:
                for group, score in data["scores"].items():
                    print(group, score["added_symptoms"], score["common_readout_changed"])
                    for key in ("standard", "extended"):
                        s = score[key]
                        print(
                            key,
                            s["total"],
                            s["original"],
                            s["combined"],
                            s["symptom_observed"],
                            s["example"],
                        )
        elif not args.work or not args.action:
            parser.error("Choose a step and work folder, --check or --report.")
        elif args.action == "freeze":
            run.record(LOCK, dict(frozen=now(), **fingerprint(args.work)))
            verify(args.work)
        elif args.action == "predict":
            predict(args.work)
        else:
            verify(args.work)
            folder = args.work / "review-mdhistory"
            if args.action == "outcomes":
                expose(folder)
            else:
                finish(folder)


if __name__ == "__main__":
    main()
