"""Small, generated extract of the recorded replay for the UI and offline tour."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks import editor_update, field_recheck as study  # noqa: E402
from benchmarks.evidence_data import load, digest  # noqa: E402
from benchmarks.evidence_score import exact  # noqa: E402
from stillbroken import service  # noqa: E402

OUTPUT = study.BASE / "review-card.json"


def retain(row, keys):
    return {k: row[k] for k in keys.split()}


def build():
    active = editor_update.current()
    before = load(study.BASE / "workflow-results.json")["pairs"]["editor"]
    scores = active["summary"]
    current = scores["pairs"]
    if any(value != current["before"][k] for k, value in before.items() if k in current["before"]):
        raise ValueError("The original scorecard changed.")
    rows = []
    pairs = {pair["id"]: pair for pair in load(study.BASE / "workflow-pairs.json")}
    for row in active["groups"]["pairs"]:
        action = row["after"]
        run = action.get("run")
        question = None
        if action["status"] == "clarify":
            key, side = row["id"].split("-")
            prompt = {"report": {"body": pairs[key][side]}, "mode": "local", "review_fit": True}
            response = service.analyze(prompt)
            if response["status"] != "clarify" or not response["question"]:
                raise ValueError(f"The follow-up changed on {row['id']}.")
            question = response["question"]
        rows.append(
            dict(
                id=row["id"],
                status=action["status"],
                finding=action.get("finding"),
                question=question,
                exact=exact(row["labels"][0], action),
                candidate=action.get("candidate"),
                run=retain(run, "probe_id params reported") if run else None,
            )
        )
    rounds = []
    editions = [*study.ARCHIVES, study]
    for revision, group, pair_set in zip(
        editions, study.RELEASE, ("stress", "controls", "unseen", "final_pairs", None), strict=True
    ):
        first = load(revision.RESULTS)["summary"]
        info = first[group]
        data = {"n": info["n"], "agreed": info["exact_label_agreement"]}
        for stage, source in (
            ("previous", info["before"]),
            ("tested", info["after"]),
            ("now", scores[group]["after"]),
        ):
            data[stage] = retain(source, "clear correct wrong asked")
        if pair_set:
            sample = first[pair_set]
            data["pairs"] = dict(
                n=sample["n"] // 2,
                previous=retain(sample["before"], "mismatched upgrades"),
                tested=retain(sample["after"], "mismatched upgrades"),
                now=retain(scores[pair_set]["after"], "mismatched upgrades"),
            )
        else:
            data["pairs"] = None
        rounds.append(data)
    natural = {}
    for key in ("all_editor", "fresh", "anchors"):
        group = scores[key]
        info = retain(group, "n decision_agreement exact_label_agreement ready_by_judge")
        for phase in ("before", "after"):
            info[phase] = retain(
                group[phase],
                "all_proposals all_upgrades upgrades exact_allowed supported mismatched disputed_upgrades",
            )
        natural[key] = info
    last = load(study.RESULTS)
    held = last["summary"]["fresh"]["after"]
    first_pass = retain(held, "all_proposals all_upgrades")
    # The only earlier candidate in the public editor replay. Resolve it by
    # identity to keep the printed example traceable even if a score changes.
    sample = next(
        row
        for row in active["groups"]["downstream"]
        if row["repo"].lower() == "toblerity/fiona" and row["number"] == 414
    )
    initial = next(row for row in last["groups"]["downstream"] if row["sha256"] == sample["sha256"])
    example = dict(
        url=f"https://github.com/{sample['repo']}/issues/{sample['number']}",
        sha256=sample["sha256"],
        before=sample["before"]["candidate"],
        first=initial["after"]["finding"],
        now=sample["after"]["finding"],
    )
    return dict(
        schema=1,
        first_pass=first_pass,
        example=example,
        source_sha256=digest(study.RESULTS),
        update_sha256=digest(editor_update.UPDATE),
        pairs=current,
        rows=rows,
        rounds=rounds,
        field=natural,
        unique_new=sum(len(active["groups"].get(key, [])) for key in study.PUBLIC),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    card = build()
    if args.check:
        if load(OUTPUT) != card:
            raise SystemExit("Stale UI comparison. Regenerate with scripts/review_card.py.")
    else:
        OUTPUT.write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Verified comparison of {len(card['rows'])} reports and {card['unique_new']} new issue IDs.")


if __name__ == "__main__":
    main()
