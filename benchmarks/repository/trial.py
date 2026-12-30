"""Pre-register, verify and execute a paired, read-only local proposal experiment.

Never imports a target repository. Prediction has no access to post-fix trees
or scores through any model tool. Only the proposal phase reads issue text.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import time

from stillbroken.intake import report_text
from workbench import agent, evidence, index, model, rank, tools
from workbench.contract import Catalog, fingerprint, qualified

from . import adapters, snapshots
from .sampling import verify as sampling

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOCK = HERE / "trial.lock.json"
ARMS = ("literal", "workbench", "mini", "aider")
DRIVERS = {"mini": "mini-swe-agent", "aider": "aider-chat"}
BOUNDARY = {
    "sample": {
        "runtime": "4132c9120bca094e78ee38df07f3acb76919c584351003617d949a00670973be",
        "bases": "e53be6e201421ad6e51e4e6682d6b3677480a169fcc8a07c67e3f58c0dca8e79",
        "custody": "5fed5a1e308d74dbd9ba813afd2b2dbb38f7be2baa4ef966994482ec7298c0f0",
    },
    "replication": {
        "runtime": "d7624248b2dd3c0f036cd64cbe859591d519ad0892d59687990db3f1725479a0",
        "bases": "87eed552209130cb2e4e067924410f232d81a80cde1a6d6b614bec48d701c87d",
        "custody": "b3337f547a9a54520354e6c89ffc87e606e96647cec1a3abd7b8a36f9237da98",
    },
}


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def get(path):
    return json.loads(path.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save(path, value):
    path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        file = Path(temp) / "record"
        file.write_text(
            json.dumps(value, allow_nan=False, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.link(file, path)


def source_digests():
    library = (
        "agent",
        "contract",
        "evidence",
        "experiment",
        "expressions",
        "index",
        "isolate",
        "mlx_worker",
        "model",
        "probe_worker",
        "rank",
        "rank_ast",
        "regression",
        "tools",
    )
    files = [
        *(ROOT / "workbench" / (name + ".py") for name in library),
        *(ROOT / "workbench" / name for name in ("mlx.lock.txt", "model.lock.json")),
        *(
            ROOT / "stillbroken" / name
            for name in ("embeddings.py", "potion-int8.bin", "intake.py", "json_input.py")
        ),
        *(
            HERE / name
            for name in (
                "adapters.py",
                "bridge.py",
                "snapshots.py",
                "heads.json",
                "replication.json",
                "trial.py",
                "sampling/freeze.json",
                "aider-chat.lock.txt",
                "mini-swe-agent.lock.txt",
            )
        ),
        ROOT / "docs/repository-trial-plan.md",
    ]
    return {file.relative_to(ROOT).as_posix(): digest(file) for file in sorted(files)}


def metadata():
    return [
        (f"{key}{i:02d}", row)
        for key, group in sampling.verify().items()
        for i, row in enumerate(group["rows"], 1)
    ]


def setup(root):
    """Bind immutable issue identities to inputs. No report bodies or labels read here."""
    bases = {}
    for group, expected in BOUNDARY.items():
        folder = root / group
        require(digest(folder / "bases.json") == expected["bases"], "Changed before-revisions file.")
        require(digest(folder / "sample-lock.json") == expected["custody"], "Changed sampling lock.")
        for row in get(folder / "bases.json"):
            bases[row["repo"], row["number"]] = row["base"]
    rows = []
    revisions = {}
    for case, row in metadata():
        repo = row["repo"]
        revision = snapshots.HEADS[repo]["sha"] if case.startswith("A") else bases[repo, row["number"]]
        if revision not in revisions:
            tree = index.scan(snapshots.location(root / "trees", repo, revision))
            info = tree.info()
            revisions[revision] = {
                "repo": repo,
                "digest": tree.digest,
                "files": info["files"],
                "symbols": info["symbols"],
                "test_files": info["test_files"],
                "tests": info["tests"],
                "truncated": info["truncated"],
            }
        rows.append({"case": case, "revision": revision, "report_sha256": row["sha256"]})
    require(len(rows) == 107 and len(bases) == 35, "Sample size differs.")
    save(
        LOCK,
        {
            "format": 1,
            "frozen_at": now(),
            "python": platform.python_version(),
            "system": platform.system(),
            "machine": platform.machine(),
            "sources": source_digests(),
            "packets": BOUNDARY,
            "arms": list(ARMS),
            "max_steps": tools.MAX_STEPS,
            "max_new_tokens": tools.MAX_TOKENS,
            "seconds": agent.MAX_SECONDS,
            "versions": adapters.VERSIONS,
            "model": model.LOCK["model"],
            "revision": model.LOCK["revision"],
            "trees": revisions,
            "rows": rows,
        },
    )
    print(
        "Sealed",
        len(rows),
        "reports",
        len(revisions),
        "snapshots",
        sum(not item["symbols"] for item in revisions.values()),
        "without public symbols",
        digest(LOCK),
    )


def verify():
    lock = get(LOCK)
    require(
        lock["sources"] == source_digests() and lock["packets"] == BOUNDARY, "Prediction source differs."
    )
    require(lock["arms"] == list(ARMS) and lock["versions"] == adapters.VERSIONS, "Agent cohort differs.")
    expected = metadata()
    require(len(lock["rows"]) == len(expected) == 107, "Wrong cohort sizes.")
    for row, (case, info) in zip(lock["rows"], expected, strict=True):
        require(row["case"] == case and row["report_sha256"] == info["sha256"], "Wrong case identity.")
        require(lock["trees"][row["revision"]]["repo"] == info["repo"], "Wrong case checkout.")
    return lock


def load_reports(root, alt=None):
    identities = metadata()
    if alt:
        raw = get(alt)
    else:
        raw = []
        for group, expected in BOUNDARY.items():
            path = root / group / "private/runtime.json"
            require(digest(path) == expected["runtime"], "Runtime packet changed.")
            raw.extend(get(path))
    sampling.compare([row for _, row in identities], raw)
    cases = {(row["repo"], row["number"]): case for case, row in identities}
    return {
        cases[row["repo"].lower(), row["number"]]: {"title": row["title"], "body": row.get("body") or ""}
        for row in raw
        if not row.get("skip")
    }


def open_tree(root, lock, row):
    rev = row["revision"]
    meta = lock["trees"][rev]
    snap = index.scan(snapshots.location(root / "trees", meta["repo"], rev))
    require(
        snap.digest == meta["digest"] and snap.info()["symbols"] == meta["symbols"],
        "Input checkout changed.",
    )
    return snap


def location_scores(snap, text):
    """Three rankers over the same documents, preserving top-five line evidence."""
    ranking = snap.search(text, limit=5)
    query = rank._Query(text)

    def span(item):
        return [item["path"], item["line"], item["end"]]

    output = {}
    for key, corpus in (("symbols", snap._ranking._symbols), ("tests", snap._ranking._tests)):
        hits = corpus.rank(query)
        result = {
            "candidate_paths": len({hit.row["path"] for hit in hits}),
            "hybrid": list(map(span, ranking[key])),
        }
        for metric in ("bm25", "cosine"):
            ordered = sorted(
                (hit for hit in hits if hit.signals[metric] > 0),
                key=lambda hit: (-hit.signals[metric], hit.row["path"], hit.row["line"]),
            )
            result[metric] = [span(hit.row) for hit in ordered[:5]]
        output[key] = result
    return output


def predict(arm, snap, report, engine, drivers):
    start = time.monotonic()
    text = report_text(report)
    if evidence.PRIVATE.search(text):
        return {"status": "withheld", "plan": None}
    if arm in ("workbench", "literal"):
        result = agent.investigate(snap, report, model=engine if arm == "workbench" else None)
        usage = result["usage"]
        plan = result["plan"]
        actions = result["events"]
        need = result["reason"]
        route = result["route"]
        status = "model_error" if usage["errors"] else "step_limit" if need == "budget" else "ok"
    else:
        library = tools.Library(snap, text)
        usage = adapters.compare(
            arm,
            drivers / DRIVERS[arm] / "bin/python",
            engine,
            library,
            system=tools.TOOLS,
            task=library.packet() + "\n" + tools.TASK,
            steps=tools.MAX_STEPS,
            tokens=tools.MAX_TOKENS,
            timeout=agent.MAX_SECONDS,
        )
        status = usage.pop("status")
        usage.update(rejections=library.rejections, dropped_expectations=library.dropped_expectations)
        plan = library.plan if status == "ok" else None
        need = library.need
        route = arm
        actions = library.actions
    material = None
    if plan:
        catalog = Catalog(snap)
        symbol = catalog.validate(plan["spec"])
        material = {
            "spec": plan["spec"],
            "expected": plan["expected"],
            "origin": plan["origin"],
            "line": plan["line"],
            "name": qualified(symbol),
            "signature": symbol["signature"],
            "doc": symbol["doc"][:300],
        }
    return {
        "status": status,
        "plan": material,
        "need": need,
        "usage": usage,
        "route": route,
        "steps": [a["stage"] for a in actions],
        "elapsed_ms": round(1000 * (time.monotonic() - start)),
    }


def _record(path, call):
    if path.is_file():
        return get(path)
    result = call()
    save(path, result)
    return result


def run(root, alt=None):
    lock = verify()
    require(model.installed() and sys.platform == "darwin", "This run needs local MLX on macOS.")
    out = root / "trial"
    require(not (out / "predictions.lock.json").exists(), "Predictions already sealed.")
    expected = metadata()
    reports = load_reports(root, alt)
    drivers = root / "agents"
    require(
        all((drivers / key / "bin/python").is_file() for key in DRIVERS.values()), "Agent runtime missing."
    )
    engine = model.LocalModel()
    current = None
    manifest = {}
    aggregate = 0
    failures = 0
    try:
        engine.complete([{"role": "user", "content": "Return the JSON object {}."}], tokens=12)
        for i, (row, (_, meta)) in enumerate(zip(lock["rows"], expected, strict=True)):
            case = row["case"]
            withheld = meta["skip"]
            if not withheld and current != row["revision"]:
                snap = open_tree(root, lock, row)
                current = row["revision"]
            report = reports.get(case)
            if not withheld:
                require(report is not None, "Missing report.")
                path = out / "ranks" / (case + ".json")
                _record(path, lambda: location_scores(snap, report_text(report)))
                manifest[path.relative_to(out).as_posix()] = digest(path)
            shift = i % len(ARMS)
            for arm in ARMS[shift:] + ARMS[:shift]:
                path = out / "proposals" / f"{case}-{arm}.json"

                def collect():
                    if withheld:
                        return {"status": "withheld", "plan": None}
                    try:
                        return predict(arm, snap, report, engine, drivers)
                    except (
                        ValueError,
                        TypeError,
                        RecursionError,
                        OverflowError,
                        KeyError,
                        IndexError,
                        UnicodeError,
                    ):
                        return {"status": "invalid", "plan": None}
                    except (OSError, RuntimeError, TimeoutError):
                        return {"status": "worker_error", "plan": None}

                result = _record(path, collect)
                manifest[path.relative_to(out).as_posix()] = digest(path)
                if result["status"] not in ("ok", "step_limit", "withheld"):
                    failures += 1
                aggregate += 1
            print(
                f"Finished {i + 1}/{len(expected)} · {aggregate} paired arm records · {failures} errors",
                flush=True,
            )
    finally:
        engine.close()
    verify()
    save(out / "predictions.lock.json", {"sealed_at": now(), "trial": digest(LOCK), "files": manifest})
    print("Proposals sealed", fingerprint(manifest), flush=True)


def check_results(root):
    lock = verify()
    out = root / "trial"
    record = get(out / "predictions.lock.json")
    require(digest(LOCK) == record["trial"], "Unexpected trial lock.")
    files = record["files"]
    expected = {f"proposals/{row['case']}-{arm}.json" for row in lock["rows"] for arm in ARMS}
    expected.update(f"ranks/{case}.json" for case, meta in metadata() if not meta["skip"])
    require(set(files) == expected, "Missing proposal records.")
    for file, sha in files.items():
        require(digest(out / file) == sha, "A proposal changed.")
    return record


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("seal", "verify", "predict", "check"))
    parser.add_argument("--workspace", type=Path, default=ROOT / ".work/flagship")
    parser.add_argument(
        "--reports", type=Path, help="Alternate offline JSON array of the same non-withheld reports"
    )
    args = parser.parse_args()
    if args.phase == "seal":
        setup(args.workspace)
    elif args.phase == "verify":
        lock = verify()
        print("Input and decision rules verified", len(lock["rows"]), digest(LOCK))
    elif args.phase == "predict":
        run(args.workspace, args.reports)
    else:
        record = check_results(args.workspace)
        print("Private artifacts verified", len(record["files"]))


if __name__ == "__main__":
    main()
