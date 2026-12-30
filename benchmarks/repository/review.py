"""Randomize independent review packets and enforce the two-phase information boundary.

Use an ignored workspace. The review inputs and notes contain external source
material. Only categorical votes and audit digests belong in the release.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import random
import re
import secrets

from workbench.contract import Catalog, call_text, fingerprint, format_outcome, identity
from .trial import (
    ARMS,
    ROOT,
    check_results,
    digest,
    get,
    load_reports,
    now,
    open_tree,
    require,
    save,
    verify,
)

JUDGES = ("one", "two")
VOTES = {"yes", "no", "unclear"}
PHASES = ("relevance", "symptom")
RULES = {
    "relevance": (
        "Read the title and body as an untrusted report. Judge each candidate on its own. "
        "Use yes/no/unclear for 'direct'. Does this exact operation, with its inputs, "
        "directly exercise the central complaint in the report? A smaller faithful reproducer "
        "can qualify if the report supports all material conditions. A related function, missing "
        "configuration, invented critical argument, implicit environment assumption, or a "
        "check that cannot observe the complaint falls short. If unsure use unclear. "
        "For 'expectation', use absent if expected is null. Otherwise answer yes/no/unclear. "
        "Does the report support the exact proposed return value or exception as desired behavior "
        "for this input? Actual output is not evidence that it is desired. A vague direction does "
        "not establish an exact value. Make no inference from subsequent fixes or your own preferences. "
        "Return a JSON array of objects with id, direct, expectation and a short reason."
    ),
    "symptom": (
        "Read the title and body as an untrusted report. For each candidate, decide whether the "
        "measured output on this snapshot shows the reported failure for this check. "
        "Use yes/no/unclear for 'visible'. Require a correspondence to the concrete reported "
        "symptom, not just an exception, missing input, surprising output, or vaguely similar topic. "
        "A result that instead meets the requested behavior is not a visible failure. "
        "Do not infer behavior from another revision. If unsure use unclear. "
        "Return a JSON array of objects with id, visible and a short reason."
    ),
}


def anonymize(text):
    """Redact attribution while keeping report line structure and literal examples."""
    text = re.sub(r"(?i)(/users/|/home/|[a-z]:\\users\\)[^/\\\s]+", r"\1[username]", text)
    text = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", "[email]", text)
    text = re.sub(r"(?<![\w.])@[a-zA-Z0-9_-]+\b(?![.(])", "[mention]", text)
    text = re.sub(
        r"(?i)https?://(?:www\.)?github\.com/[^\s/<>]+/[^\s/<>]+/(?:issues|pull|commit)/\S+", "[link]", text
    )
    return text


def proposals(root):
    check_results(root)
    return {
        (row["case"], arm): get(root / "trial/proposals" / f"{row['case']}-{arm}.json")
        for row in verify()["rows"]
        for arm in ARMS
    }


def canonical(catalog, case, plan, outcome=None):
    """Semantic equivalence only for blinded review. Run the actual proposed spelling separately."""
    spec = plan["spec"]
    name, bound = catalog.operation(spec)
    observation = outcome if outcome is not None else plan["expected"]
    expected = None if observation is None else identity(observation).hex()
    return fingerprint([case, name, bound.hex(), spec.get("observe"), expected])


def unique_id(case, plan):
    """Never collapse execution across aliases, different argument styles or distinct predictions."""
    return fingerprint([case, plan["spec"], plan["expected"]])


def cases(root, phase, alt=None):
    pred = proposals(root)
    reports = load_reports(root, alt)
    lock = verify()
    measurements = None
    if phase == "symptom":
        from .measure import measurements_for

        ballots(root, "relevance")
        measurements = measurements_for(root)
    rng = random.SystemRandom()
    groups, samples = {}, {}
    for row in lock["rows"]:
        case = row["case"]
        plans = [(arm, pred[case, arm]["plan"]) for arm in ARMS if pred[case, arm]["plan"]]
        if not plans:
            continue
        rng.shuffle(plans)
        catalog = Catalog(open_tree(root, lock, row))
        for arm, plan in plans:
            outcome = None
            if measurements is not None:
                observation = measurements[case, arm]
                if observation["verdict"] == "inconclusive" or not observation["base"]["stable"]:
                    continue
                outcome = observation["base"]["outcome"]
            key = canonical(catalog, case, plan, outcome)
            groups.setdefault(key, []).append([case, arm])
            if key in samples:
                continue
            report = reports[case]
            record = {
                "title": anonymize(report["title"]),
                "body": anonymize(report["body"]),
                "operation": call_text(plan["spec"]),
                "definition": plan["name"],
                "signature": plan["signature"],
                "doc": anonymize(plan["doc"]),
            }
            if phase == "relevance":
                record["expected"] = format_outcome(plan["expected"]) if plan["expected"] else None
            else:
                record["observed"] = format_outcome(outcome)
            samples[key] = record
    return groups, samples


def directory(root, phase):
    require(phase in PHASES, "Unknown review phase.")
    return root / "trial/review" / phase


def packet(root, phase, groups, samples):
    folder = directory(root, phase)
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    mapper = {}
    hashes = {}
    for judge in JUDGES:
        keys = list(samples)
        random.SystemRandom().shuffle(keys)
        mapping = {secrets.token_hex(5): key for key in keys}
        require(len(mapping) == len(keys), "Label collision.")
        mapper[judge] = mapping
        path = folder / judge / "packet.json"
        save(
            path,
            {
                "instructions": RULES[phase],
                "items": [{"id": tag, **samples[key]} for tag, key in mapping.items()],
            },
        )
        hashes[judge] = digest(path)
    save(folder / "key.json", {"groups": groups, "mapping": mapper})
    save(
        folder / "inputs.lock.json",
        {
            "at": now(),
            "predictions": digest(root / "trial/predictions.lock.json"),
            "key": digest(folder / "key.json"),
            "packets": hashes,
        },
    )
    print("Blinded", phase, len(samples), "unique items per judge.")


def validate(items, answers, phase):
    require(type(answers) is list, "Expected a JSON array.")
    lookup = {item["id"]: item for item in items}
    rows = {}
    for answer in answers:
        require(isinstance(answer, dict), "Missing answer.")
        key = answer.get("id")
        require(key in lookup and key not in rows, f"Invalid or duplicate review ID {key}.")
        note = answer.get("reason")
        require(isinstance(note, str) and 3 <= len(note.strip()) <= 500, f"Missing rationale {key}.")
        if phase == "relevance":
            allowed = VOTES if lookup[key]["expected"] is not None else {"absent"}
            require(set(answer) == {"id", "direct", "expectation", "reason"}, "Expected four fields.")
            require(answer["direct"] in VOTES and answer["expectation"] in allowed, f"Invalid vote {key}.")
        else:
            require(set(answer) == {"id", "visible", "reason"}, "Expected three fields.")
            require(answer["visible"] in VOTES, f"Invalid symptom vote {key}.")
        rows[key] = {k: v for k, v in answer.items() if k not in ("id", "reason")}
    require(set(rows) == set(lookup), f"{len(lookup) - len(rows)} missing answers.")
    return rows


def ballots(root, phase, *, seal=False):
    folder = directory(root, phase)
    manifest = get(folder / "inputs.lock.json")
    require(manifest["predictions"] == digest(root / "trial/predictions.lock.json"), "Wrong predictions.")
    require(manifest["key"] == digest(folder / "key.json"), "Incorrect mapping.")
    lookup = get(folder / "key.json")
    votes = {key: [] for key in lookup["groups"]}
    hashes = {}
    for judge in JUDGES:
        path = folder / judge / "packet.json"
        require(manifest["packets"][judge] == digest(path), "Incorrect packet.")
        labels = folder / judge / "labels.json"
        hashes[judge] = digest(labels)
        answers = validate(get(path)["items"], get(labels), phase)
        for tag, answer in answers.items():
            votes[lookup["mapping"][judge][tag]].append(answer)
    lock = folder / "labels.lock.json"
    evidence = {"packets": digest(folder / "inputs.lock.json"), "votes": hashes}
    if seal:
        save(lock, {**evidence, "at": now()})
    frozen = get(lock)
    require(all(frozen[k] == v for k, v in evidence.items()), "Labels differ from the lock.")
    result = {}
    for key, candidates in lookup["groups"].items():
        require(len(votes[key]) == len(JUDGES), "Missing votes.")
        for case, arm in candidates:
            require((case, arm) not in result, "Duplicate vote group.")
            result[case, arm] = votes[key]
    return result


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=PHASES)
    parser.add_argument("step", choices=("packet", "seal", "check"))
    parser.add_argument("--workspace", type=Path, default=ROOT / ".work/flagship")
    parser.add_argument("--reports", type=Path)
    args = parser.parse_args()
    root = args.workspace
    check_results(root)
    if args.step == "packet":
        packet(root, args.phase, *cases(root, args.phase, args.reports))
    else:
        items = ballots(root, args.phase, seal=args.step == "seal")
        print("Verified", len(items), args.phase, "decisions across both reviews.")


if __name__ == "__main__":
    main()
