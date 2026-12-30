"""Check the portable examples against the strict first-attempt records.

No generated source is imported here. A receipt is serialized as text so the
browser can save its exact numbers and key ordering without a JS round trip.
"""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from benchmarks.grounding import fixture_trial  # noqa: E402
from benchmarks.grounding import app_trial, broader_trial, general_trial, paired_trial, revision_trial  # noqa: E402
from benchmarks.grounding.outcomes import success, validate, scope  # noqa: E402
from benchmarks.grounding.study import HERE, load  # noqa: E402
from workbench import check_privacy, checks, contract, experiment  # noqa: E402

PINS = {
    "G": "22ed33e3d87ae4a21751e00a2d1389aa7a7660c600d03bc208411f76ea614010",
    "H": "b42d57b01dbf494ae34f6739f53be552079785a41c8df927a9b2be987c57fef7",
    "I": "de1b6547d12e45517d213b632fb242ca98643b564a9796e6816c4a4ff5342a8a",
    "J": "9c285d1ac85652ae4a0e94ca36e5f09f36e66139c4f07d1a39c924d3e26ebdf6",
    "K": "d54ab4930268ed8bd0fa9166e19c162dfbd19f93b3118be4b67b89a3f1c57785",
    "L": "0fc9edd6edf8f5d92671ee9132037bb0030f9afbfbb5699cda7059859bffe4ac",
    "M": "37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570",
    "N": "37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570",
    "O": "7d3d3c6bf254ad811ba574da7b2089e65ceeb635ea4856d76f80f7538481c1a2",
}
_FIELDS = {
    "case",
    "repo",
    "number",
    "base",
    "merge",
    "phase",
    "call",
    "scope",
    "expected",
    "before",
    "test",
    "receipt",
}


def phase(group):
    validate(group in tuple("GHIJKLMNO"), "Unrecognized study.")
    return {"N": "secondary", "O": "unseen"}.get(group, "development")


def reader(group):
    """The v8 and v9 success files match exactly in G–J. Later sets use v10."""
    validate(group in tuple("GHIJKLMNO"), "Unrecognized study.")
    return "repo-v8" if group in "GHIJ" else revision_trial.CURRENT


def audit(group):
    if group in revision_trial.PRECOMMITS:
        folder = revision_trial.destination(group)
        return folder, fixture_trial.audit(folder, group) if group == "O" else revision_trial.audit(
            folder, group
        )
    return prior_audit(group)


def prior_audit(group):
    """Check the original experiment independently of the revision."""
    if group == "N":
        return HERE / group, broader_trial.audit(HERE / group)
    if group == "M":
        return HERE / group, general_trial.audit(HERE / group)
    if group in ("K", "L"):
        folder = HERE / "app" / group
        return folder, app_trial.audit(folder, group)
    folder = HERE / "paired" / group
    reference = HERE / "semantic" / group
    origin = HERE / "dev" / group if group in ("G", "H") else HERE / group
    return folder, paired_trial.audit(folder, reference, group, origin)


def _verified(item, case, row):
    validate(type(item) is dict and set(item) == _FIELDS, "Unexpected fields in verified example.")
    validate(
        item["case"] == case["case"] == row["case"]
        and item["phase"] == phase(item["case"][0])
        and item["repo"].casefold() == case["repo"]
        and item["repo"].isascii()
        and all(item[k] == case[k] for k in ("number", "base", "merge"))
        and row["arm"] == reader(item["case"][0])
        and success(row),
        "Different case, revision or study phase.",
    )
    test = item["test"]
    receipt = json.loads(item["receipt"])
    validate(
        set(test) == {"filename", "source", "sha256"} and type(test["source"]) is str, "Unexpected file."
    )
    digest = sha256(test["source"].encode()).hexdigest()
    validate(
        digest == test["sha256"] == row["artifact"] == receipt["test_sha256"]
        and test["filename"] == f"test_regression_{digest[:12]}.py"
        and receipt["verdict"] == row["verdict"] == "changed_to_expected"
        and receipt["sha256"]
        == row["receipt"]
        == contract.fingerprint({k: v for k, v in receipt.items() if k != "sha256"}),
        "Different test or receipt.",
    )
    spec = receipt["spec"]
    expected = receipt["expected"]
    check_privacy.operation(spec, expected)
    check_privacy.text(test["source"])
    call = spec["expression"] if "expression" in spec else contract.call_text(spec)
    validate(
        receipt["schema"] == (checks.SCHEMA if "expression" in spec else experiment.SCHEMA)
        and row["proposal"] == contract.fingerprint([item["case"], call, item["expected"]])[:16]
        and call == item["call"]
        and item["expected"] == contract.format_outcome(expected)
        and item["scope"] == row["scope"] == scope(call, expected),
        "Different regression check.",
    )
    before, after = receipt["snapshots"]
    for snapshot, tag, key in ((before, "fail", "before_digest"), (after, "pass", "after_digest")):
        observed = snapshot["outcome"]
        check_privacy.outcome(observed)
        validate(
            snapshot["stable"] is True
            and snapshot["backend"] == "macos"
            and snapshot["runs"] == 2
            and snapshot["digest"] == case[key]
            and snapshot["test"] == tag
            and contract.matches(observed, expected) == (tag == "pass"),
            "Inconsistent observations or test direction.",
        )
    validate(contract.format_outcome(before["outcome"]) == item["before"], "Wrong initial observation.")
    return dict({k: v for k, v in item.items() if k != "before"}, receipt=receipt)


def entries():
    entries = {}
    for group, pin in sorted(PINS.items()):
        folder = HERE / "drafts" / group
        path = folder / "verified.json"
        validate(
            re.fullmatch("[G-O]", group)
            and not any(p.is_symlink() for p in (folder.parent, folder, path))
            and path.is_file()
            and path.stat().st_size <= 4 * 1024 * 1024,
            "Missing verified examples.",
        )
        data = path.read_bytes()
        validate(sha256(data).hexdigest() == pin, "Verified examples changed.")
        public, results = audit(group)
        ids = results["arms"][reader(group)]["success_ids"]
        cases = {case["case"]: case for case in load(public / "cases.json")}
        rows = {row["case"]: row for row in load(public / "records.json") if row["arm"] == reader(group)}
        items = json.loads(data)
        validate(
            type(items) is list and [item["case"] for item in items] == ids,
            "Inconsistent list of successful predictions.",
        )
        for item in items:
            key = item["case"]
            validate(key not in entries, "Duplicate example.")
            entries[key] = _verified(item, cases[key], rows[key])
    return entries


UPSTREAM = "85eec360af3a5391ebaa23f70668d597ee15d42165563c468f5413f6076ab74f"


def comparison(examples):
    path = HERE / "upstream.json"
    validate(
        not path.is_symlink() and sha256(path.read_bytes()).hexdigest() == UPSTREAM,
        "Upstream notes changed.",
    )
    notes = load(path)
    validate(set(examples) == set(notes), "A successful case needs an upstream comparison.")
    citations = {}
    for g in PINS:
        folder = HERE / g if g in "KLMNO" else HERE / "paired" / g
        for c in load(folder / "cases.json"):
            citations[c["case"]] = c["assertions"] + c.get("context", [])
    # This report's exact variation selector is in test data covered by a
    # different assertion loop in the same pinned upstream file.
    citations["H07"].append(["tests/test_emojis.py", 209])
    for key, item in notes.items():
        anchor = [item["path"], item["line"]]
        validate(
            set(item) == {"title", "relation", "summary", "path", "line"}
            and item["relation"] in ("same", "narrower", "related", "unclear")
            and anchor in citations[key]
            and type(item["line"]) is int
            and item["line"] > 0
            and all(type(item[k]) is str and item[k].strip() for k in ("title", "summary", "path")),
            "Missing comparison or incorrect upstream coordinates.",
        )
    return notes


def portfolio():
    """Share the audited, phase-specific counts between offline exports."""
    notes = comparison(entries())
    original = load(HERE / "G" / "notes.json")
    by_group = {}
    seen = set()
    for g in sorted(PINS):
        folder, result = audit(g)
        drafts = {r["case"]: r for r in load(HERE / "drafts" / g / "verified.json")}
        rows = {r["case"]: r for r in load(folder / "records.json") if r["arm"] == reader(g)}
        initial = load(HERE / g / "summary.json")
        baseline = initial["arms"]["repo-v4"]
        current = result["arms"][reader(g)]
        earlier = None
        if g == "K":
            earlier = load(HERE / "paired/K/summary.json")
        elif g == "L":
            earlier = initial
        elif g in "GHIJ":
            earlier = result
        validate(
            initial["reports"] == result["reports"]
            and set(rows) == {r["case"] for r in load(HERE / g / "cases.json")},
            "Sample mismatch.",
        )
        cards = []
        for case in load(folder / "cases.json"):
            key = case["case"]
            repo = case["repo"]
            pair = (repo.casefold(), case["number"])
            validate(pair not in seen, "Duplicate issue.")
            seen.add(pair)
            row = rows[key]
            title = notes[key]["title"] if key in notes else original[key][0] if key in original else ""
            card = dict(
                case=key,
                title=title,
                issue=f"{repo} #{case['number']}",
                url=case["url"],
                decision=row,
                explanation=original[key][1] if key in original else None,
            )
            if key in drafts:
                card.update(draft=drafts[key], comparison=notes[key])
            cards.append(card)

        label = {"H": "repo-v5", "I": "repo-v6", "J": "repo-v7"}.get(g)
        first = None
        if label:
            trial = load(HERE / "semantic" / "J" / "summary.json") if g == "J" else initial
            first = dict(version=label[5:], success=trial["arms"][label]["success"])
        if g in "KLMN":
            old_path, old = prior_audit(g)
            scores = old["arms"][app_trial.CURRENT]
            validate(
                load(old_path / "cases.json") == load(folder / "cases.json"), "Revision sample mismatch."
            )
            first = dict(version="9 + review", success=scores["success"], drafts=scores["with_expectation"])
        by_group[g] = dict(
            phase=phase(g),
            reports=result["reports"],
            projects=result["projects"],
            cards=cards,
            recorded=load(folder / "seals.json")["stages"]["runs"]["at"],
            first=first,
            original=baseline["success"],
            prior=earlier["arms"]["repo-v7"]["success"] if earlier else None,
            paired=earlier["arms"]["repo-v8"] if earlier else None,
            literal=result["arms"]["without-model"]["success"],
            summary=current,
            **({"membership": initial["membership"]} if "membership" in initial else {}),
        )
    return by_group


def drafting_results() -> dict:
    """Use the latest measured reader for each sample. Preserve earlier baselines."""
    from benchmarks.grounding import claim_trial, diagnostics, original_reader, sample_proof
    from scripts.draft_pack import followups

    diagnostics.audit()
    reasons = load(diagnostics.ARCHIVE)["reasons"]
    original = original_reader.audit()
    groups = portfolio()
    assisted = followups()
    for key, group in groups.items():
        if key in revision_trial.PRECOMMITS:
            path, result = audit(key)
            planner = revision_trial.CURRENT
        else:
            path = HERE / "claims" / key
            result = claim_trial.audit(path, key)
            planner = claim_trial.NEW
        latest = result["arms"][planner]
        records = load(path / "records.json")
        decisions = {r["case"]: r for r in records if r["arm"] == planner}
        controls = {r["case"]: r for r in records if r["arm"] == "without-model"}
        validate(
            len(decisions) == group["reports"] == result["reports"] and decisions.keys() == controls.keys(),
            "Missing comparison.",
        )
        group.update(
            planner=planner,
            version=planner.removeprefix("repo-"),
            previous=result["arms"].get(app_trial.CURRENT),
            summary=latest,
            selection=sample_proof.audit(key),
            model_pair=result["paired"]["without-model"],
            literal=result["arms"]["without-model"]["success"],
            recorded=load(path / "seals.json")["stages"]["runs"]["at"],
        )
        for card in group["cards"]:
            issue = card["case"]
            row = decisions[issue]
            draft = card.get("draft")
            validate(bool(draft) == success(row), "Refresh the viewer with the exact new drafts.")
            if draft:
                validate(
                    row["artifact"] == draft["test"]["sha256"]
                    and row["receipt"] == json.loads(draft["receipt"])["sha256"],
                    "Unexpected test or receipt.",
                )
            card["decision"] = row
            control = controls[issue]
            card["without_model"] = control
            card["stages"] = [diagnostics.stage(r, reasons) for r in (row, control)]
            validate(
                control["turns"] == 0
                and (issue in group["model_pair"]["gained"]) == (success(row) and not success(control))
                and (issue in group["model_pair"]["lost"]) == (success(control) and not success(row)),
                "Inconsistent model comparison.",
            )
            if issue in original:
                card["original"] = original[issue]
            if row["receipt"] in reasons:
                card["reasons"] = reasons[row["receipt"]]
            if issue in assisted:
                item = assisted[issue]
                validate(
                    not draft
                    and row["artifact"] == item["first"]["test"]["sha256"]
                    and row["receipt"] == json.loads(item["first"]["receipt"])["sha256"],
                    "Incorrect first draft.",
                )
                card["followup"] = item
    return groups


def scorecard():
    """Keep every denominator and the two model modes visible, including ties."""
    validate(load(HERE / "drafts" / "checksums.json") == PINS, "Browser file fingerprints differ.")
    from benchmarks.grounding import sample_proof

    result = {}
    for key, study in drafting_results().items():
        totals = study["summary"]
        cards = study["cards"]
        checks = Counter(card["stages"][0] for card in cards)
        control = Counter(card["stages"][1] for card in cards)
        passes = {"full", "narrow"}
        shared = [c for c in cards if all(stage in passes for stage in c["stages"])]
        neither = [c for c in cards if passes.isdisjoint(c["stages"])]
        identical = [c for c in shared if c["decision"]["artifact"] == c["without_model"]["artifact"]]
        pair = study["model_pair"]
        validate(
            len(shared) + len(neither) == pair["ties"]
            and pair["wins"] + len(shared) == checks["full"] + checks["narrow"] == totals["success"]
            and pair["losses"] + len(shared) == control["full"] + control["narrow"] == study["literal"]
            and len(cards) == checks.total() == control.total() == study["reports"],
            "Invalid paired counts.",
        )
        result[key] = {
            "phase": study["phase"],
            "planner": study["planner"],
            "reports": study["reports"],
            "projects": study["projects"],
            "selection": study["selection"],
            "v4_verified": study["original"],
            "first_attempt": study["first"],
            "previous_reader_verified": study["previous"]["success"] if study["previous"] else None,
            "calls": totals["proposed"],
            "drafts": totals["with_expectation"],
            "endorsed": totals["both_accept_test"],
            "verified": totals["success"],
            "full": checks["full"],
            "narrow": checks["narrow"],
            "without_model": study["literal"],
            "only_with_model": pair["gained"],
            "only_without_model": pair["lost"],
            "both": [c["case"] for c in shared],
            "identical_files": [c["case"] for c in identical],
            "neither": [c["case"] for c in neither],
            "first_outcome": dict(checks),
            "first_outcome_without_model": dict(control),
            "median_planning_ms": totals["median_ms"],
            "model_calls": totals["turns"],
        }
        if key in "KLMNO":
            result[key]["project_history"] = sample_proof.project_history(key, cards)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Include case IDs for the paired comparison.")
    args = parser.parse_args()
    report = scorecard()
    if args.json:
        print(json.dumps(report, indent=2))
        return
    print("Still Broken?   Regression tests from GitHub reports")
    print("Each row is a separate study. An inconclusive run earns zero credit.\n")
    print("Set  Phase        Reader  Issues   v4  Drafts  Verified  Full  Narrow  Model off")
    for key, row in report.items():
        reader_name = row["planner"].removeprefix("repo-")
        print(
            f"{key:<4} {row['phase'].capitalize():<12} {reader_name:<6} {row['reports']:>6}"
            f"{row['v4_verified']:>5}{row['drafts']:>8}{row['verified']:>10}"
            f"{row['full']:>6}{row['narrow']:>8}{row['without_model']:>11}"
        )
    print(
        "\nThe first reviewed editor verified "
        + ", ".join(
            f"{key} {row['first_attempt']['success']}/{row['reports']}"
            for key, row in report.items()
            if key in "KLMN"
        )
        + "."
    )
    print("K–M are reruns. N is a secondary analysis. O uses a new project roster.")
    print("Verified requires two AI reviews and a test that failed before and passed after.")
    print("Full checks the chosen result. Narrow checks a limited property.")
    print("v4 and Model off show verified counts. Assisted retries are excluded.\n")
    print("Set  Only model on  Only model off   Both  Neither  Same test in both")
    for key, row in report.items():
        print(
            f"{key:<4}{len(row['only_with_model']):>14}{len(row['only_without_model']):>16}"
            f"{len(row['both']):>7}{len(row['neither']):>9}{len(row['identical_files']):>19}"
        )
    print("\nChecked stored tests and receipts offline. Use --json for case IDs and misses.")


if __name__ == "__main__":
    main()
