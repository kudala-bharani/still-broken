"""Replay sealed first proposals. Keep target sources and raw observations private."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re

from workbench import experiment, index, isolate, regression
from workbench.contract import fingerprint

from . import snapshots
from .review import ballots, proposals, unique_id
from .trial import (
    ARMS,
    HERE,
    ROOT,
    check_results,
    digest,
    get,
    metadata,
    now,
    open_tree,
    require,
    save,
    verify,
)

LINKS = HERE / "linked.json"
CHANGES = {"changed_to_expected", "changed_away", "different"}


def link_index():
    lock = verify()
    identity = dict(metadata())
    rows = {r["case"]: r for r in lock["rows"] if not r["case"].startswith("A")}
    linked = get(LINKS)
    require([p["case"] for p in linked] == list(rows), "Unexpected linked reports or order.")
    for pair in linked:
        case = pair["case"]
        info = identity[case]
        require(
            pair["repo"] == info["repo"]
            and pair["number"] == info["number"]
            and pair["base"] == rows[case]["revision"]
            and type(pair["pr"]) is int
            and pair["pr"] > 0,
            "Wrong comparison identity.",
        )
        require(
            re.fullmatch(r"[0-9a-f]{40}", pair["merge"]) and pair["base"] != pair["merge"],
            "Invalid merge commit.",
        )
        for key in ("runtime", "tests"):
            require(
                isinstance(pair[key], list)
                and all(
                    type(path) is str
                    and path.endswith(".py")
                    and ".." not in path.split("/")
                    and re.fullmatch(r"[\w][\w /.-]{0,500}", path)
                    for path in pair[key]
                ),
                "Unexpected upstream path.",
            )
        require(bool(pair["runtime"]) and bool(pair["tests"]), "Missing change locations.")
        require(
            pair["assertions"]
            and all(
                path in pair["tests"] and type(line) is int and line >= 1
                for path, line in pair["assertions"]
            ),
            "Missing assertion coordinates.",
        )
        coordinates = pair["assertions"] + pair["context"]
        require(
            set(pair["file_sha256"]) == {path for path, _ in coordinates}
            and all(
                type(line) is int
                and line >= 1
                and type(path) is str
                and re.fullmatch(r"[\w][\w /.-]{0,500}\.py", path)
                and ".." not in path.split("/")
                and re.fullmatch("[0-9a-f]{64}", pair["file_sha256"][path])
                for path, line in coordinates
            ),
            "Missing or invalid test reference.",
        )
    return {p["case"]: p for p in linked}


def merged(root, link):
    directory = snapshots.location(root / "trees", link["repo"], link["merge"])
    snap = index.scan(directory)
    for path, line in link["assertions"] + link["context"]:
        require(
            path in snap._texts
            and line <= len(snap._texts[path].split("\n"))
            and digest(directory / path) == link["file_sha256"][path],
            "The upstream test reference differs.",
        )
    return snap


def verify_replay(record, plan, before, after):
    """Recompute each classification, typed result, receipt and test from the raw attempts."""
    sides = [("base", before, record["base"])]
    if after is not None:
        sides.append(("target", after, record["target"]))
    else:
        require(record["target"] is None, "Unexpected second snapshot.")
    expected = plan["expected"]
    spec = plan["spec"]
    for _, _, side in sides:
        attempts = side["attempts"]
        require(len(attempts) == experiment.REPEATS, "Wrong number of repeated observations.")
        require(
            all(
                attempt["backend"] == "macos"
                or (attempt["backend"] == "none" and attempt["status"] not in {"ok", "exception"})
                for attempt in attempts
            ),
            "Expected macOS workers.",
        )
        require(
            fingerprint(experiment.summarize(attempts, expected)) == fingerprint(side),
            "Observation summary changed.",
        )
    verdict = experiment.classify(record["base"], record["target"])
    test = record["test"]
    probes = experiment.REPEATS * len(sides)
    if expected is not None and verdict != "inconclusive":
        artifact = regression.artifact(spec, expected)
        require(
            test and all(test[k] == v for k, v in artifact.items()), "Test differs from generated code."
        )
        for key, _, side in sides:
            replay = test["replays"][key]
            require(
                replay["attempt"]["backend"] == "macos"
                or (replay["attempt"]["backend"] == "none" and replay["result"] == "inconclusive"),
                "Unrecognized replay worker.",
            )
            expected_status = experiment._test_status(replay["attempt"], side, expected)
            require(replay["result"] == expected_status, "Unverified pass/fail judgment.")
            if expected_status == "inconclusive":
                verdict = "inconclusive"
            probes += 1
        require(test["verified"] is (verdict != "inconclusive"), "Wrong verification status.")
    else:
        require(test is None, "Unexpected replay.")
    require(record["probes"] == probes and record["verdict"] == verdict, "Verdict changed.")
    require(
        fingerprint(record["receipt"])
        == fingerprint(experiment._receipt(spec, expected, sides, test, verdict)),
        "Receipt changed.",
    )


def exact_plans(pred):
    return {key: unique_id(key[0], p["plan"]) for key, p in pred.items() if p["plan"]}


def run(root):
    lock = verify()
    pred = proposals(root)
    require(set(ballots(root, "relevance")) == set(exact_plans(pred)), "Missing blinded relevance votes.")
    links = link_index()
    path = root / "trial"
    output = path / "measurements"
    require(not (path / "measurements.lock.json").exists(), "Measurements are already sealed.")
    require(isolate.available(backend="macos")["available"], "Local macOS isolation is unavailable.")
    require(
        all(
            snapshots.location(root / "trees", link["repo"], link["merge"]).is_dir()
            for link in links.values()
        ),
        "Prepare all linked snapshots before measuring.",
    )
    manifest = {}
    targets = {}
    mapping = exact_plans(pred)
    for row in lock["rows"]:
        case = row["case"]
        target = None
        if case in links:
            link = links[case]
            target = merged(root, link)
            targets[case] = {"commit": link["merge"], "digest": target.digest}
        plans = [arm for arm in ARMS if (case, arm) in mapping]
        if not plans:
            continue
        before = open_tree(root, lock, row)
        for arm in plans:
            code = mapping[case, arm]
            if code in manifest:
                continue
            plan = pred[case, arm]["plan"]
            item = output / (code + ".json")
            if not item.exists():
                save(item, experiment.run(before, target, plan["spec"], plan["expected"], backend="macos"))
            record = get(item)
            verify_replay(record, plan, before, target)
            manifest[code] = digest(item)
        print("Completed", len(manifest), "distinct measurements.", flush=True)
    check_results(root)
    save(
        path / "measurements.lock.json",
        {
            "at": now(),
            "predictions": digest(path / "predictions.lock.json"),
            "relevance": digest(path / "review/relevance/labels.lock.json"),
            "links": digest(LINKS),
            "targets": targets,
            "files": manifest,
        },
    )


def measurements_for(root):
    path = root / "trial"
    record = get(path / "measurements.lock.json")
    require(record["links"] == digest(LINKS), "Changed links.")
    require(record["predictions"] == digest(path / "predictions.lock.json"), "Changed predictions.")
    require(record["relevance"] == digest(path / "review/relevance/labels.lock.json"), "Changed relevance.")
    mapping = exact_plans(proposals(root))
    require(set(mapping.values()) == set(record["files"]), "Incomplete measurement.")
    require(set(mapping) == set(ballots(root, "relevance")), "Changed proposal cohort.")
    files = {}
    for code, sha in record["files"].items():
        item = path / "measurements" / (code + ".json")
        require(digest(item) == sha, "Changed observations.")
        files[code] = get(item)
    return {key: files[code] for key, code in mapping.items()}


def accepted(votes):
    return len(votes) == 2 and all(
        a["direct"] == "yes" and a["expectation"] in ("yes", "absent") for a in votes
    )


def post_plans(root):
    pred = proposals(root)
    relevance = ballots(root, "relevance")
    records = measurements_for(root)
    ballots(root, "symptom")
    result = {}
    for key, item in records.items():
        if item["verdict"] not in CHANGES or key[0].startswith("A"):
            continue
        if all(v["expectation"] == "yes" for v in relevance[key]):
            continue
        # A later observation is only a post hoc description of what changed.
        plan = {"spec": pred[key]["plan"]["spec"], "expected": item["target"]["outcome"]}
        result[key] = plan
    return result


def characterize(root, *, execute=False):
    """Post-selected targets cannot turn a failed prediction into a successful one."""
    links = link_index()
    lock = verify()
    lookup = {r["case"]: r for r in lock["rows"]}
    folder = root / "trial"
    manifest = folder / "characterization.lock.json"
    plans = post_plans(root)
    mapping = {key: unique_id(key[0], p) for key, p in plans.items()}
    if execute:
        require(not manifest.exists(), "Characterizations already locked.")
        require(isolate.available(backend="macos")["available"], "Local macOS isolation is unavailable.")
        files = {}
        for (case, arm), code in mapping.items():
            if code in files:
                continue
            plan = plans[case, arm]
            before = open_tree(root, lock, lookup[case])
            target = merged(root, links[case])
            path = folder / "characterizations" / (code + ".json")
            if not path.exists():
                save(path, experiment.run(before, target, plan["spec"], plan["expected"], backend="macos"))
            verify_replay(get(path), plan, before, target)
            files[code] = digest(path)
        save(
            manifest,
            {
                "at": now(),
                "files": files,
                "observations": digest(folder / "measurements.lock.json"),
                "symptom": digest(folder / "review/symptom/labels.lock.json"),
            },
        )
    record = get(manifest)
    require(
        record["observations"] == digest(folder / "measurements.lock.json")
        and record["symptom"] == digest(folder / "review/symptom/labels.lock.json"),
        "Changed characterization inputs.",
    )
    require(set(mapping.values()) == set(record["files"]), "Incomplete characterization.")
    files = {}
    for code, sha in record["files"].items():
        path = folder / "characterizations" / (code + ".json")
        require(digest(path) == sha, "Changed characterization.")
        files[code] = get(path)
    return {key: files[code] for key, code in mapping.items()}


def recheck(root):
    pred = proposals(root)
    records = measurements_for(root)
    lock = verify()
    links = link_index()
    targets = get(root / "trial/measurements.lock.json")["targets"]
    for row in lock["rows"]:
        case = row["case"]
        before = open_tree(root, lock, row)
        after = None
        if case in links:
            after = merged(root, links[case])
            require(
                targets[case] == {"commit": links[case]["merge"], "digest": after.digest}, "Merge changed."
            )
        for arm in ARMS:
            if (case, arm) in records:
                verify_replay(records[case, arm], pred[case, arm]["plan"], before, after)
    print("Validated all typed observations and test replays.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("run", "check", "characterize"))
    parser.add_argument("--workspace", type=Path, default=ROOT / ".work/flagship")
    args = parser.parse_args()
    if args.phase == "run":
        run(args.workspace)
    elif args.phase == "check":
        recheck(args.workspace)
    else:
        records = characterize(args.workspace, execute=True)
        print("Verified", len(records), "post-selected replay records.")


if __name__ == "__main__":
    main()
