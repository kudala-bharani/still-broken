"""Anonymous review of operation fit, visible symptoms and upstream assertions."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import random
import secrets

from benchmarks.repository import audit, review
from benchmarks.repository.trial import digest, now, require, save
from workbench import contract

from . import final as p


def call(plan):
    spec = plan["spec"]
    return spec["expression"] if "expression" in spec else contract.call_text(spec)


def prompt(plan, report, observation):
    normalize = review.anonymize
    sample = {
        "title": normalize(report["title"]),
        "body": normalize(report["body"]),
        "operation": call(plan),
        "definition": plan["name"],
        "signature": plan["signature"],
        "doc": normalize(plan["doc"]),
    }
    if observation:
        sample["observed"] = contract.format_outcome(observation)
    else:
        sample["expected"] = contract.format_outcome(plan["expected"]) if plan["expected"] else None
    return sample


def identity(catalog, key, plan, observation=None):
    if "expression" not in plan["spec"]:
        return review.canonical(catalog, key, plan, observation)
    return contract.fingerprint([key, plan["spec"], observation or plan["expected"]])


def prepare(root, group, phase, alt=None):
    records = p.records(root, group)
    lock = p.verify(group)
    where = p.directory(root, group)
    reports = p.provider(group).reports(root, alt)
    groups = {}
    samples = {}
    outcomes = None
    if phase == "symptom":
        from .measure import measurements

        outcomes = measurements(root, group)
    rng = random.SystemRandom()
    for row in lock["rows"]:
        case = row["case"]
        plans = [(a, records[case, a]["plan"]) for a in p.arms(group) if records[case, a]["plan"]]
        if not plans:
            continue
        rng.shuffle(plans)
        catalog = contract.Catalog(p.tree(root, lock, row))
        for arm, plan in plans:
            outcome = None
            if outcomes is not None:
                record = outcomes[case, arm]
                if record["verdict"] == "inconclusive" or not record["base"]["stable"]:
                    continue
                outcome = record["base"]["outcome"]
            key = identity(catalog, case, plan, outcome)
            groups.setdefault(key, []).append([case, arm])
            if key not in samples:
                samples[key] = prompt(plan, reports[case], outcome)
    review.packet(where, phase, groups, samples)


def _excerpts(target, link):
    values = []
    for name, line in link["assertions"] + link["context"]:
        source = target._texts.get(name)
        if not source or not 1 <= line <= len(source.split("\n")):
            values.append(
                {
                    "file": name,
                    "anchor": line,
                    "lines": "Unavailable in the bounded source snapshot. Use unclear for unsupported details.",
                }
            )
            continue
        lines = source.split("\n")
        low = max(1, line - 12)
        high = min(len(lines), line + 12)
        window = "\n".join(f"{i} {lines[i - 1][:300]}" for i in range(low, high + 1))
        values.append({"file": name, "anchor": line, "lines": review.anonymize(window)})
    return values


def upstream(root, group):
    from . import measure

    where = p.directory(root, group)
    review.ballots(where, "symptom")
    proposals = p.records(root, group)
    references = measure.linked(group)
    positions = {}
    items = {}
    for case, ref in references.items():
        active = [(a, proposals[case, a]["plan"]) for a in p.arms(group) if proposals[case, a]["plan"]]
        if not active:
            continue
        after = measure.after(root, group, ref)
        snippets = _excerpts(after, ref)
        for arm, plan in active:
            key = review.unique_id(case, plan)
            positions.setdefault(key, []).append([case, arm])
            items[key] = {
                "call": call(plan),
                "expected": contract.format_outcome(plan["expected"]) if plan["expected"] else None,
                "assertions": ref["assertions"],
                "source": snippets,
            }
    folder = where / "trial/review/upstream"
    keys = list(positions)
    random.SystemRandom().shuffle(keys)
    mapping = {secrets.token_hex(5): key for key in keys}
    require(len(mapping) == len(keys), "Review ID conflict.")
    save(folder / "key.json", {"groups": positions, "mapping": mapping})
    save(
        folder / "packet.json",
        {
            "instructions": audit.INSTRUCTIONS,
            "items": [{"id": tag, **items[key]} for tag, key in mapping.items()],
        },
    )
    save(
        folder / "inputs.lock.json",
        {
            "packet": digest(folder / "packet.json"),
            "key": digest(folder / "key.json"),
            "proposals": digest(where / "trial/predictions.lock.json"),
            "at": now(),
        },
    )
    print("Prepared", len(keys), "blinded upstream comparisons.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("group", choices=p.STUDIES)
    parser.add_argument("phase", choices=("relevance", "symptom", "upstream"))
    parser.add_argument("step", choices=("packet", "seal", "check"))
    parser.add_argument("--workspace", type=Path, default=p.DEFAULT)
    parser.add_argument("--reports", type=Path)
    arg = parser.parse_args()
    where = p.directory(arg.workspace, arg.group)
    if arg.step == "packet":
        if arg.phase == "upstream":
            upstream(arg.workspace, arg.group)
        else:
            prepare(arg.workspace, arg.group, arg.phase, arg.reports)
    else:
        p.records(arg.workspace, arg.group)
        if arg.phase == "upstream":
            result = audit.answers(where, seal=arg.step == "seal")
        else:
            result = review.ballots(where, arg.phase, seal=arg.step == "seal")
        print("Verified", len(result), "arm decisions for", arg.phase)


if __name__ == "__main__":
    main()
