"""Post-evaluation corrections. Store the changed decisions, keeping first attempts intact."""

from __future__ import annotations

from pathlib import Path

from . import field_recheck as study
from .evidence_data import BASE, ROOT, digest, load, now

UPDATE = BASE / "editor-update.json"
SOURCES = ("stillbroken/report_fit.py", "stillbroken/releases.py", "stillbroken/installation.py")
FILES = (
    *SOURCES,
    "benchmarks/editor_update.py",
    "benchmarks/recheck-lock.json",
    "benchmarks/recheck-results.json",
)


def _source(name: str) -> Path:
    # Two files gained routing for example replay after the final recheck.
    # Preserve and check the exact original bytes against the original locks.
    if name in {"stillbroken/server.py", "benchmarks/editor_update.py"}:
        return BASE / "archive" / "pre-lab" / Path(name).name
    return ROOT / name


def verify_archives(directory: Path | None = None):
    for version, module in enumerate((*study.ARCHIVES, study), start=1):
        manifest = load(module.LOCK)
        if load(module.RESULTS)["lock"] != digest(module.LOCK):
            raise ValueError(f"Different freeze in revision {version}.")
        for name, value in manifest["files"].items():
            source = _source(name)
            if name in SOURCES:
                source = BASE / "archive" / f"fit-v{version}" / source.name
            if digest(source) != value:
                raise ValueError(f"Revision {version} differs at {name}.")
        if directory:
            for item, expected in manifest["inputs"].items():
                if digest(directory / item) != expected:
                    raise ValueError(f"An input to revision {version} changed.")


def measure(directory: Path):
    """Replay all original inputs, permitting only a new editor decision per row."""
    verify_archives(directory)
    records = [
        *study.previous.synthetic(),
        *study.previous.third.public(directory),
        *study.previous.final_public(directory),
    ]
    for name in (*study.FRESH, "fieldtest_versions"):
        records.extend(study.additional(directory, name))
    started = now()
    groups = study.previous.third.compare(records)
    earlier = load(study.RESULTS)["groups"]
    if groups.keys() != earlier.keys():
        raise ValueError("Different cohorts.")
    changes = []
    for key, rows in groups.items():
        for old, new in zip(earlier[key], rows, strict=True):
            if {**old, "after": new["after"]} != new:
                raise ValueError("Reference, baseline or input drift.")
            if new["after"] != old["after"]:
                changes.append(
                    dict(group=key, sha256=old["sha256"], before=old["after"], after=new["after"])
                )
    return dict(
        started=started,
        finished=now(),
        comparisons=len(records),
        files={k: digest(_source(k)) for k in FILES},
        changes=changes,
    )


def current():
    """Apply recorded changes for display and scoring only. The planner never reads any records."""
    update = load(UPDATE)
    if update["files"] != {k: digest(_source(k)) for k in FILES}:
        raise ValueError("The current editor differs from the last measured version.")
    data = load(study.RESULTS)
    rows = {(k, r["sha256"]): r for k, group in data["groups"].items() for r in group}
    if len(rows) != update["comparisons"]:
        raise ValueError("Different input count.")
    for change in update["changes"]:
        row = rows.pop((change["group"], change["sha256"]))
        if row["after"] != change["before"]:
            raise ValueError("Prior decision changed.")
        row["after"] = change["after"]
    data.update(
        started=update["started"], finished=update["finished"], summary=study.summary(data["groups"])
    )
    return data
