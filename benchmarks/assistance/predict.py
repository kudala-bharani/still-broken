"""Freeze source and packet identities, then save one result per method and case."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import sys

from benchmarks.repository.trial import digest, get, save, now, require
from stillbroken.intake import report_text
from workbench import intent_review, model

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEFAULT = ROOT / ".work/flagship"
LOCK = HERE / "plan.json"
ARMS = ("rules", "local")
SETS = {"synthetic": ("assist-blind", "S", 60), "reports": ("assist-real", "R", 14)}
# Received from independent curators. No outcomes or operations in the public plan.
PINS = {
    "synthetic": {
        "reports.json": "c6a1de880a13199fd0406e4db9c0237ab32073b4d1e7d30377c6371608405797",
        "labels.json": "dc29ac790d9ac35e23eb5fb8e3a22e81bd3cdb2a20c894e92233adc0002910ed",
        "method.md": "88c320a84bc5a75161e7e327f5edc8a5ed2c9552cba54e07ce156339fdb72f5d",
        "lock.json": "a1631af89e93195425298eff33544bce1e0ba0eb0359761555ef0203d316b44a",
    },
    "reports": {
        "precommit.json": "86c3c620fee512637dae86bc0dbb4d4c2ae49693590b69f295c3bf5da06a517c",
        "manifest.json": "8496058e7e317049c4ab95ca07b61f15cf6743ebb4749e35ac11b6d1e9fe083a",
        "reports.json": "c56b44d510ced167f7badbbed550641eba580d94bf3b7af93e762472d1165aa6",
        "labels.json": "da2012468196b163c9a1e7bc24f25fbc89bac2cc8293a440ed5fcb6522891279",
        "lock.json": "7de399f77ce6a43159415295b3ba510ef288ab872beec71df1890073e1718656",
    },
}


def policy():
    names = [
        "answer_spans",
        "intent_review",
        "check_privacy",
        "intent",
        "expressions",
        "contract",
        "evidence",
        "model",
        "mlx_worker",
        "tools",
    ]
    sources = [
        *(f"workbench/{name}.py" for name in names),
        "workbench/model.lock.json",
        "stillbroken/intake.py",
        "stillbroken/json_input.py",
        "docs/result-review-plan.md",
        "benchmarks/assistance/predict.py",
    ]
    return {
        "pins": PINS,
        "sources": {file: digest(ROOT / file) for file in sources},
        "engine": model.LOCK["model"],
        "revision": model.LOCK["revision"],
        "budget": intent_review.LIMIT,
        "component": intent_review.VERSION,
        "arms": list(ARMS),
        "samples": {k: n for k, (_, _, n) in SETS.items()},
    }


def verify():
    lock = get(LOCK)
    require(lock["policy"] == policy(), "Source, budget or packet identities changed.")
    return lock


def packet(root, group, name):
    path = root / SETS[group][0] / name
    require(not path.is_symlink() and digest(path) == PINS[group][name], "Packet differs.")
    return get(path)


def ids(group):
    _, prefix, n = SETS[group]
    return [f"{prefix}{i:02}" for i in range(1, n + 1)]


def cases(root, group):
    items = packet(root, group, "reports.json")
    require([row["id"] for row in items] == ids(group), "Unexpected samples.")
    for item in items:
        require(
            set(item) == {"id", "title", "body", "call"} and all(type(v) is str for v in item.values()),
            "Invalid input fields.",
        )
        report = {k: item[k] for k in ("title", "body")}
        yield item["id"], report_text(report).replace("\r\n", "\n").replace("\r", "\n"), item["call"]


def predict(root, groups):
    lock = verify()
    require(
        sys.platform == "darwin" and platform.python_version() == lock["python"] and model.installed(),
        "Use the pinned Python and local model on macOS.",
    )
    path = root / "assistance"
    require(not (path / "sealed.json").exists(), "Existing prediction seal.")
    engine = model.LocalModel()
    records = {}
    try:
        engine.complete([{"role": "user", "content": "Reply with {}."}], tokens=12)
        for group in groups:
            for number, (key, text, call) in enumerate(cases(root, group), 1):
                for mode in ARMS:
                    one = path / f"{key}-{mode}.json"
                    if not one.exists():
                        try:
                            info, usage = intent_review.suggest(
                                text, call, engine=engine if mode == "local" else None
                            )
                            value = {"info": info, "usage": usage}
                        except (
                            ValueError,
                            TypeError,
                            RuntimeError,
                            OSError,
                            OverflowError,
                            RecursionError,
                        ):
                            value = {"info": None, "usage": {"errors": 1}}
                        save(one, value)
                    records[one.name] = digest(one)
                if number % 5 == 0 or number == SETS[group][2]:
                    print(group, "completed", number, "of", SETS[group][2], flush=True)
    finally:
        engine.close()
    verify()
    save(path / "sealed.json", {"plan": digest(LOCK), "at": now(), "groups": groups, "records": records})


def sealed(root):
    verify()
    path = root / "assistance"
    seal = get(path / "sealed.json")
    require(
        seal["groups"] in (list(SETS), ["synthetic"]) and seal["plan"] == digest(LOCK),
        "Invalid sample seal.",
    )
    names = {f"{key}-{mode}.json" for group in seal["groups"] for key in ids(group) for mode in ARMS}
    require(
        set(seal["records"]) == names
        and all(seal["records"][name] == digest(path / name) for name in names),
        "Predictions changed.",
    )
    return seal


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["freeze", "run", "verify", "private"])
    parser.add_argument("--workspace", type=Path, default=DEFAULT)
    parser.add_argument("--synthetic-only", action="store_true")
    args = parser.parse_args()
    if args.phase == "freeze":
        for kind, pins in PINS.items():
            for name, stamp in pins.items():
                require(digest(args.workspace / SETS[kind][0] / name) == stamp, "Packet identity mismatch.")
        save(LOCK, {"frozen": now(), "policy": policy(), "python": platform.python_version()})
    if args.phase == "run":
        predict(args.workspace, ["synthetic"] if args.synthetic_only else list(SETS))
    if args.phase in ("private", "run"):
        print("Sealed", len(sealed(args.workspace)["records"]), "decisions.")
    else:
        print("Verified", verify()["policy"]["samples"])


if __name__ == "__main__":
    main()
