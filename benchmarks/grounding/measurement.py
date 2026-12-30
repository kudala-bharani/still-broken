"""Compare saved, blind-reviewed plans. No new inference or answer editing here."""

from __future__ import annotations

from collections import defaultdict

from benchmarks.followup.measure import KEYS, validate_links
from workbench import checks, contract, experiment, observations

from .outcomes import REPEATS, scope, summary, validate
from .study import digest, load, packet_for, write


def references(study):
    # No merge, context or upstream assertion is read until reviews are sealed.
    study.review()
    raw = study._pinned("private/labels.json")
    refs = {(item["repo"], item["number"]): item for item in raw}
    validate(len(raw) == len(study.rows) == len(refs), "Incorrect number of references.")
    items = []
    for row in study.rows:
        ref = refs[row["repo"], row["number"]]
        items.append({"case": row["case"], **{k: ref[k] for k in KEYS}})
    return validate_links(study.rows, items)


def validate_run(plan, before, after, result):
    """Reconstruct the artifact and verdict. Do not trust precomputed flags."""
    spec, expected = plan["spec"], plan["expected"]
    call, _, test = observations.describe(spec, contract.Catalog(before), expected)
    validate(call == plan["call"] and (test or {}).get("sha256") == plan["artifact"], "Draft changed.")
    sides = [("base", before, result["base"]), ("target", after, result["target"])]
    count = 0
    for _, _, side in sides:
        runs = side["attempts"]
        validate(
            len(runs) == REPEATS
            and contract.wire(experiment.summarize(runs, expected)) == contract.wire(side),
            "Invalid repeated observations.",
        )
        for r in runs:
            validate(
                r["backend"] == "macos"
                or r["backend"] == "none"
                and r["status"] not in {"ok", "exception"},
                "Unexpected worker.",
            )
            count += int(r.get("detail") != "The indexed call is unavailable on the comparison.")
    verdict = experiment.classify(result["base"], result["target"])
    artifact = result["test"]
    if expected and verdict != "inconclusive":
        validate(artifact and all(artifact[k] == v for k, v in test.items()), "Export changed.")
        for side, _, info in sides:
            check = artifact["replays"][side]
            run = check["attempt"]
            observed = experiment._test_status(run, info, expected)
            validate(
                observed == check["result"]
                and (
                    run["backend"] == "macos" or run["backend"] == "none" and observed == "inconclusive"
                ),
                "Invalid test replay.",
            )
            count += 1
            if observed == "inconclusive":
                verdict = observed
        validate(artifact["verified"] is (verdict != "inconclusive"), "Invalid verification flag.")
    else:
        validate(artifact is None, "Inconclusive test cannot verify.")
    receipt = checks._receipt if "expression" in spec else experiment._receipt
    validate(
        result["verdict"] == verdict
        and result["probes"] == count
        and contract.wire(receipt(spec, expected, sides, artifact, verdict))
        == contract.wire(result["receipt"]),
        "Receipt disagrees with observations.",
    )
    replay = observations.inspect_receipt(result["receipt"], before, after)
    validate(
        contract.wire(list(replay)) == contract.wire([spec, expected]), "Receipt changed the prediction."
    )


def measure(study, *, execute=False):
    refs = references(study)
    cases = defaultdict(dict)
    for decision in study.decisions():
        if packet := packet_for(decision, {}):
            bucket = cases[decision["case"]]
            plan = decision["plan"]
            validate(
                contract.wire(bucket.setdefault(packet["id"], plan)) == contract.wire(plan),
                "Different underlying operations, same display.",
            )
    files = []
    for row in study.rows:
        k = row["case"]
        if not cases[k]:
            continue
        before = study.snapshot(row)
        after = study.snapshot(row, later=refs)
        for token, plan in sorted(cases[k].items()):
            path = study.out / "measurements" / f"{token}.json"
            if execute and not path.exists():
                result = observations.run(before, after, plan["spec"], plan["expected"], backend="macos")
                write(path, result)
            validate_run(plan, before, after, load(path))
            files.append(path)
        print(k, len(cases[k]), "verified", flush=True)
    study._commit("runs", files, [study.out / "reviews.json", study.out / "target-index.json"])


def _record(study, decision, votes):
    key = decision["case"]
    plan = decision.get("plan") or {}
    token = (packet_for(decision, {}) or {}).get("id")
    usage = decision["usage"]
    measured = load(study.out / "measurements" / f"{token}.json") if token else {}
    test = measured.get("test") or {}
    sides = [measured.get(k, {}) for k in ("base", "target")]
    replays = test.get("replays", {})
    return dict(
        case=key,
        arm=decision["arm"],
        status=decision["status"],
        decision=digest(study.decision(key, decision["arm"])),
        proposal=token,
        ms=decision["ms"],
        turns=usage.get("calls", 0),
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        votes=votes[token] if token else [],
        scope=scope(plan.get("call"), plan.get("expected")),
        stable=[r.get("stable", False) for r in sides],
        matches=[r.get("matches") for r in sides],
        verdict=measured.get("verdict", "abstain"),
        replay=[replays.get(k, {}).get("result") for k in ("base", "target")],
        verified=test.get("verified", False),
        artifact=plan.get("artifact"),
        receipt=measured.get("receipt", {}).get("sha256"),
    )


def export(study):
    """Produce only identities, typed verdicts, hashes and review categories."""
    refs = references(study)
    votes = study.review()
    path = study.out / "runs.json"
    validate(path.exists(), "Run the observation audit before export.")
    for name, pin in load(path)["sha256"].items():
        validate(digest(study.out / name) == pin, "A measurement changed.")
    base = load(study.out / "base-index.json")
    target = load(study.out / "target-index.json")
    cohort = []
    for row in study.rows:
        key = row["case"]
        cohort.append(
            {
                **row,
                **refs[key],
                "before_digest": base[key]["snapshot"],
                "after_digest": target[key]["snapshot"],
                "partial": [v[key]["stats"]["truncated"] for v in (base, target)],
            }
        )
    records = [_record(study, d, votes) for d in study.decisions()]
    result = summary(cohort, records)
    public = study.out / "public"
    write(public / "cases.json", cohort)
    write(public / "records.json", records)
    write(public / "summary.json", result)
    write(public / "planner.json", study.seal)
    write(
        public / "seals.json",
        {
            "planner": digest(public / "planner.json"),
            "sample": digest(study.sample / "freeze.json"),
            "stages": {
                k: dict(
                    sha256=digest(study.out / f"{k}.json"), at=load(study.out / f"{k}.json")["sealed_at"]
                )
                for k in ("decisions", "blinding", "reviews", "runs")
            },
            "files": {k: digest(public / k) for k in ("cases.json", "records.json", "summary.json")},
        },
    )
    return result
