"""Freeze and run paired issue measurements. Only compact records leave the private staging area."""

from __future__ import annotations

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import platform

from stillbroken import runner, service
from stillbroken.intake import REPOSITORIES, report_text
from stillbroken.lab import service as lab
from stillbroken.lab.contract import digest as checksum
from stillbroken.lab.engine import _without_paths

from .coverage_score import ARMS, executable, labels, require, summary, check_item
from .evidence_data import BASE, ROOT, digest, load, now, run_editor
from .public_sources import identity

SAMPLES = {"holdout": 138, "reserve": 112, "development": 240, "followup": 122}
STAGES = {"holdout": ("development", "holdout"), "final": ("development", "holdout", "reserve", "followup")}
MODEL_INPUTS = (
    "web/src/api.ts",
    "web/tests/workflow.mjs",
    "web/tests/repair.mjs",
    "benchmarks/evidence_study.py",
    "benchmarks/evidence_data.py",
    "benchmarks/coverage_run.py",
    "benchmarks/coverage_score.py",
    "benchmarks/coverage-audit.json",
    "benchmarks/editor-update.json",
    "benchmarks/recheck-results.json",
    "docs/coverage-plan.md",
    "docs/coverage-review.md",
    "docs/coverage-followup-plan.md",
    "benchmarks/coverage-diagnosis.json",
    "docs/coverage-audit.md",
    "benchmarks/coverage_labels.py",
    "benchmarks/coverage-format.json",
    "benchmarks/coverage-holdout-lock.json",
    "benchmarks/coverage-holdout.json",
)


def record(path, obj):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def lock_path(stage):
    return BASE / f"coverage-{stage}-lock.json"


def result_path(stage):
    return BASE / f"coverage-{stage}.json"


def _triage(work, stage):
    return {g: digest(work / "triage" / f"{g}.json") for g in STAGES[stage] if g != "development"}


def freeze(work, stage):
    require(stage == "final", "First round already recorded.")
    verify_sources("holdout")
    files = [*(ROOT / f for f in MODEL_INPUTS)]
    for ext in ("*.py", "*.json", "*.bin"):
        files.extend(sorted((ROOT / "stillbroken").rglob(ext)))
    inputs = {}
    for group in STAGES[stage]:
        folder = work / group
        if group == "development":
            inputs[group] = {"issues.json": digest(folder / "issues.json")}
            require(
                digest(folder / "audit.json") == digest(BASE / "coverage-audit.json"),
                "Development review changed.",
            )
        else:
            frozen = load(folder / "freeze.json")
            for item, hexdigest in frozen["sha256"].items():
                require(digest(folder / item) == hexdigest, "Collection changed after sampling.")
            inputs[group] = {**frozen["sha256"], "freeze.json": digest(folder / "freeze.json")}
    record(
        lock_path(stage),
        {
            "frozen": now(),
            "triage": _triage(work, stage),
            "runtime": platform.python_version(),
            "files": {f.relative_to(ROOT).as_posix(): digest(f) for f in files},
            "inputs": inputs,
        },
    )


def verify_sources(stage, work=None):
    manifest = load(lock_path(stage))
    for name, value in manifest["files"].items():
        source = ROOT / name
        archive = BASE / "archive" / f"coverage-{stage}" / name
        if archive.is_file() and work is None:
            source = archive
        require(digest(source) == value, f"Source changed since {stage} freeze at {name}.")
    if work is not None:
        require(
            _triage(work, stage) == manifest["triage"],
            "The independent triage changed.",
        )
        require(
            platform.python_version() == manifest["runtime"], "Use the exact recorded Python interpreter."
        )
        for group, files in manifest["inputs"].items():
            for name, value in files.items():
                require(digest(work / group / name) == value, f"An input changed for {group}.")


def _normalize(raw, group, index, blocked):
    skip = bool(raw.get("skip")) or identity(raw) in blocked
    row = {k: raw[k] for k in ("repo", "number", "created_at", "sha256")}
    repo, num = identity(row)
    if group == "development":
        stratum = raw["group"]
    else:
        stratum = REPOSITORIES.get(repo, "downstream")
    row.update(skip=skip, stratum=stratum, baseline="withheld" if skip else None, upgrade=None)
    if skip:
        return row, None
    report = {k: raw[k] for k in ("title", "body")}
    require(
        sha256(report_text(report).encode()).hexdigest() == row["sha256"],
        f"Input drift at {group} row {index}.",
    )
    return row, {**report, "repo": repo}


def _fixed(action):
    request = action["run"]
    spec = request["params"]
    probe = next(p for p in runner.catalog() if p["id"] == request["probe_id"])
    package = probe["package"]
    checks = runner.preview_checks(probe["id"], spec)
    description = {
        "package": package,
        "operation": probe["label"],
        "inputs": spec,
        "scope": probe["description"],
        "observes": [{"label": c["label"], "call": c["code"]} for c in checks if c["kind"] == "symptom"],
    }
    matrix = service.investigate(request)["matrix"]
    readings = {}
    for row in matrix["releases"]:
        readings[row["version"]] = (
            None
            if row["status"] == "error"
            else {c["label"]: c["observed"] for c in row["checks"] if c["kind"] == "symptom"}
        )
    return description, probe["id"], request["reported"], readings, readings


def _example(payload, draft):
    example = draft["candidates"][0]
    package = draft["package"]
    spec = example["spec"]
    operation = next(spec[k] for k in ("function", "operation", "action") if k in spec)
    description = {
        "package": package,
        "operation": example["summary"],
        "inputs": spec,
        "scope": example["limit"],
        "observes": {
            "click": "Conversion, calls, parsed parameters, captured output, conversion count or exception as specified.",
            "pydash": "Return value and container type, or exception class. No mutable side effects.",
            "python-dateutil": "The literal parsed date with offset, type and warning categories, calendar arithmetic result, recurrence list, or exception type. No time zone database lookup.",
            "markdown": "HTML as inert text, or exception. Instance conversions also report available table of contents or metadata if configured.",
            "jsonpath-ng": "Parse acceptance, node types, matched values with paths, mutation results or exception, according to operation.",
        }[package],
    }
    if package == "python-dateutil" and operation in ("rrule", "rrulestr"):
        description["observes"] = (
            "Ordered list of timestamps, one occurrence or its absence according to the query, warning categories or exception type."
        )
    if package == "python-dateutil" and (
        operation in ("easter", "tzstr", "series") or spec.get("construct")
    ):
        description["observes"] = example["limit"]
    if package == "markdown" and operation in ("slugify", "slugify_unicode"):
        description["observes"] = (
            "The heading identifier generated from the literal label and separator, or exception."
        )
    if package == "pydash" and "observe" in spec:
        watch = spec["observe"]
        if isinstance(watch, dict):
            description["observes"] = (
                "Whether the merge result and source share the same nested mapping or list at the stated key."
                if "shared_key" in watch
                else "Direct partial call and mapped call, including exception types."
            )
        else:
            description["observes"] = {
                "array": "Array state after the call, or exception.",
                "mapping": "Return value and mapping after lookup, or exception.",
                "bounds": "Which sampler is requested and its two bounds. Fixed recorders replace random draws.",
                "attempts": "Numbers of the attempts that reached a fixed callback during repeated ValueError failures, with zero delay.",
                "chunk_outcome": "Chunks returned or the exception type when the stated large integer is the chunk size.",
            }[watch]
    if package == "click" and operation not in (
        "invoke",
        "convert",
        "call",
        "runner",
        "stderr",
        "reuse",
        "count",
    ):
        description["observes"] = {
            "parse": "Only parameter parsing, accepted values and parsing errors.",
            "help": "Rendered help text and exception type.",
        }.get(operation, example["limit"])
    if package == "click" and spec.get("action") == "contract":
        description["observes"] = {
            "binding": "Declared parameter names and missing or unexpected callback keywords.",
            "help_layout": "Rendered description, option order by short or long form, and presence of all help aliases.",
            "declaration": "Name and usage of the decorated command, or exception type.",
            "version_declaration": "Whether the version decorator attaches a parameter, or exception type.",
            "callable_default": "The type produced by Option.get_default, or exception type.",
            "hidden_empty": "Acceptance of an empty hidden response, prompt output and exit code.",
            "registration": "Registered subcommands, calls, output, exit code or exception.",
            "root_args": "Leftover arguments and the selected subcommand, calls, output, exit code or exception.",
            "legacy_callback": "Legacy warning, callbacks, output, exit code or exception.",
        }.get(operation, "Ordered steps, parsed calls, captured output, exit code or exception type.")
    if package == "click" and spec.get("action") == "public_api":
        description["observes"] = {
            "progress": "Progress positions and output on entering the context, or exception.",
            "output": "Captured stream output as text or bytes, or exception.",
            "signature": "Public parameter names, kinds, required arguments and literal defaults, or exception.",
            "constructor": "Construction, object type and bounded public fields, or exception.",
            "member": "Presence and literal value of one public member, or exception.",
            "exception": "The stated error attribute, text or rendered message, or exception.",
            "type_method": "The stated type method result or exception.",
        }[operation]
    result = lab.investigate({**payload, "confirmed": True, "id": example["id"]})
    readings = {r["version"]: r["result"] for r in result["releases"]}
    reduced = {v: _without_paths(package, spec, r) if r else None for v, r in readings.items()}
    return description, operation, draft["reported"]["version"], readings, reduced


def _store(row, arm, report, proposal, packet):
    description, operation, reported, readings, reduced = proposal
    key = checksum([row["sha256"], description])[:12]
    require(key not in packet, "Repeated masked key.")
    grouped = defaultdict(list)
    for version, obs in readings.items():
        if obs is not None:
            grouped[checksum(obs)].append(version)
    by_value = [
        {"versions": versions, "observation": readings[versions[0]]} for versions in grouped.values()
    ]
    packet[key] = {
        "text": report_text(report),
        "upstream_package": REPOSITORIES.get(report["repo"]),
        "check": description,
        "outcomes": by_value,
    }
    row[arm] = {
        "key": key,
        "package": description["package"],
        "operation": operation,
        "input_sha256": checksum(description),
        "readout_sha256": checksum(readings),
        "observed": [v for v, r in readings.items() if r is not None],
        "failed": [v for v, r in readings.items() if r is None],
        "variants": len(grouped),
        "variants_without_paths": len({checksum(r) for r in reduced.values() if r is not None}),
        "reported": reported,
    }


def measure(rows_with_reports, packet):
    active = [item for _, item in rows_with_reports if item]
    original = iter(run_editor(active))
    for row, report in rows_with_reports:
        if not report:
            continue
        earlier = next(original)
        require(earlier["sha256"] == row["sha256"], "The two planners received different text.")
        action = earlier["after"]
        row.update(baseline=action["status"], upgrade=action.get("candidate"))
        if action.get("run"):
            _store(row, "fixed", report, _fixed(action), packet)
        payload = {
            "report": {"title": report["title"], "body": report["body"], "repository": report["repo"]}
        }
        draft = lab.plan(payload)
        if draft["candidates"]:
            _store(row, "example", report, _example(payload, draft), packet)
    return [row for row, _ in rows_with_reports]


def repeated(groups, packet):
    """Keep both original grades when inputs, operation and observations are unchanged."""
    first = load(result_path("holdout"))["groups"]
    for name, old in first.items():
        for before, after in zip(old, groups[name], strict=True):
            require(
                all(
                    before[k] == after[k]
                    for k in ("repo", "number", "sha256", "baseline", "upgrade", "skip")
                ),
                "Changed sample or baseline.",
            )
            for arm in ARMS:
                original = before.get(arm)
                item = after.get(arm)
                if original and item and item == {k: v for k, v in original.items() if k != "reviews"}:
                    item["reviews"] = original["reviews"]
                    del packet[item["key"]]
                elif arm == "fixed":
                    require(not original and not item, "Fixed arm changed.")


def predict(work, stage):
    verify_sources(stage, work)
    started = now()
    folder = work / f"review-{stage}"
    folder.mkdir(exist_ok=False)
    groups = {}
    packet = {}
    blocked = {identity(r) for r in load(BASE / "coverage-audit.json") if r["blocker"] == "out_of_scope"}
    for name in STAGES[stage]:
        inputs = load(work / name / "issues.json")
        require(len(inputs) == SAMPLES[name], "Incomplete sample.")
        prepared = [_normalize(r, name, i, blocked) for i, r in enumerate(inputs)]
        groups[name] = measure(prepared, packet)
    verify_sources(stage, work)
    if stage == "final":
        repeated(groups, packet)
    # Reviewers only receive the first file until both have committed their grades.
    record(
        folder / "fit.json",
        {k: {a: b for a, b in packet[k].items() if a != "outcomes"} for k in sorted(packet)},
    )
    record(folder / "outputs.json", {k: packet[k]["outcomes"] for k in sorted(packet)})
    record(
        folder / "predictions.json",
        dict(started=started, finished=now(), groups=groups, lock=digest(lock_path(stage))),
    )
    record(
        folder / "predictions-lock.json",
        {name: digest(folder / name) for name in ("fit.json", "outputs.json", "predictions.json")},
    )


def _read_grades(folder, files, expected):
    both = [load(folder / f) for f in files]
    require(all(set(j) == set(expected) for j in both), "Missing or unexpected grades.")
    return both


def _join(folder):
    for name, sha in load(folder / "predictions-lock.json").items():
        require(digest(folder / name) == sha, "Prediction file changed.")
    grades = _read_grades(folder, ("fit-a.json", "fit-b.json"), load(folder / "fit.json"))
    data = load(folder / "predictions.json")
    accepted = {}
    for rows in data["groups"].values():
        for r in rows:
            for arm in ARMS:
                if item := r.get(arm):
                    if "reviews" in item:
                        continue
                    item["reviews"] = [labels(g[item["key"]]) for g in grades]
                    if executable(item):
                        accepted[item["key"]] = item
    return data, accepted


def open_outcomes(work, stage):
    verify_sources(stage, work)
    folder = work / f"review-{stage}"
    _, items = _join(folder)
    fit, outputs = load(folder / "fit.json"), load(folder / "outputs.json")
    record(folder / "fit-lock.json", {k: digest(folder / k) for k in ("fit-a.json", "fit-b.json")})
    record(folder / "symptoms.json", {key: {**fit[key], "outcomes": outputs[key]} for key in sorted(items)})


def finish(work, stage):
    verify_sources(stage, work)
    folder = work / f"review-{stage}"
    saved = load(folder / "fit-lock.json")
    require(all(digest(folder / k) == v for k, v in saved.items()), "Pre-outcome grades changed.")
    data, items = _join(folder)
    grades = _read_grades(folder, ("observed-a.json", "observed-b.json"), items)
    for key, item in items.items():
        for review, grade in zip(item["reviews"], grades, strict=True):
            review["symptom"] = grade[key]
    for rows in data["groups"].values():
        for row in rows:
            for arm in ARMS:
                if arm in row:
                    check_item(row[arm])
    data["scores"] = {k: summary(v) for k, v in data["groups"].items()}
    data["packet_hashes"] = {
        **load(folder / "predictions-lock.json"),
        **saved,
        **{k: digest(folder / k) for k in ("symptoms.json", "observed-a.json", "observed-b.json")},
    }
    data["scored"] = now()
    record(result_path(stage), data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "predict", "outcomes", "score"))
    parser.add_argument("work", type=Path)
    parser.add_argument("stage", choices=tuple(STAGES))
    options = parser.parse_args()
    {"freeze": freeze, "predict": predict, "outcomes": open_outcomes, "score": finish}[options.action](
        options.work, options.stage
    )


if __name__ == "__main__":
    main()
