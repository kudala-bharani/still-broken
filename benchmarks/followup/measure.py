"""Measure only sealed proposals on strict snapshots. No compatibility additions."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re

from benchmarks.repository import review
from benchmarks.repository.measure import CHANGES
from benchmarks.repository.trial import digest, get, now, require, save
from workbench import checks, experiment, index, isolate, projections
from workbench.contract import Catalog, fingerprint

from . import archives, final as p

KEYS = ("repo", "number", "base", "merge", "pr", "runtime", "tests", "assertions", "context")


def path_ok(name, *, fixture=False):
    """A .txt fixture can supply context, never an executable assertion or implementation."""
    return (
        isinstance(name, str)
        and re.fullmatch(r"[\w][\w ./+-]{0,500}\.(?:py|txt)", name)
        and (fixture or name.endswith(".py"))
        and all(bit not in ("", ".", "..") for bit in name.split("/"))
    )


def context_path(name):
    """Allow data fixture coordinates only for context. Never stage or execute them."""
    if path_ok(name, fixture=True):
        return True
    return bool(
        isinstance(name, str)
        and re.fullmatch(r"[\w][\w ./+-]{0,500}\.(?:html|opts|text|json)", name)
        and all(part not in ("", ".", "..") for part in name.split("/"))
    )


def validate_links(rows, pairs):
    require(len(rows) == len(pairs), "Missing reference.")
    refs = {}
    for row, pair in zip(rows, pairs, strict=True):
        require(
            set(pair) == set(KEYS) | {"case"}
            and all(pair[k] == row[k] for k in ("case", "repo", "number", "base")),
            "Reference case changed.",
        )
        require(
            re.fullmatch(r"[0-9a-f]{40}", pair["merge"])
            and pair["merge"] != pair["base"]
            and type(pair["pr"]) is int
            and pair["pr"] > 0,
            "Invalid later revision.",
        )
        require(
            pair["runtime"]
            and pair["tests"]
            and all(path_ok(path) for path in pair["runtime"])
            and all(path_ok(path, fixture=True) for path in pair["tests"]),
            "Unexpected path.",
        )
        require(
            pair["assertions"]
            and all(
                path_ok(path) and type(number) is int and number > 0 for path, number in pair["assertions"]
            )
            and all(
                context_path(path) and type(number) is int and number > 0
                for path, number in pair["context"]
            ),
            "Invalid reference coordinates.",
        )
        refs[pair["case"]] = pair
    return refs


def linked(group):
    return validate_links(p.verify(group)["rows"], get(p.folder(group) / "linked.json"))


def references(root, group):
    p.records(root, group)
    data = p.provider(group)
    original = root / p.KINDS[group] / "private/labels.json"
    freeze = get(data.SAMPLING / "freeze.json")
    require(digest(original) == freeze["sha256"]["private/labels.json"], "Reference labels changed.")
    label = get(original)
    rows = data.rows()
    require(len(rows) == len(label), "Reference count changed.")
    refs = []
    for row, item in zip(rows, label, strict=True):
        refs.append({"case": row["case"], **{k: item[k] for k in KEYS}})
    validate_links(rows, refs)
    target = p.folder(group) / "linked.json"
    if not target.is_file():
        save(target, refs)
    require(get(target) == refs, "Reference projection changed.")
    print("Verified", len(refs), "linked fixes.")


def after(root, group, link):
    data = p.provider(group)
    return index.scan(data.location(root, link["repo"], link["merge"]))


def download(root, group):
    p.records(root, group)
    data = p.provider(group)
    for row in linked(group).values():
        repo, sha = row["repo"], row["merge"]
        archives.download(data, root, repo, sha, merge_pin=(repo, sha))
        print("Staged", row["case"], flush=True)


def verify(result, plan, before, target):
    """Verify the generated file, typed observations, replays, verdict and receipt."""
    spec = plan["spec"]
    expected = plan["expected"]
    _, _, artifact = projections.describe(spec, Catalog(before), expected)
    sides = [("base", before, result["base"]), ("target", target, result["target"])]
    count = 0
    for _, _, side in sides:
        attempts = side["attempts"]
        require(
            len(attempts) == experiment.REPEATS
            and fingerprint(experiment.summarize(attempts, expected)) == fingerprint(side),
            "Observation changed.",
        )
        for attempt in attempts:
            require(
                attempt["backend"] == "macos"
                or attempt["backend"] == "none"
                and attempt["status"] not in ("ok", "exception"),
                "Invalid worker.",
            )
            count += int(attempt.get("detail") != "The indexed call is unavailable on the comparison.")
    verdict = experiment.classify(result["base"], result["target"])
    test = result["test"]
    if expected and verdict != "inconclusive":
        require(
            test and all(test[k] == v for k, v in artifact.items()), "Export differs from replayed code."
        )
        for side, _, info in sides:
            check = test["replays"][side]
            observed = experiment._test_status(check["attempt"], info, expected)
            require(
                observed == check["result"]
                and (
                    check["attempt"]["backend"] == "macos"
                    or observed == "inconclusive"
                    and check["attempt"]["backend"] == "none"
                ),
                "Incorrect test verdict.",
            )
            count += 1
            if observed == "inconclusive":
                verdict = observed
        require(test["verified"] is (verdict != "inconclusive"), "Incorrect export verification.")
    else:
        require(test is None, "Unexpected export.")
    receipt = checks._receipt if "expression" in spec else experiment._receipt
    require(
        count == result["probes"]
        and verdict == result["verdict"]
        and fingerprint(receipt(spec, expected, sides, test, verdict)) == fingerprint(result["receipt"]),
        "Incorrect execution record.",
    )


def _plans(root, group, post):
    where = p.directory(root, group)
    records = p.records(root, group)
    entries = {k: v["plan"] for k, v in records.items() if v["plan"]}
    votes = review.ballots(where, "relevance")
    require(set(entries) == set(votes), "Relevance decisions missing.")
    if not post:
        return entries
    review.ballots(where, "symptom")
    observed = measurements(root, group)
    return {
        key: {"spec": plan["spec"], "expected": observed[key]["target"]["outcome"]}
        for key, plan in entries.items()
        if observed[key]["verdict"] in CHANGES and not all(a["expectation"] == "yes" for a in votes[key])
    }


def _chain(where, group, post):
    result = {
        "references": digest(p.folder(group) / "linked.json"),
        "proposals": digest(where / "predictions.lock.json"),
        "relevance": digest(where / "review/relevance/labels.lock.json"),
    }
    if post:
        result.update(
            observed=digest(where / "measurements.lock.json"),
            symptom=digest(where / "review/symptom/labels.lock.json"),
        )
    return result


def measurements(root, group, *, post=False, execute=False, validate=False):
    plans = _plans(root, group, post)
    keys = {key: review.unique_id(key[0], plan) for key, plan in plans.items()}
    where = p.directory(root, group) / "trial"
    stem = "characterization" if post else "measurements"
    locked = where / (stem + ".lock.json")
    expected = _chain(where, group, post)
    if execute:
        require(not locked.exists(), "Measurements already locked.")
        require(isolate.available(backend="macos")["available"], "Use the macOS sandbox.")
    if execute or validate:
        lock = p.verify(group)
        refs = linked(group)
        trees = {}
        index_files = {}
        for row in lock["rows"]:
            key = row["case"]
            before = p.tree(root, lock, row)
            target = after(root, group, refs[key])
            trees[key] = {
                "digest": target.digest,
                "commit": refs[key]["merge"],
                "truncated": target.info()["truncated"],
            }
            for arm in p.arms(group):
                tag = keys.get((key, arm))
                if not tag or tag in index_files:
                    continue
                plan = plans[key, arm]
                filename = where / stem / (tag + ".json")
                if execute and not filename.exists():
                    save(
                        filename,
                        projections.run(before, target, plan["spec"], plan["expected"], backend="macos"),
                    )
                verify(get(filename), plan, before, target)
                index_files[tag] = digest(filename)
            print("Checked", key, len(index_files), "measurements so far.", flush=True)
        expected.update(trees=trees, files=index_files)
        if execute:
            save(locked, {"at": now(), **expected})
    lock = get(locked)
    require(all(lock[k] == value for k, value in expected.items()), "Measurement lock differs.")
    require(set(lock["files"]) == set(keys.values()), "Measurements missing.")
    results = {}
    for tag, sha in lock["files"].items():
        filename = where / stem / (tag + ".json")
        require(digest(filename) == sha, "Measurements changed.")
        results[tag] = get(filename)
    return {key: results[tag] for key, tag in keys.items()}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("group", choices=p.STUDIES)
    parser.add_argument(
        "phase", choices=["references", "download", "run", "check", "characterize", "recheck"]
    )
    parser.add_argument("--workspace", type=Path, default=p.DEFAULT)
    args = parser.parse_args()
    if args.phase == "references":
        references(args.workspace, args.group)
    elif args.phase == "download":
        download(args.workspace, args.group)
    else:
        post = args.phase in ("characterize", "recheck")
        run = args.phase in ("run", "characterize")
        results = measurements(args.workspace, args.group, post=post, execute=run, validate=not run)
        print("Verified", len(results), "arm observations.")


if __name__ == "__main__":
    main()
