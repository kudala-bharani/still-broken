"""Validate the record offline, replay example pairs or re-read the fixed public sample.

Only --refresh accesses GitHub. Inputs must match saved hashes. A drift or
missing record aborts the comparison rather than silently replacing a report.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from shutil import copy2
import subprocess
import sys

from . import editor_update, public_sources
from . import field_recheck as study
from .evidence_data import digest, load, run_editor
from .evidence_score import exact, summarize_all
from .public_sources import identity
from .replication import previous_editor
from stillbroken.intake import report_text
from hashlib import sha256


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def _regressions(groups):
    original = groups["pairs"]
    wrong = {
        r["id"] for r in original if r["before"].get("candidate") and not exact(r["labels"][0], r["before"])
    }
    expected = {"p16-clear", *(f"p{i}-ambiguous" for i in ("01", "16", "18", "21", "25"))}
    require(wrong == expected, "Unexpected original disagreements.")
    for r in original:
        old, new = r["before"], r["after"]
        label = r["labels"][0]
        if old.get("candidate") and exact(label, old):
            require(
                new.get("candidate") == old["candidate"] and exact(label, new),
                f"Lost an upgrade on {r['id']}.",
            )
        if r["id"] == "p16-clear":
            require(
                new["run"]["reported"] == "8.2.0" and new["candidate"] == "8.2.1" and exact(label, new),
                "The ungrounded comparison was not recovered.",
            )
        elif r["id"] in wrong:
            require(
                new["status"] == "clarify" and "run" not in new and not new.get("candidate"),
                f"Expected a pause on {r['id']}.",
            )
    score = study.summary(groups)
    require(
        score["pairs"]["after"]["exact_allowed"] >= 18 and score["pairs"]["after"]["pairs"] >= 12,
        "Paired coverage loss.",
    )
    require(score["challenge"]["after"]["exact_allowed"] >= 21, "Earlier coverage loss.")
    for key in study.SYNTHETIC:
        changes = score[key]["paired"]
        require(
            not changes["correct_lost"] and not score[key]["after"]["mismatched"], f"Regression on {key}."
        )


def _sampling(groups):
    source = study.BASE / "sampling.json"
    require(
        digest(source) == "d7712fefbfe821953ab65df75fee22f2a4070831df1489eacbad1ab6b9b4925f",
        "Sampling log changed.",
    )
    audit = load(source)
    require(set(audit["groups"]) == set(study.PUBLIC), "Missing sampling group.")
    pins = {k: v for rev in (*study.ARCHIVES, study) for k, v in load(rev.LOCK)["inputs"].items()}
    for name, info in audit["groups"].items():
        rows = groups[name]
        require(len(rows) == info["selected_count"], f"Selection count differs in {name}.")
        require(all(r["created_at"] <= audit["created_cutoff"] for r in rows), "Issue after cutoff.")
        if pin := pins.get(name + "/methods.json"):
            require(info["metadata_sha256"] == pin, "Sampling metadata differs from original.")
        if name in {"topic", "downstream"}:
            chosen = info["selected"]
            ids = {identity(r) for r in rows}
            require(
                len(chosen) == len(ids) and {identity(r) for r in chosen} == ids,
                f"Search results do not match the evaluated IDs in {name}.",
            )
            nums = {q["query_number"] for q in info["queries"]}
            require(
                len(nums) == info["counts"]["queries"]
                and all(r["query_hits"] and set(r["query_hits"]) <= nums for r in chosen),
                "No search provenance for a selected record.",
            )


def _validate(snap, groups):
    require(snap["lock"] == digest(study.LOCK), "The live record has a different lock.")
    counts = {**study.COUNTS, "downstream": load(study.LOCK)["downstream"]}
    require(
        {k: len(v) for k, v in groups.items()} == {k: v for k, v in counts.items() if v},
        "Sample sizes changed.",
    )
    require(snap["summary"] == study.summary(groups), "The saved summary no longer follows from its rows.")
    hashes = set()
    ids = set()
    prior = {k: set(v) for k, v in load(study.BASE / "evidence-exclusions.json").items()}
    for name, rows in groups.items():
        for r in rows:
            require(bool(re.fullmatch("[a-f0-9]{64}", r["sha256"])), "Invalid text hash.")
            if name != "fieldtest_versions":
                require(r["sha256"] not in hashes, "Repeated input text.")
                hashes.add(r["sha256"])
            if name in study.SYNTHETIC:
                require(len(r["labels"]) == 1, "Expected a single artificial reference.")
            else:
                require(len(r["labels"]) == 2, "A public review is missing.")
                repo, n = key = identity(r)
                if name in study.PUBLIC:
                    require(key not in ids and n not in prior.get(repo, set()), "Repeated public issue.")
                    ids.add(key)
                require(
                    not set(r) & {"title", "body", "comments", "author", "login", "user", "text", "reason"},
                    "Unexpected public text.",
                )
            for ref in r["labels"]:
                if name in study.RELEASE:
                    require(
                        ref["status"] in {"clear", "ambiguous", "none"}
                        and (ref["status"] == "clear") == bool(ref["reported_version"]),
                        "Invalid release label.",
                    )
                elif ref["status"] == "ready":
                    require(
                        "params" in ref and "reported_version" in ref and ref.get("probe_id"),
                        "Incomplete plan.",
                    )
                else:
                    require(ref["status"] in {"withhold", "clarify", "unsupported"}, "Unknown reference.")
            for action in (r["before"], r["after"]):
                if action.get("candidate"):
                    require(
                        action.get("status") == "allowed" and action["candidate"] == action["measured"],
                        "Offer without evidence.",
                    )
    for a, b in zip(groups["fieldtest"], groups["fieldtest_versions"], strict=True):
        require(
            identity(a) == identity(b) and a["sha256"] == b["sha256"],
            "The release-only view must reuse the same upstream sample.",
        )
    for name in study.SYNTHETIC:
        inputs = [(m, r) for k, m, r in study.previous.synthetic() if name == k]
        for row, (meta, report) in zip(groups[name], inputs, strict=True):
            require(all(row[k] == v for k, v in meta.items()), "Synthetic reference drift.")
            require(
                sha256(report_text(report).encode()).hexdigest() == row["sha256"], "Synthetic input drift."
            )
    _sampling(groups)
    _regressions(groups)
    return len(ids)


def check():
    editor_update.verify_archives()
    current = editor_update.current()
    groups = current["groups"]
    total = _validate(current, groups)
    first = {}
    for index, module in enumerate((*study.ARCHIVES, study), start=1):
        prior = load(module.RESULTS)
        summarize = summarize_all if index == 1 else module.summary
        require(summarize(prior["groups"]) == prior["summary"], "Earlier scoring drift.")
        for key, rows in prior["groups"].items():
            for earlier, later in zip(rows, groups[key], strict=True):
                stable = {k: v for k, v in earlier.items() if k not in {"initial", "after"}}
                require(all(later[k] == v for k, v in stable.items()), f"Baseline drift in {key}.")
                if index == 2 and key in first:
                    require(
                        earlier["initial"] == first[key][later["sha256"]],
                        "The first revision did not reproduce.",
                    )
        if index == 1:
            first = {k: {r["sha256"]: r["after"] for r in rows} for k, rows in prior["groups"].items()}
    print(
        f"Verified five first passes and the current editor, {sum(len(groups[k]) for k in study.SYNTHETIC)} synthetic inputs and {total} distinct new GitHub issues. Historical controls are separate."
    )
    return current


def _reports(groups, selected):
    """Exact public rows are returned in recording order; no labels enter the editor."""
    if selected:
        keys = set(selected)
        rows = [r for name in dict.fromkeys(selected) for r in groups.get(name, [])]
        if not rows:
            raise ValueError("Empty cohort.")
        known = public_sources.fetch(rows)
        if "fieldtest" in keys:
            keys.add("fieldtest_versions")
        for k in groups:
            if k in keys:
                for r in groups[k]:
                    yield k, r, {**known[identity(r)], "component": k in study.RELEASE}
    else:
        for k, meta, report in study.previous.synthetic():
            yield k, next(r for r in groups[k] if r["id"] == meta["id"]), report


def _older(revision, reports):
    with previous_editor() as folder:
        for item in (study.BASE / "archive" / f"fit-v{revision}").glob("*.py"):
            copy2(item, folder / "stillbroken" / item.name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("STILLBROKEN_")}
        res = subprocess.run(
            ["node", "--experimental-strip-types", "web/tests/repair.mjs"],
            cwd=folder,
            env={**env, "PYTHON": sys.executable},
            input=json.dumps(reports),
            text=True,
            stdout=subprocess.PIPE,
            timeout=300,
            check=True,
        )
        return json.loads(res.stdout)


def replay(current, selected=None, history=False):
    items = list(_reports(current["groups"], selected))

    def verify(rows, results, name):
        for (k, row, _), output in zip(rows, results, strict=True):
            if any(output[key] != row[key] for key in ("sha256", "before", "after")):
                raise ValueError(f"{name} differs for {k} {row.get('id', row.get('number'))}.")
        print(f"Reproduced {name} on {len(rows)} comparisons.")

    verify(items, run_editor([item[2] for item in items]), "current editor")
    if history:
        for index, module in enumerate((*study.ARCHIVES, study), start=1):
            archive = load(module.RESULTS)["groups"]
            lookup = {(k, r["sha256"]): r for k, rows in archive.items() for r in rows}
            rows = [(k, lookup[k, r["sha256"]], d) for k, r, d in items if (k, r["sha256"]) in lookup]
            if rows:
                verify(rows, _older(index, [item[2] for item in rows]), f"revision {index}")


def report(data):
    """Show denominators, including how many earlier useful upgrades survived."""
    scores = data["summary"]
    info = scores["pairs"]
    print("\nOriginal synthetic pairs, every available match confirmed")
    for phase in ("before", "after"):
        row = info[phase]
        print(
            f"  {phase:6}  {row['mismatched']}/{row['upgrades']} mismatched upgrades, "
            f"{row['pairs']}/{row['supported']} pairs passed, {row['exact_allowed']} exact plans allowed"
        )
    delta = info["paired"]
    print(
        f"  {delta['correct_kept']} correct upgrades retained, {delta['correct_lost']} lost, "
        f"{delta['correct_gained']} gained"
    )
    for row in data["groups"]["pairs"]:
        a, b = row["before"], row["after"]
        if a.get("candidate") and not exact(row["labels"][0], a):
            answer = b.get("finding") or f"{b['run']['reported']} -> {b['candidate']}"
            print(f"  {row['id']:16} {a['run']['reported'] or '?'} -> {a['candidate']}  |  {answer}")
    print("\nPublic editor replay, original -> current")
    for key in ("queue", "topic", "fieldtest", "downstream", "all_editor"):
        g = scores[key]
        old, new = g["before"], g["after"]
        print(
            f"  {key:12}  {g['n']:3} issues, {old['all_proposals']:2} -> {new['all_proposals']:2} proposed tests, "
            f"{old['all_upgrades']} -> {new['all_upgrades']} suggested upgrades"
        )
    if not scores["all_editor"]["after"]["supported"]:
        print("  No exact matches under both AI reviews. Positive coverage is unknown.")
    if not scores["all_editor"]["after"]["all_upgrades"]:
        print("  No upgrades offered. Recommendation precision is undefined.")
    print("\nRelease identification only, on agreed labels")
    print("  First attempts used different revisions. Current scores reuse those issues.")
    for rev, name in zip((*study.ARCHIVES, study), study.RELEASE, strict=True):
        first = load(rev.RESULTS)["summary"][name]
        old, mid, new = first["before"], first["after"], scores[name]["after"]
        print(
            f"  {name:18} {first['exact_label_agreement']:2}/{first['n']} agreed, "
            f"{old['correct']} -> {mid['correct']} -> {new['correct']} correct, "
            f"{old['wrong']} -> {mid['wrong']} -> {new['wrong']} wrong"
        )
    print("  The final 50 re-use the same fieldtest IDs. Historical controls excluded.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--check",
        action="store_true",
        help="Verify files, arithmetic and regression gates without network or Node (default).",
    )
    group.add_argument(
        "--report",
        action="store_true",
        help="Verify the archive and show the six decisions, public results and first attempts.",
    )
    group.add_argument(
        "--replay",
        action="store_true",
        help="Replay all synthetic reports through Python, TypeScript and pinned workers.",
    )
    group.add_argument(
        "--refresh",
        nargs="+",
        choices=(*study.PUBLIC, "anchors"),
        metavar="GROUP",
        help="Read and replay only the original public IDs in one or more groups. Choose from "
        + ", ".join((*study.PUBLIC, "anchors"))
        + ".",
    )
    parser.add_argument(
        "--history", action="store_true", help="Also replay each archived revision on its original subset."
    )
    args = parser.parse_args(argv)
    if args.history and not (args.refresh or args.replay):
        parser.error("--history requires --replay or --refresh.")
    current = check()
    if args.report:
        report(current)
    if args.refresh or args.replay:
        replay(current, args.refresh, args.history)


if __name__ == "__main__":
    main()
