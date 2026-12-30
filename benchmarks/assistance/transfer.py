"""Seal a paired transfer test without pair assignments or labels in the predictor."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import sys

from benchmarks.repository.trial import digest, get, save, now, require
from stillbroken.intake import report_text
from workbench import intent_review, result_review, model
from . import predict as first

LOCK = first.HERE / "transfer-plan.json"
ARMS = ("original", "rules", "local")
IDS = tuple(f"T{i:02}" for i in range(1, 81))
PINS = {
    "reports.json": "e158d6b15f049baabe897b13d464f96f61ee4a8a618883736bbd20c5bd5829d0",
    "labels.json": "f9b9bca8d8f84a85da5c5b43687ca60c8b5ac9436d9fdaaacef9d478e9bdd6ef",
    "method.md": "8168be398410a1883a6d06fbae8c40c138eab115d9d265118d1501ffdda51cb5",
    "lock.json": "ab51cbedf195fb2d2002ffba76df845f460d74d20ae07ce2fd0f5d6d2744c4b9",
}


def policy():
    base = first.verify()["policy"]
    sources = [
        *base["sources"],
        "workbench/result_review.py",
        "workbench/alignment.py",
        "workbench/claims.py",
        "docs/result-transfer-plan.md",
        "benchmarks/assistance/transfer.py",
    ]
    require(result_review.LIMIT == base["budget"], "Unequal budgets.")
    return {
        "sources": {k: digest(first.ROOT / k) for k in sources},
        "engine": base["engine"],
        "revision": base["revision"],
        "budget": base["budget"],
        "components": [base["component"], result_review.VERSION],
        "pins": PINS,
        "arms": list(ARMS),
        "pairs": 40,
    }


def verify():
    lock = get(LOCK)
    require(lock["policy"] == policy(), "Transfer sources or configuration changed.")
    return lock


def packet(folder):
    for name, stamp in PINS.items():
        path = folder / name
        require(not path.is_symlink() and digest(path) == stamp, "Transfer packet changed.")


def cases(folder):
    path = folder / "reports.json"
    require(digest(path) == PINS[path.name], "Transfer inputs changed.")
    rows = get(path)
    require(tuple(r["id"] for r in rows) == IDS, "Unexpected inputs.")
    for item in rows:
        require(
            set(item) == {"id", "title", "body", "call"} and all(type(v) is str for v in item.values()),
            "Unexpected fields.",
        )
        text = report_text({k: item[k] for k in ("title", "body")})
        yield item["id"], text.replace("\r\n", "\n").replace("\r", "\n"), item["call"]


def _one(arm, text, call, engine):
    module = intent_review if arm == "original" else result_review
    try:
        info, usage = module.suggest(text, call, engine=None if arm == "rules" else engine)
        return {"info": info, "usage": usage}
    except (ValueError, TypeError, RuntimeError, OSError, OverflowError, RecursionError):
        return {"info": None, "usage": {"errors": 1}}


def predict(root, source):
    lock = verify()
    require(
        sys.platform == "darwin" and platform.python_version() == lock["python"] and model.installed(),
        "Use the pinned local runtime.",
    )
    path = root / "transfer"
    seal = path / "predictions.lock.json"
    require(not seal.exists(), "Predictions already sealed.")
    engine = model.LocalModel()
    records = {}
    try:
        engine.complete([{"role": "user", "content": "Reply with {}."}], tokens=12)
        for i, (key, text, call) in enumerate(cases(source), 1):
            for arm in ARMS:
                file = path / f"{key}-{arm}.json"
                if not file.exists():
                    save(file, _one(arm, text, call, engine))
                records[file.name] = digest(file)
            if i % 10 == 0:
                print("Recorded", len(records), "decisions.", flush=True)
    finally:
        engine.close()
    verify()
    save(seal, {"plan": digest(LOCK), "at": now(), "records": records})


def sealed(root):
    lock = verify()
    path = root / "transfer"
    seal = get(path / "predictions.lock.json")
    names = {f"{key}-{arm}.json" for key in IDS for arm in ARMS}
    require(
        seal["at"] >= lock["frozen"]
        and seal["plan"] == digest(LOCK)
        and set(seal["records"]) == names
        and all(digest(path / k) == seal["records"][k] for k in names),
        "Transfer seal mismatch.",
    )
    return seal


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("freeze", "run", "verify", "private", "build", "check", "score"))
    parser.add_argument("--workspace", type=Path, default=first.DEFAULT)
    parser.add_argument("--source", type=Path, default=first.HERE / "pairs")
    args = parser.parse_args()
    if args.phase == "freeze":
        packet(args.source)
        save(LOCK, {"frozen": now(), "policy": policy(), "python": platform.python_version()})
    if args.phase == "run":
        predict(args.workspace, args.source)
        print("Sealed", len(sealed(args.workspace)["records"]), "decisions.")
    elif args.phase in ("freeze", "verify"):
        print("Verified", verify()["policy"]["pairs"], "pairs.")
    else:
        from . import transfer_score

        transfer_score.report(args.phase, args.workspace, args.source)


if __name__ == "__main__":
    main()
