"""Verify the two paired studies offline or independently rerun one hashed public input."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
import platform
import re

from stillbroken import runner
from stillbroken.intake import REPOSITORIES
from stillbroken.lab.pins import EXPANSION, release_info

from . import coverage_run as study, coverage_score, editor_update, public_sources
from .coverage_labels import release_labels
from .coverage_score import ARMS, check_item, executable, reproductions, affected, summary, require
from .evidence_data import BASE, load, digest
from .public_sources import identity
from .coverage_previous import archived_measure

CARD = BASE / "coverage-card.json"
EXCLUSIONS = BASE / "coverage-exclusions.json"
GROUPS = ("queue", "topic", "fieldtest", "downstream")
CUTOFF = datetime.fromisoformat("2026-12-28T22:10:51Z")
FIELDS = {"repo", "number", "created_at", "sha256", "stratum", "skip", "baseline", "upgrade"}
REASONS = (
    "non_behavior",
    "environment_or_integration",
    "new_check_sufficient",
    "different_behavior_incomplete",
    "existing_check_incomplete",
    "supported",
    "out_of_scope",
)


def stamp(value):
    return datetime.fromisoformat(value)


def _hash(value, sort=False):
    # Identical serialization to the original prediction and independent review files.
    text = json.dumps(value, sort_keys=sort, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    return sha256(text.encode()).hexdigest()


def _reason_counts(rows):
    counts = Counter(item["blocker"] for item in rows)
    require(set(counts) <= set(REASONS), "Unknown diagnosis.")
    return {"total": len(rows), **{k: counts[k] for k in REASONS}}


def diagnosis(rows, lock):
    original = editor_update.current()["groups"]
    reports = [(group, it) for group in GROUPS for it in original[group]]
    audit = load(BASE / "coverage-audit.json")
    stored = load(BASE / "coverage-diagnosis.json")
    for (group, earlier), label, row in zip(reports, audit, rows, strict=True):
        require(identity(earlier) == identity(row) == identity(label), "Development identity shifted.")
        require(group == row["stratum"] == label["group"], "Original sample moved.")
        require(all(earlier[k] == row[k] for k in ("created_at", "sha256")), "Development input changed.")
        require((label["blocker"] == "out_of_scope") == row["skip"], "Development screening changed.")
        if not row["skip"]:
            action = earlier["after"]
            require(
                row["baseline"] == action["status"] and row["upgrade"] == action.get("candidate"),
                "Different original action.",
            )
            require(bool(row.get("fixed")) == bool(action.get("run")), "A fixed check changed.")
            if action.get("run"):
                require(
                    row["fixed"]["operation"] == action["run"]["probe_id"], "The original check differs."
                )
    upstream = [a for a in audit if identity(a)[0] in REPOSITORIES]
    downstream = [a for a in audit if identity(a)[0] not in REPOSITORIES]
    candidates = [a for a in audit if a["blocker"] == "new_check_sufficient"]
    families = Counter(a["family"] for a in candidates)
    require(
        stored
        == {
            "records": len(rows),
            "matched_digests": len(reports),
            "normalized_unique": len({item["sha256"] for item in rows}),
            "inputs_sha256": lock["inputs"]["development"]["issues.json"],
            "source_sha256": digest(BASE / "recheck-results.json"),
            "audit_sha256": digest(BASE / "coverage-audit.json"),
            "counts": _reason_counts(audit),
            "by_group": {g: _reason_counts([a for a in audit if a["group"] == g]) for g in GROUPS},
            "by_repository_type": {
                "upstream": _reason_counts(upstream),
                "downstream": _reason_counts(downstream),
            },
            "candidate_package": dict(Counter(a["family"].partition("_")[0] for a in candidates)),
            "candidate_family": dict(families),
            "candidate_family_count": len(families),
            "candidate_title_rejections": sum("title_rejection" in a["review_notes"] for a in candidates),
            "candidate_automation_reference": sum(
                "automation_reference" in a["review_notes"] for a in candidates
            ),
        },
        "Earlier coverage diagnosis changed.",
    )
    return audit


def sample_file(group, name):
    return BASE / "sampling" / f"coverage-{group}-{name}"


def check_sample(group, rows, lock, *, additional_review=False):
    def source(name):
        return sample_file(group, name)

    files = lock["inputs"][group]
    frozen = load(source("freeze.json"))
    require(
        files == {**frozen["sha256"], "freeze.json": digest(source("freeze.json"))}, "Input lock mismatch."
    )
    for name, fingerprint in files.items():
        if name not in ("issues.json", "sources.json"):
            require(digest(source(name)) == fingerprint, f"Sampling record changed in {group}.")
    method = load(source("methods.json"))
    require(stamp(frozen["frozen_at"]) <= stamp(lock["frozen"]), "Sample frozen after the run.")
    require(method["protocol_sha256"] == files["protocol.txt"], "Sampling method changed.")
    require(stamp(method["cutoff"]) == CUTOFF, "Cutoff changed.")
    require(method["selected"] == len(rows), "Wrong sample size.")
    if not additional_review:
        require(method["skipped"] == sum(r["skip"] for r in rows), "Withheld issue count changed.")
    else:
        require(method["skipped"] <= sum(r["skip"] for r in rows), "A screened record was lost.")
    exclusion_list = load(source("exclusions.json"))
    old_hashes = set(load(source("prior-sha256.json"))) | set(load(source("extra-prior-sha256.json")))
    triage = source("triage.json")
    seal = lock["triage"] if isinstance(lock["triage"], str) else lock["triage"][group]
    require(digest(triage) == seal, "Independent opportunity review changed.")
    labels = load(triage)
    for row, label in zip(rows, labels, strict=True):
        repo, number = key = identity(row)
        require(identity(label) == key, "Opportunity review order differs.")
        require(
            set(label) == {"repo", "number", "category"}
            and label["category"] in {"testable", "integration", "missing", "other", "withheld"},
            "Unexpected triage data.",
        )
        # Screening and the independent triage are different steps. In the
        # reserve one further downstream report was flagged during triage.
        # It remains in the denominator, with no measurements or review.
        require(not row["skip"] or label["category"] == "withheld", "Missing screening record.")
        if label["category"] == "withheld":
            require(set(row) == FIELDS and not row["upgrade"], "A withheld report has measurements.")
        source_package = (
            "markdown"
            if additional_review and repo == "python-markdown/markdown"
            else "python-dateutil"
            if additional_review and repo == "dateutil/dateutil"
            else REPOSITORIES.get(repo, "downstream")
        )
        require(row["stratum"] == source_package, "Incorrect package stratum.")
        require(number not in exclusion_list.get(repo, ()), "Previously screened issue.")
        require(row["sha256"] not in old_hashes, "Previously seen title/body digest.")
    return labels


def validate_row(row, keys, *, expanded=False):
    require(FIELDS <= set(row) <= FIELDS.union(ARMS), "Missing metadata or unexpected raw content.")
    identity(row)
    require(stamp(row["created_at"]) <= CUTOFF, "Issue created after cutoff.")
    require(re.fullmatch("[a-f0-9]{64}", row["sha256"]), "Invalid normalized digest.")
    require(
        row["baseline"] in {"withheld", "unsupported", "clarify", "target", "allowed", "review", "blocked"},
        "Unknown baseline decision.",
    )
    require(
        type(row["skip"]) is bool and row["skip"] == (row["baseline"] == "withheld"), "Invalid withholding."
    )
    if row["skip"]:
        require(set(row) == FIELDS and row["upgrade"] is None, "Withheld issue has results.")
    if row["upgrade"] is not None:
        require(
            row["baseline"] == "allowed" and row["upgrade"] in row["fixed"]["observed"],
            "Invalid recommendation.",
        )
    for arm in ARMS:
        if arm not in row:
            continue
        item = row[arm]
        if expanded:
            check_item(item, packages={"click", "pydash", "jsonpath-ng", "markdown", "python-dateutil"})
        else:
            check_item(item)
        require(item["key"] not in keys, "Duplicate review key.")
        keys.add(item["key"])
        require(
            item["reported"] is None or coverage_score.VERSION.fullmatch(item["reported"]),
            "Unexpected reported release.",
        )
        if arm == "fixed":
            probe = next((p for p in runner.catalog() if p["id"] == item["operation"]), None)
            require(probe and probe["package"] == item["package"], "Unknown curated check.")
            pins = {r["version"] for r in runner.release_info(item["package"])}
            require(
                set(probe["releases"]) <= set(item["observed"] + item["failed"]) <= pins,
                "Curated release set changed.",
            )
        else:
            # Both recorded studies ran on CPython 3.12 with every pinned package version eligible.
            pins = [
                r["version"]
                for r in release_info(item["package"])
                if expanded or r["version"] not in EXPANSION.get(item["package"], {})
            ]
            for k in ("observed", "failed"):
                require(item[k] == [v for v in pins if v in item[k]], "Unknown or reordered release.")
            require(set(item["observed"] + item["failed"]) == set(pins), "Incomplete release set.")


def _without_review(item):
    return {k: v for k, v in item.items() if k != "reviews"}


def verify_packets(result, prior=None):
    # Regenerate the exact sealed per-row predictions and the four masked
    # review files. Omit only reviews that were added after the freeze.
    prediction = deepcopy({k: result[k] for k in ("started", "finished", "groups", "lock")})
    fit, observed = [{}, {}], [{}, {}]
    for name, rows in prediction["groups"].items():
        before = prior["groups"].get(name) if prior else None
        for index, row in enumerate(rows):
            old = before[index] if before else {}
            if old:
                require(
                    {k: row.get(k) for k in FIELDS | {"fixed"}}
                    == {k: old.get(k) for k in FIELDS | {"fixed"}},
                    "A repeated baseline differs.",
                )
            for arm in ARMS:
                if not (item := row.get(arm)):
                    continue
                if arm in old and _without_review(old[arm]) == _without_review(item):
                    require(item == old[arm], "Repeated case regraded.")
                    continue
                for i, review in enumerate(item.pop("reviews")):
                    fit[i][item["key"]] = review["fit"] + "|" + review["version"]
                    if "symptom" in review:
                        observed[i][item["key"]] = review["symptom"]
    hashes = result["packet_hashes"]
    require(_hash(prediction) == hashes["predictions.json"], "Predictions differ from pre-review seal.")
    for ids, group in ((fit, "fit"), (observed, "observed")):
        for who, labels in zip("ab", ids, strict=True):
            require(
                _hash(labels, True) == hashes[f"{group}-{who}.json"], f"Review changed for {group}-{who}."
            )
    return len(fit[0]), len(observed[0])


def read_study(stage, prior=None):
    study.verify_sources(stage)
    lock = load(study.lock_path(stage))
    result = load(study.result_path(stage))
    require(result["lock"] == digest(study.lock_path(stage)), "Study lock changed.")
    require(tuple(result["groups"]) == study.STAGES[stage], "Wrong study groups.")
    require(
        stamp(lock["frozen"])
        <= stamp(result["started"])
        <= stamp(result["finished"])
        <= stamp(result["scored"]),
        "Study record out of order.",
    )
    if prior is None:
        amendment = load(BASE / "coverage-format.json")
        require(
            amendment["lock"] == result["lock"]
            and amendment["adapter"] == digest(BASE / "coverage_labels.py")
            and all(
                result["packet_hashes"][name] == value
                for name, value in amendment["original_grades"].items()
            )
            and result["packet_hashes"]["predictions.json"] == amendment["predictions"],
            "First pass version-label correction cannot be verified.",
        )
        require(
            stamp(result["finished"]) <= stamp(amendment["recorded"]) <= stamp(result["scored"]),
            "Version-label correction out of order.",
        )
    else:
        require(stamp(prior["scored"]) <= stamp(lock["frozen"]), "Earlier pass had not finished.")
    keys, reports, fingerprints = set(), set(), set()
    with release_labels():
        for group, rows in result["groups"].items():
            require(len(rows) == study.SAMPLES[group], "Missing issues.")
            if group == "development":
                diagnosis(rows, lock)
            else:
                check_sample(group, rows, lock)
            for row in rows:
                validate_row(row, keys)
                require(
                    identity(row) not in reports and row["sha256"] not in fingerprints,
                    "Overlapping samples.",
                )
                reports.add(identity(row))
                fingerprints.add(row["sha256"])
        require(
            {g: summary(rows) for g, rows in result["groups"].items()} == result["scores"],
            "The published totals disagree with the underlying rows.",
        )
    verify_packets(result, prior)
    return result


def _entry(row, arm, item):
    a, b = item["reviews"]
    signs = reproductions(item)
    return {
        "repo": row["repo"],
        "number": row["number"],
        "package": item["package"],
        "arm": arm,
        "operation": item["operation"],
        "status": "reproduced" if signs else "measured" if executable(item) else "unconfirmed",
        "grades": [a["fit"], b["fit"]],
        "tested": len(item["observed"]),
        "failed": len(item["failed"]),
        "distinct": item["variants_without_paths"],
        "symptom": [v for v in item["observed"] if v in signs],
        "reported": affected(item),
        "reported_tested": affected(item) in item["observed"],
    }


def _breakdown(rows, labels):
    testable, other = 0, 0
    opportunities = Counter()
    for row, label in zip(rows, labels, strict=True):
        match = any(arm in row and executable(row[arm]) for arm in ARMS)
        category = label.get("category", label.get("blocker"))
        opportunities[category] += 1
        if category in ("testable", "new_check_sufficient"):
            testable += int(match)
        else:
            other += int(match)
    return {"categories": dict(sorted(opportunities.items())), "inside": testable, "outside": other}


def build_card(first, current, groups=("followup", "reserve", "holdout", "development"), *, stage="final"):
    cohorts = {}
    with release_labels():
        for group in groups:
            rows = current["groups"][group]
            score = current["scores"][group]
            labels = load(
                BASE / "coverage-audit.json"
                if group == "development"
                else sample_file(group, "triage.json")
            )
            cases = [_entry(r, k, r[k]) for r in rows for k in ARMS if k in r]
            previous = first["scores"].get(group)
            by_repo = {}
            for r in rows:
                repo, _ = identity(r)
                package = (
                    "markdown"
                    if stage in ("expansion", "transfer", "replication")
                    and repo == "python-markdown/markdown"
                    else "python-dateutil"
                    if stage in ("transfer", "replication") and repo == "dateutil/dateutil"
                    else REPOSITORIES.get(repo, "downstream")
                )
                by_repo.setdefault(package, []).append(r)
            cohorts[group] = {
                "score": score,
                "target_met": score["gained"] * 10 >= score["total"],
                "previous": {k: previous[k] for k in ("original", "combined", "symptom_observed")}
                if previous
                else None,
                "triage": _breakdown(rows, labels),
                "cases": cases,
                "packages": {
                    key: {
                        k: v
                        for k, v in summary(sub).items()
                        if k in ("total", "combined", "original", "symptom_observed")
                    }
                    for key, sub in sorted(by_repo.items())
                },
                "start": min(r["created_at"] for r in rows)[:10],
                "end": max(r["created_at"] for r in rows)[:10],
            }
    return {
        "diagnosis": load(BASE / "coverage-diagnosis.json")["counts"],
        "runtime": load(study.lock_path(stage))["runtime"],
        "first": digest(study.result_path("holdout")),
        "latest": digest(study.result_path(stage)),
        "cohorts": cohorts,
    }


def build_exclusions(current):
    ids = defaultdict(set)
    hashes = set()
    for name, rows in current["groups"].items():
        if name != "development":
            for repo, numbers in load(sample_file(name, "exclusions.json")).items():
                ids[repo.lower()].update(numbers)
            for prior in ("prior-sha256.json", "extra-prior-sha256.json"):
                hashes.update(load(sample_file(name, prior)))
        for row in rows:
            repo, n = identity(row)
            ids[repo].add(n)
            hashes.add(row["sha256"])
    return {"issues": {k: sorted(v) for k, v in sorted(ids.items())}, "digests": sorted(hashes)}


def replay(current, issue):
    repo, sep, num = issue.lower().partition("#")
    require(sep and num.isdecimal(), "Use owner/project#123.")
    target = repo, int(num)
    row = next((r for rows in current["groups"].values() for r in rows if identity(r) == target), None)
    require(row and not row["skip"], "Unknown or withheld issue.")
    for group in current["groups"]:
        if group != "development":
            labels = load(sample_file(group, "triage.json"))
            require(
                not any(identity(item) == target and item["category"] == "withheld" for item in labels),
                "Withheld issue.",
            )
    runtime = load(study.lock_path("final"))["runtime"]
    require(runtime == platform.python_version(), f"Use the recorded CPython {runtime}.")
    item = public_sources.fetch([row])[target]
    prediction = {key: row[key] for key in FIELDS}
    prediction.update(baseline=None, upgrade=None)
    (prediction,), _ = archived_measure([(prediction, item)])
    expected = {k: _without_review(v) if k in ARMS else v for k, v in row.items()}
    require(prediction == expected, "The action, proposed example or observations have changed.")
    print(f"Replayed {issue} with matching input, proposals and observation hashes.")
    for arm in ARMS:
        if arm in prediction:
            p = prediction[arm]
            print(f"{arm}  {p['operation']}  {len(p['observed'])} measured  {len(p['failed'])} failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--check", action="store_true", help="Verify the full local record without network access."
    )
    action.add_argument(
        "--card", action="store_true", help="Generate the workbench card and future sampling exclusions."
    )
    action.add_argument("--report", action="store_true", help="Print the separate cohort results.")
    action.add_argument(
        "--replay",
        metavar="OWNER/REPO#ID",
        help="Fetch the public issue and compare the two planners plus all measurements.",
    )
    args = parser.parse_args()
    first = read_study("holdout")
    current = read_study("final", first)
    card = build_card(first, current)
    exclusions = build_exclusions(current)
    if args.card:
        for path, data in ((CARD, card), (EXCLUSIONS, exclusions)):
            path.write_text(
                json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8"
            )
        print("Wrote the display card and sampling exclusions.")
    elif args.replay:
        replay(current, args.replay)
    elif args.report:
        for group, section in card["cohorts"].items():
            print(group, json.dumps({k: v for k, v in section.items() if k != "cases"}, indent=2))
    else:
        require(
            load(CARD) == card and load(EXCLUSIONS) == exclusions,
            "Display or future sampling metadata out of date.",
        )
        print(
            "Checked two coverage freezes, sealed predictions, both reviews, controls and distinct issue IDs."
        )


if __name__ == "__main__":
    main()
