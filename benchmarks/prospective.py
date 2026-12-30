"""Verify the held-out Claim check study. No network access except with --refresh."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode

from stillbroken import service
from stillbroken.decision import assess
from stillbroken.intake import report_text
from stillbroken.runner import catalog, preview_checks, release_info, validate_params

from . import field
from .claim_study import (
    MODES,
    TARGET,
    counts,
    consequences,
    frozen_sources,
    outcome,
    predict,
    requests,
    select,
)
from .consequences import record
from .evaluate import REPOS, fingerprint

HERE = Path(__file__).parent
FREEZE = HERE / "claim-freeze.json"
CHALLENGE = HERE / "claim-challenge.json"
EXCLUDED = HERE / "claim-exclusions.json"
ARCHIVE = HERE / "claim-results.json"
SOURCE = "ed57651e98699b659259bc18e13d79e1bb31ef2d0bfa3249f7780aef5bb39bf1"
CAPTURE = "b0a7f444f987813df6df2965356b655fb6e896e19c139013e8cc1e50088ef94f"
SAVED = "336ee2faff7ab0491e38dfdcb534f4d2e334dae13dc7bba58d8f8a684ad0de5c"
PACKAGES = {repo: pkg for pkg, repo in REPOS.items()}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_inputs(rows: list[dict], public: list[dict]) -> None:
    excluded = _read(EXCLUDED)
    groups = Counter()
    known = {p["id"] for p in catalog()}
    used = {
        " ".join(r["text"].lower().split())
        for name in ("cases", "holdout", "validation")
        for r in _read(HERE / (name + ".json"))
    }
    if len({r["id"] for r in rows}) != 90:
        raise ValueError("Challenge IDs changed.")
    for r in rows:
        normalized = " ".join(r["text"].lower().split())
        if not normalized or normalized in used:
            raise ValueError("Missing or repeated challenge report.")
        used.add(normalized)
        label = r["expected"]
        groups[(r["group"], label["status"])] += 1
        if label["status"] == "ready":
            if label["probe_id"] != r["group"] or fingerprint(
                validate_params(r["group"], label["params"])
            ) != fingerprint(label["params"]):
                raise ValueError("Invalid challenge plan.")
        elif label["probe_id"] is not None or label["params"]:
            raise ValueError("Invalid abstention label.")
    expected = {"ready": 3, "clarify": 2, "unsupported": 4}
    if groups != Counter({(k, y): n for k in known for y, n in expected.items()}):
        raise ValueError("The challenge design changed.")
    if len({r["url"] for r in public}) != 90 or Counter(r["repo"] for r in public) != Counter(
        {repo: 30 for repo in PACKAGES}
    ):
        raise ValueError("Field sample changed.")
    for r in public:
        if (
            r["url"] != f"https://github.com/{r['repo']}/issues/{r['number']}"
            or r["number"] in excluded[r["repo"]]
            or r["created_at"][:10] > "2026-12-27"
        ):
            raise ValueError("Invalid field sample provenance.")
        if {"body", "title", "text", "author"} & r.keys() or any(
            set(g) != {"status", "probe_id"} for g in r["results"].values()
        ):
            raise ValueError("Unexpected public report content.")


def restore(request: dict, entry: dict, probe: dict, runtime: str) -> dict:
    """Check outcomes and eligibility against the observed strings and the installed policy."""
    checks = preview_checks(request["probe_id"], request["params"])
    releases = []
    for release in release_info(probe["package"]):
        version = release["version"]
        if version not in request["versions"]:
            continue
        values = entry["releases"][version]["observed"]
        observations = [
            dict(c, observed=values[c["id"]], status="pass" if values[c["id"]] == c["expected"] else "fail")
            for c in checks
        ]
        if any(c["kind"] == "control" and c["status"] != "pass" for c in observations):
            raise ValueError("A control failed in a supposedly clean measurement.")
        labels = {c["status"] for c in observations if c["kind"] == "symptom"}
        status = labels.pop() if len(labels) == 1 else "partial"
        releases.append(dict(release, status=status, checks=observations, error=None))
    matrix = dict(probe_id=request["probe_id"], params=request["params"], releases=releases, python=runtime)
    return {"matrix": matrix, "decision": assess(matrix, request["reported"], TARGET)}


def load_results(*, check: bool = False, replay: bool = False) -> dict:
    """Fast integrity check for UI reads. The CLI can rerun all offline inference and measurements."""
    frozen, rows, archive = _read(FREEZE), _read(CHALLENGE), _read(ARCHIVE)
    if (
        _sha(FREEZE) != SOURCE
        or _sha(CHALLENGE) != frozen["challenge_sha256"]
        or _sha(EXCLUDED) != archive["field_frozen"]["sha256"]["exclude.json"]
        or fingerprint(archive) != SAVED
        or fingerprint(frozen_sources()) != frozen["source_sha256"]
    ):
        raise ValueError("The frozen inputs, methods or results changed.")
    if not (
        datetime.fromisoformat(archive["field_frozen"]["labels_frozen_at"].replace("Z", "+00:00"))
        < datetime.fromisoformat(frozen["frozen_at"])
        < datetime.fromisoformat(archive["started"])
    ):
        raise ValueError("Unexpected study order.")
    public = archive["public"]
    for row in rows:
        row["results"] = archive["challenge_predictions"][row["id"]]
    capture = {
        "challenge": rows,
        "field": public,
        "started": archive["started"],
        "finished": archive["finished"],
    }
    if fingerprint(capture) != CAPTURE:
        raise ValueError("The first recorded predictions changed.")
    plans, links = requests(rows)
    observations = archive["records"]
    if check or replay:
        validate_inputs(rows, public)
        probes = catalog()
        by_id = {p["id"]: p for p in probes}
        for row in rows:
            if fingerprint(predict(row["text"], probes)) != fingerprint(row["results"]):
                raise ValueError(f"{row['id']} no longer reproduces the stored prediction.")
        for request, actual in zip(plans, observations, strict=True):
            probe = dict(by_id[request["probe_id"]], releases=request["versions"])
            result = (
                service.investigate(request)
                if replay
                else restore(request, actual, probe, archive["python"])
            )
            if fingerprint(record(request, probe, result)) != fingerprint(actual):
                raise ValueError("A release observation or decision changed.")
        a, b = counts(rows, field=False), counts(public, field=True)
        computed = dict(
            archive,
            experiment=a,
            field=b,
            selection=select(a, b),
            consequences=consequences(rows, links, observations),
        )
        if fingerprint(computed) != SAVED:
            raise ValueError("The study no longer yields the same counts.")
    for row, link in zip(rows, links, strict=True):
        for mode, proposal in row["results"].items():
            proposal["match"] = outcome(row["expected"], proposal, field=False)
            proposal["plan"] = link.get(mode)
    return {k: v for k, v in archive.items() if k != "challenge_predictions"} | {
        "cases": rows,
        "source_sha256": frozen["source_sha256"],
        "release_rows": sum(len(v["releases"]) for v in observations),
    }


def refresh(data: dict) -> int:
    """Only re-read the frozen issue IDs returned by three public GitHub searches."""
    probes = catalog()
    matches = changed = missing = drift = 0
    for repo, package in PACKAGES.items():
        path = "/search/issues?" + urlencode(
            {
                "q": f"repo:{repo} is:issue created:<=2026-12-27",
                "sort": "created",
                "order": "desc",
                "per_page": 100,
            }
        )
        batch, info = field._get(path)
        if info["status"] != 200 or batch.get("incomplete_results"):
            raise ValueError(f"Public search unavailable for {repo} ({info['status']}).")
        found = {r["number"]: r for r in batch["items"] if "pull_request" not in r}
        for r in data["public"]:
            if r["repo"] != repo:
                continue
            item = found.get(r["number"])
            if not item:
                missing += 1
                continue
            try:
                text = report_text(
                    {"title": item["title"].strip(), "body": (item.get("body") or "").strip()}
                )
            except ValueError:
                changed += 1
                continue
            if field.sha(text) != r["text_sha256"]:
                changed += 1
            elif predict(text, probes, package) != r["results"]:
                drift += 1
            else:
                matches += 1
    print(
        f"Public inputs matched {matches}. Changed {changed}, missing {missing}, prediction drift {drift}."
    )
    return int(matches != len(data["public"]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="Verify frozen predictions and release math.")
    action.add_argument("--replay", action="store_true", help="Rerun the challenge on the local wheels.")
    action.add_argument("--refresh", action="store_true", help="Read three public GitHub result pages.")
    args = parser.parse_args()
    try:
        data = load_results(check=True, replay=args.replay)
        for mode in MODES:
            row, effect = data["experiment"]["modes"][mode], data["consequences"][mode]
            print(
                f"{mode}: {row['exact']} exact of {row['proposed']} proposals, "
                f"{row['false']} false, {effect['mismatched']}/{effect['upgrades']} mismatched upgrades"
            )
        print(
            f"Checked 450 synthetic predictions, 450 recorded field decisions, "
            f"{len(data['records'])} plans and {data['release_rows']} release rows. "
            f"Default {data['selection']['default']}."
        )
        return refresh(data) if args.refresh else 0
    except (KeyError, OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
