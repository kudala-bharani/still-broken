"""Score new transformation reports without modifying earlier frozen cohorts."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import sys
import time

from benchmarks.repository import adapters, trial
from benchmarks.repository.trial import ROOT, digest, get, save, now, require
from stillbroken.intake import report_text
from workbench import (
    agent,
    projections as checks,
    contract,
    evidence,
    guided as guide,
    investigator,
    index,
    model,
    tools,
)
from . import suite as legacy

HERE = legacy.HERE
DEFAULT = legacy.DEFAULT
ARMS = ("workbench", "v3", "literal", "mini", "aider")
STUDIES = (*legacy.STUDIES, "G")
KINDS = {**legacy.KINDS, "G": "structured"}


def arms(group):
    require(group in STUDIES, "Unknown cohort.")
    return ARMS if group == "G" else legacy.arms(group)


def provider(group):
    if group != "G":
        return legacy.provider(group)
    from . import structured

    return structured


def code():
    additions = [
        *(ROOT / "workbench" / (name + ".py") for name in ("guided", "claims", "projections")),
        ROOT / "docs/transform-trial-plan.md",
        HERE / "final.py",
        HERE / "structured.py",
    ]
    return {**legacy.code(), **{p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(additions)}}


def directory(root, group):
    require(group in STUDIES, "Unknown cohort.")
    return root / "followup" / group


def folder(group):
    require(group in STUDIES, "Unknown cohort.")
    return HERE / group


def policy(group):
    if group != "G":
        return legacy.policy(group)
    data = provider(group)
    return {
        "format": 1,
        "group": group,
        "sources": code(),
        "sampling": data.PINS,
        "loader": digest(Path(data.__file__)),
        "reports": data.RUNTIME,
        "arms": list(ARMS),
        "versions": adapters.VERSIONS,
        "model": model.LOCK["model"],
        "revision": model.LOCK["revision"],
        "steps": tools.MAX_STEPS,
        "tokens": tools.MAX_TOKENS,
        "seconds": agent.MAX_SECONDS,
        "planner": guide.PLANNER_VERSION,
        "prior": digest(trial.LOCK),
    }


def prepare(root, group):
    if group != "G":
        return legacy.prepare(root, group)
    data = provider(group)
    rules = policy(group)
    entries = data.rows()
    trees = {}
    for row in entries:
        path = data.location(root, row["repo"], row["base"])
        snap = index.scan(path)
        info = snap.info()
        trees[row["case"]] = {
            "digest": snap.digest,
            **{k: info[k] for k in ("files", "symbols", "tests", "test_files", "truncated")},
        }
    save(
        folder(group) / "plan.json",
        {
            "policy": rules,
            "frozen_at": now(),
            "python": platform.python_version(),
            "machine": platform.machine(),
            "system": platform.system(),
            "rows": entries,
            "trees": trees,
        },
    )
    print("Frozen", len(entries), "cases.", sum(x["truncated"] for x in trees.values()), "partial indexes.")


def verify(group):
    if group != "G":
        return legacy.verify(group)
    target = folder(group) / "plan.json"
    lock = get(target)
    require(lock["policy"] == policy(group), "Planner, evidence or sampling policy changed.")
    rows = provider(group).rows()
    require(lock["rows"] == rows and set(lock["trees"]) == {r["case"] for r in rows}, "Input rows differ.")
    require(len(rows) == len(lock["trees"]) > 0, "Incomplete study.")
    return lock


def tree(root, lock, row):
    if lock["policy"]["group"] != "G":
        return legacy.tree(root, lock, row)
    data = provider(lock["policy"]["group"])
    snap = index.scan(data.location(root, row["repo"], row["base"]))
    require(snap.digest == lock["trees"][row["case"]]["digest"], "Input tree changed.")
    return snap


def predict(arm, snap, report, engine, drivers):
    require(arm in ARMS, "Unknown planner.")
    if arm == "v3":
        return legacy.predict("workbench", snap, report, engine, drivers)
    start = time.monotonic()
    text = report_text(report)
    if evidence.PRIVATE.search(text):
        return {"status": "withheld", "plan": None}
    catalog = contract.Catalog(snap)
    if arm in ("workbench", "literal"):
        result = guide.investigate(snap, report, model=engine if arm == "workbench" else None)
        usage = result["usage"]
        plan = result["plan"]
        actions = result["events"]
        need = result["reason"]
        route = result["route"]
        status = "model_error" if usage["errors"] else "step_limit" if need == "budget" else "ok"
    else:
        options, _ = guide.candidates(text, catalog)
        library = guide.Library(snap, text, catalog, options)
        system, task = library.prompt()
        usage = adapters.compare(
            arm,
            drivers / trial.DRIVERS[arm] / "bin/python",
            engine,
            library,
            system=system,
            task=task,
            steps=tools.MAX_STEPS,
            tokens=tools.MAX_TOKENS,
            timeout=agent.MAX_SECONDS,
        )
        status = usage.pop("status")
        usage.update(rejections=library.rejections, dropped_expectations=library.dropped_expectations)
        choice = investigator.present(library.plan, catalog) if status == "ok" else None
        plan = guide.refine(choice, text, catalog)
        need = library.need
        route = arm
        actions = library.actions
    proposal = None
    if plan:
        call, row, _ = checks.describe(plan["spec"], catalog, plan["expected"])
        require(
            checks.parse_call(call, catalog) == plan["spec"], "The editor cannot round-trip this input."
        )
        proposal = {k: plan[k] for k in ("spec", "expected", "origin", "line")}
        proposal.update(name=contract.qualified(row), signature=row["signature"], doc=row["doc"][:300])
    return {
        "status": status,
        "need": need,
        "route": route,
        "steps": [s["stage"] for s in actions],
        "plan": proposal,
        "usage": usage,
        "elapsed_ms": round((time.monotonic() - start) * 1000),
    }


def run(root, group, alt=None):
    if group != "G":
        return legacy.run(root, group, alt)
    lock = verify(group)
    data = provider(group)
    place = directory(root, group) / "trial"
    require(not (place / "predictions.lock.json").exists(), "Predictions already frozen.")
    require(sys.platform == "darwin" and model.installed(), "Use macOS with the pinned model installed.")
    require(lock["python"] == platform.python_version(), "Use the pinned Python version.")
    drivers = root / "agents"
    require(
        all((drivers / v / "bin/python").is_file() for v in trial.DRIVERS.values()), "Missing framework."
    )
    reports = data.reports(root, alt)
    engine = model.LocalModel()
    manifest = {}
    errors = 0
    try:
        engine.complete([{"role": "user", "content": "Reply with {}."}], tokens=12)
        for i, row in enumerate(lock["rows"]):
            case = row["case"]
            snap = tree(root, lock, row)
            report = reports[case]
            shift = i % len(ARMS)
            for arm in ARMS[shift:] + ARMS[:shift]:
                path = place / "proposals" / f"{case}-{arm}.json"
                if not path.exists():
                    try:
                        result = predict(arm, snap, report, engine, drivers)
                    except (
                        ValueError,
                        TypeError,
                        KeyError,
                        RecursionError,
                        UnicodeError,
                        AssertionError,
                        OverflowError,
                        IndexError,
                        AttributeError,
                    ):
                        result = {"status": "invalid", "plan": None}
                    except (RuntimeError, OSError, TimeoutError):
                        result = {"status": "worker_error", "plan": None}
                    save(path, result)
                item = get(path)
                errors += int(item["status"] not in ("ok", "step_limit", "withheld"))
                manifest[path.name] = digest(path)
            print(
                f"{group} · finished {i + 1}/{len(lock['rows'])} · {len(manifest)} decisions · {errors} errors",
                flush=True,
            )
    finally:
        engine.close()
    verify(group)
    save(
        place / "predictions.lock.json",
        {"at": now(), "study": digest(folder(group) / "plan.json"), "records": manifest},
    )
    print("Locked", len(records(root, group)), "decisions.")


def records(root, group):
    if group != "G":
        return legacy.records(root, group)
    lock = verify(group)
    base = directory(root, group) / "trial"
    packet = get(base / "predictions.lock.json")
    require(
        packet["study"] == digest(folder(group) / "plan.json") and packet["at"] >= lock["frozen_at"],
        "Unexpected run.",
    )
    lookup = {(row["case"], arm): f"{row['case']}-{arm}.json" for row in lock["rows"] for arm in ARMS}
    require(set(packet["records"]) == set(lookup.values()), "Missing arm records.")
    items = {}
    for key, name in lookup.items():
        path = base / "proposals" / name
        require(digest(path) == packet["records"][name], "Prediction differs.")
        items[key] = get(path)
    return items


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("group", choices=STUDIES)
    parser.add_argument("phase", choices=["prepare", "verify", "run", "check"])
    parser.add_argument("--workspace", type=Path, default=DEFAULT)
    parser.add_argument("--reports", type=Path)
    opt = parser.parse_args()
    if opt.phase == "prepare":
        prepare(opt.workspace, opt.group)
    elif opt.phase == "verify":
        print("Verified", len(verify(opt.group)["rows"]), "input rows.")
    elif opt.phase == "run":
        run(opt.workspace, opt.group, opt.reports)
    else:
        print("Verified", len(records(opt.workspace, opt.group)), "private records.")


if __name__ == "__main__":
    main()
