"""Post-hoc test of pinned dependency wheels for blocked F proposals.

The inputs are the first sealed workbench operations, never later alternatives.
Offline verification reads public metadata only. Explicit replay needs private
inputs plus authenticated local copies of both indexed revisions.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import platform
import re
import sys
from urllib.parse import urlsplit

from benchmarks.repository import outcomes, review, score
from benchmarks.repository.trial import ROOT, digest, require, save
from workbench import contract, index, predicates, probe_worker

# The live loader now supports additional wheel layouts. Replays and
# policy verification use exactly the implementation hashed for study F.
from workbench import frozen_wheels_f as dependency_wheels

HERE = Path(__file__).resolve().parent
LOCK = HERE / "wheel-study.lock.json"
CARD = HERE / "wheel-study.json"
SOURCE = HERE / "F"
# Chosen from the original source imports, including dependencies of wheels.
# No resolver or package discovery. No distribution can be added at runtime.
VERSIONS = {
    "flexcache": "0.3",
    "flexparser": "0.4",
    "markdown-it-py": "3.0.0",
    "mdurl": "0.1.2",
    "packaging": "25.0",
    "platformdirs": "4.3.8",
    "pygments": "2.19.2",
    "python-dateutil": "2.9.0.post0",
    "six": "1.17.0",
    "typing-extensions": "4.15.0",
    "wcwidth": "0.9.6",
}
PROJECTS = {
    "arrow-py/arrow": ["python-dateutil", "six"],
    "hgrecco/pint": ["flexcache", "flexparser", "packaging", "platformdirs", "typing-extensions"],
    "prettytable/prettytable": ["wcwidth"],
    "pyeve/cerberus": [],
    "executablebooks/markdown-it-py": ["mdurl"],
    "spulec/freezegun": ["python-dateutil", "six"],
    "textualize/rich": ["markdown-it-py", "mdurl", "pygments"],
    "rspeer/python-ftfy": ["wcwidth"],
}
PINS = {
    "plan": "8815e5970e3d710166e0ca7bc69f0cc39a495ab195f8d1f42efd9e9819e796c9",
    "linked": "9c01c72c1a8153e0984faeb1065b0bced4c13961531fa166e3ec43c2783bbcff",
    "predictions": "50b3f71d34f78a91e981fa8c6bed97c30ceff1df993f6ae1a9520bc9f2dbb2fa",
    "measurements": "2a0ffd79f882a0b234c8f001f87aee790739f2f0b488e9c0284f0e5af0fb661a",
}
META_LIMIT = 2 * 1024 * 1024


def _read(path, limit, sha=None):
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= limit,
        "Missing or unsafe input.",
    )
    data = path.read_bytes()
    if sha:
        require(hashlib.sha256(data).hexdigest() == sha, "Unexpected input hash.")
    return data


def _download(host, path, limit):
    require(host in ("pypi.org", "files.pythonhosted.org"), "Use official PyPI hosts.")
    channel = HTTPSConnection(host, timeout=30)
    try:
        channel.request("GET", path, headers={"User-Agent": "local-wheel-check/1"})
        response = channel.getresponse()
        require(response.status == 200, "PyPI response declined.")
        data = response.read(limit + 1)
        require(0 < len(data) <= limit, "PyPI resource size outside budget.")
        return data
    finally:
        channel.close()


def _url_path(raw, filename):
    u = urlsplit(raw)
    require(
        u.scheme == "https"
        and u.netloc == "files.pythonhosted.org"
        and not u.query
        and not u.fragment
        and re.fullmatch(r"/packages/[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60}/" + re.escape(filename), u.path),
        "Wheel URL outside allowlist.",
    )
    return u.path


def _release(package, metadata):
    version = VERSIONS[package]
    info = metadata["info"]
    require(
        re.sub(r"[-_.]+", "-", info["name"].lower()) == package and info["version"] == version,
        "Wrong release.",
    )
    matches = [
        row
        for row in metadata["urls"]
        if row["packagetype"] == "bdist_wheel"
        and not row["yanked"]
        and re.fullmatch(
            re.escape(package.replace("-", "_") + "-" + version) + r"-(?:py2\.)?py3-none-any\.whl",
            row["filename"],
            re.I,
        )
    ]
    require(len(matches) == 1, "Expected one pure Python wheel.")
    row = matches[0]
    require(
        0 < row["size"] <= dependency_wheels.MAX_ARCHIVE_BYTES
        and outcomes.is_hash(row["digests"]["sha256"]),
        "Wrong wheel metadata.",
    )
    _url_path(row["url"], row["filename"])
    return {
        "version": version,
        "filename": row["filename"],
        "sha256": row["digests"]["sha256"],
        "bytes": row["size"],
    }, row["url"]


def fetch(folder, locked):
    """Only explicit PyPI reads. Metadata and intact wheel bytes stay local."""
    folder.mkdir(exist_ok=True, parents=True)
    require(not folder.is_symlink(), "Choose a local wheel cache.")
    wheels = {}
    for package, version in VERSIONS.items():
        meta = folder / (package + "-" + version + ".json")
        if not meta.exists():
            raw = _download("pypi.org", f"/pypi/{package}/{version}/json", META_LIMIT)
            _release(package, json.loads(raw))
            with meta.open("xb") as out:
                out.write(raw)
        info, url = _release(package, json.loads(_read(meta, META_LIMIT)))
        if locked is not None:
            require(info == locked[package], "PyPI metadata differs from the recorded dependency.")
        path = folder / info["filename"]
        if not path.exists():
            raw = _download("files.pythonhosted.org", _url_path(url, path.name), info["bytes"])
            require(
                len(raw) == info["bytes"] and hashlib.sha256(raw).hexdigest() == info["sha256"],
                "Wheel hash mismatch.",
            )
            with path.open("xb") as out:
                out.write(raw)
        require(len(_read(path, info["bytes"], info["sha256"])) == info["bytes"], "Wrong file size.")
        wheels[package] = info
    return wheels


def _json(path, sha):
    require(outcomes.is_hash(sha), "Missing source pin.")
    return json.loads(_read(path, 4 << 20, sha))


def _archive(workspace):
    where = workspace / "followup/F/trial"
    plan = _json(SOURCE / "plan.json", PINS["plan"])
    pred = _json(where / "predictions.lock.json", PINS["predictions"])
    runs = _json(where / "measurements.lock.json", PINS["measurements"])
    require(
        pred["study"] == PINS["plan"]
        and runs["references"] == PINS["linked"]
        and runs["proposals"] == PINS["predictions"],
        "Original evidence chain differs.",
    )
    return where, plan, pred, runs


def _pick(workspace):
    """Select only first workbench proposals and the two original base attempts."""
    where, plan, pred, runs = _archive(workspace)
    selected = {}
    count = 0
    for row in plan["rows"]:
        key = row["case"]
        path = where / "proposals" / f"{key}-workbench.json"
        first = _json(path, pred["records"][path.name])
        proposal = first["plan"]
        if proposal is None:
            continue
        count += 1
        run = review.unique_id(key, proposal)
        strict = _json(where / "measurements" / (run + ".json"), runs["files"][run])
        attempts = strict["base"]["attempts"]
        if [item.get("detail") for item in attempts] != [probe_worker.IMPORT] * 2:
            continue
        require(
            all(a["status"] == "error" and a["backend"] == "macos" for a in attempts), "Different failure."
        )
        require(row["repo"] in PROJECTS and key not in selected, "Unexpected case.")
        selected[key] = {
            "repo": row["repo"],
            "proposal": contract.fingerprint(first),
            "operation": run,
            "expected": score.opaque(proposal["expected"]),
        }
    return {"reports": len(plan["rows"]), "proposals": count, "selected": selected}


def _policy():
    return {
        "schema": 1,
        "sample": "F",
        "mode": "exploratory_wheels",
        "backend": "macos",
        "python": "3.12.14",
        "source": PINS,
        "runtime": {
            "workbench.dependency_wheels": digest(Path(dependency_wheels.__file__)),
            **{m.__name__: digest(Path(m.__file__)) for m in (index, predicates, probe_worker)},
        },
        "projects": PROJECTS,
        "criterion": "both_first_base_attempts_import_error",
        "treatment": "one_pinned_bundle_per_project_both_sides_no_substitution",
        "metric": "repeatable_on_both_and_consistent_test_if_predicted",
    }


CARD_HASH = "cae21c147598e953ac826c10ffb1f202016fea95d37d6a6019de2cb81987f296"
LOCK_HASH = "b7a1345545e6ee7b9eb236f4f2eae8a06d144b08cb08e69278c1e29ad311c97f"


def verify_lock():
    lock = _json(LOCK, LOCK_HASH)
    require(all(lock[k] == v for k, v in _policy().items()), "Setup policy changed.")
    require({p: x["version"] for p, x in lock["wheels"].items()} == VERSIONS, "Different versions.")
    require(
        set(VERSIONS) == {name for names in PROJECTS.values() for name in names}, "Unused dependencies."
    )
    require({x["repo"] for x in lock["selected"].values()} == set(PROJECTS), "Unexpected projects.")
    for name, expected in (("plan", "plan.json"), ("linked", "linked.json")):
        require(digest(SOURCE / expected) == PINS[name], "Published revision identities differ.")
    return lock


def _wheel_files(cache, lock):
    paths = {}
    accepted = {}
    for package, info in lock["wheels"].items():
        filename = package + "-" + VERSIONS[package] + ".json"
        release, _ = _release(package, json.loads(_read(cache / filename, META_LIMIT)))
        require(release == info, "Different metadata.")
        path = cache / info["filename"]
        paths[package] = path
        _read(path, info["bytes"], info["sha256"])
        try:
            bundle = dependency_wheels.read([path])
        except ValueError:
            accepted[package] = False
        else:
            require(bundle.info()[0]["sha256"] == info["sha256"], "Changed wheel.")
            accepted[package] = True
    return paths, accepted


def _stage(pair, paths, packages, lock):
    bundle = dependency_wheels.read([paths[p] for p in packages])
    pinned = sorted(lock["wheels"][p]["sha256"] for p in packages)
    require(sorted(x["sha256"] for x in bundle.info()) == pinned, "Different dependency bundle.")
    return tuple(dependency_wheels.prepare(snapshot, bundle) for snapshot in pair)


def _checkout(workspace, repo, sha, pin):
    location = workspace / "trees" / sha
    require(not location.is_symlink() and not location.parent.is_symlink(), "Unsafe source path.")
    paths = [p for p in location.iterdir() if p.name.lower() == repo.split("/")[1].lower()]
    require(len(paths) == 1, "Missing or ambiguous archive.")
    snapshot = index.scan(paths[0])
    require(snapshot.digest == pin, "Original source bytes changed.")
    return snapshot


def prepare(workspace, lock):
    initial = _pick(workspace)
    require(all(value == lock[k] for k, value in initial.items()), "Different source cohort.")
    where, plan, pred, runs = _archive(workspace)
    links = {entry["case"]: entry for entry in _json(SOURCE / "linked.json", PINS["linked"])}
    rows = {entry["case"]: entry for entry in plan["rows"]}
    paths, accepted = _wheel_files(workspace / "wheel-study" / "cache", lock)
    setup = {}
    ready = {}
    for key, item in lock["selected"].items():
        repo = item["repo"]
        chosen = lock["projects"][repo]
        link, row = links[key], rows[key]
        target = runs["trees"][key]
        require(
            row["base"] == link["base"]
            and target["commit"] == link["merge"]
            and repo == link["repo"] == row["repo"],
            "Different linked revision.",
        )
        path = where / "proposals" / f"{key}-workbench.json"
        plan_item = _json(path, pred["records"][path.name])["plan"]
        tag = item["operation"]
        record = _json(where / "measurements" / (tag + ".json"), runs["files"][tag])
        receipt = record["receipt"]
        originals = [plan["trees"][key]["digest"], target["digest"]]
        require(
            review.unique_id(key, receipt) == tag == review.unique_id(key, plan_item)
            and [v["digest"] for v in receipt["snapshots"]] == originals
            and score.projection(record)["observations"] == [["import", "import"]] * 2,
            "Different operation, source or strict failures.",
        )
        if not chosen:
            setup[key] = {"status": "no_bundle"}
            continue
        if not all(accepted[name] for name in chosen):
            setup[key] = {"status": "rejected_wheel"}
            continue
        pair = tuple(
            _checkout(workspace, repo, sha, pin)
            for sha, pin in zip((row["base"], link["merge"]), originals, strict=True)
        )
        spec, expected = predicates.inspect_receipt(receipt, *pair)
        try:
            staged = _stage(pair, paths, chosen, lock)
        except dependency_wheels._InvalidWheel:
            setup[key] = {"status": "rejected_bundle"}
            continue
        setup[key] = {"status": "ready", "original": originals, "assisted": [s.digest for s in staged]}
        ready[key] = (staged, spec, expected)
    return {"accepted": accepted, "setup": setup}, ready


def _measurement(key, staged, spec, expected, lock):
    from .measure import verify as verify_measurement

    result = predicates.run(*staged, spec, expected, backend="macos")
    verify_measurement(result, {"spec": spec, "expected": expected}, *staged)
    receipt = result["receipt"]
    require(review.unique_id(key, receipt) == lock["selected"][key]["operation"], "Changed operation.")
    predicates.inspect_receipt(receipt, *staged)
    return {
        **score.projection(result),
        "statuses": [[a["status"] for a in result[name]["attempts"]] for name in ("base", "target")],
        "probes": result["probes"],
    }


def _check_reading(item, proposal, counts):
    require(
        set(item) == {"receipt", "expected", "observations", "tests", "statuses", "probes"}
        and item["expected"] == proposal["expected"]
        and outcomes.is_hash(item["receipt"])
        and len(item["observations"]) == len(item["statuses"]) == 2,
        "Missing or extra measurements.",
    )
    values = []
    for observations, statuses in zip(item["observations"], item["statuses"], strict=True):
        val = outcomes.observed(observations)
        values.append(val)
        require(len(statuses) == 2 and (not val or statuses[0] == statuses[1]), "Inconsistent types.")
        for obs, status in zip(observations, statuses, strict=True):
            require(
                status in ("error", "ok", "exception", "unavailable", "timeout")
                and (status in ("ok", "exception")) == outcomes.is_hash(obs),
                "Invalid worker result.",
            )
    tests = item["tests"]
    expected = proposal["expected"]
    if all(values) and expected:
        require(
            len(tests) == 2
            and all(
                t in ("inconclusive", "pass" if expected == v else "fail")
                for t, v in zip(tests, values, strict=True)
            ),
            "Unexpected test result.",
        )
    else:
        require(tests == [], "Unexpected test execution.")
    require(
        item["probes"] == 4 + len(tests)
        or item["probes"] == 2
        and not tests
        and item["observations"][1] == ["api", "api"],
        "Inconsistent worker count.",
    )
    counts["workers"] += item["probes"]
    counts["base_stable"] += int(bool(values[0]))
    counts["tests_run"] += int(bool(tests))
    counts["fail_pass"] += int(tests == ["fail", "pass"])
    counts["still_import_error"] += int(all(side == ["import", "import"] for side in item["observations"]))
    if all(values) and "inconclusive" not in tests:
        counts["both_stable"] += 1
        counts["both_values"] += int(item["statuses"] == [["ok", "ok"]] * 2)
        counts["different"] += int(values[0] != values[1])


def totals(lock, meta, results):
    require(set(meta) == {"accepted", "setup"}, "Unexpected setup data.")
    accepted, setup = meta["accepted"], meta["setup"]
    require(
        set(accepted) == set(VERSIONS) and all(type(v) is bool for v in accepted.values()),
        "Missing wheels.",
    )
    require(set(setup) == set(lock["selected"]), "Different selection.")
    require(
        set(results) == {k for k, item in setup.items() if item["status"] == "ready"}, "Incomplete run."
    )
    counts = Counter(
        reports=lock["reports"],
        proposals=lock["proposals"],
        blocked=len(setup),
        wheels=len(accepted),
        rejected=sum(not a for a in accepted.values()),
        both_stable=0,
        both_values=0,
        different=0,
        expected=0,
    )
    for key, row in setup.items():
        proposal = lock["selected"][key]
        packages = lock["projects"][proposal["repo"]]
        counts["expected"] += int(bool(proposal["expected"]))
        status = row["status"]
        counts[status] += 1
        if not packages or any(not accepted[n] for n in packages):
            require(
                row == {"status": "no_bundle" if not packages else "rejected_wheel"},
                "Unsupported bundle ran.",
            )
        elif status == "rejected_bundle":
            require(len(row) == 1, "Unexpected bundle details.")
        else:
            require(
                set(row) == {"status", "original", "assisted"}
                and status == "ready"
                and len(row["original"]) == 2
                and all(
                    outcomes.is_hash(a) and outcomes.is_hash(b) and a != b
                    for a, b in zip(row["original"], row["assisted"], strict=True)
                ),
                "Invalid assisted snapshots.",
            )
            _check_reading(results[key], proposal, counts)
    return dict(sorted(counts.items()))


def card(lock, meta, results):
    return {
        "schema": 1,
        "mode": "exploratory_wheels",
        "lock": LOCK_HASH,
        "counts": totals(lock, meta, results),
        "metadata": meta,
        "measurements": results,
        "digest": contract.fingerprint([meta, results]),
    }


def verify(payload, lock):
    rebuilt = card(lock, payload["metadata"], payload["measurements"])
    require(contract.fingerprint(rebuilt) == contract.fingerprint(payload), "Summary differs.")
    return rebuilt["counts"]


def run(workspace, lock, meta, ready):
    require(
        sys.platform == "darwin" and platform.python_version() == lock["python"],
        "Use the recorded Mac runtime.",
    )
    output = workspace / "wheel-study" / "first"
    output.mkdir(mode=0o700, exist_ok=False)
    save(output / "setup.json", {"lock": LOCK_HASH, **meta})
    results = {}
    for key, inputs in ready.items():
        result = _measurement(key, *inputs, lock)
        save(output / (key + ".json"), result)
        results[key] = result
    output_card = card(lock, meta, results)
    save(output / "summary.json", output_card)
    return output_card


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--check", action="store_true", help="Verify public counts offline (default).")
    commands.add_argument(
        "--fetch", action="store_true", help="Fetch only the eleven pinned wheels and their metadata."
    )
    commands.add_argument(
        "--prepare", action="store_true", help="Check private archives and wheel eligibility offline."
    )
    commands.add_argument("--run", action="store_true", help="Approve one first replay in macOS workers.")
    parser.add_argument("--workspace", type=Path, default=ROOT / ".work/flagship")
    args = parser.parse_args()
    lock = verify_lock()
    if args.fetch:
        packages = fetch(args.workspace / "wheel-study" / "cache", lock["wheels"])
        print("Verified", len(packages), "dependency archives.")
        return
    if args.prepare or args.run:
        meta, ready = prepare(args.workspace, lock)
        if args.prepare:
            require(meta == _json(CARD, CARD_HASH)["metadata"], "Private setup differs.")
            print("Prepared", len(ready), "of", len(lock["selected"]), "blocked proposals.")
            return
        payload = run(args.workspace, lock, meta, ready)
    else:
        payload = _json(CARD, CARD_HASH)
    print(json.dumps(verify(payload, lock), sort_keys=True))


if __name__ == "__main__":
    main()
