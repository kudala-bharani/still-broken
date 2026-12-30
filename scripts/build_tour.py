#!/usr/bin/env python3
"""Package an offline interactive case study with the fitted model and real measurements."""

from __future__ import annotations

import base64
import html
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from stillbroken import runner  # noqa: E402
from stillbroken.lab import service as examples  # noqa: E402
from benchmarks.coverage_display import rebuild as verify_coverage  # noqa: E402
from benchmarks.coverage_consumers import check as verify_recent  # noqa: E402
from benchmarks.coverage_more import check as verify_followups  # noqa: E402
from benchmarks.coverage_upstream import check as verify_upstream  # noqa: E402
from stillbroken.decision import assess, draft_reply  # noqa: E402
from stillbroken.examples import EXAMPLES  # noqa: E402
from stillbroken.intake import report_text  # noqa: E402
from stillbroken.planner import plan  # noqa: E402
from stillbroken.service import investigate  # noqa: E402
from scripts.verified_drafts import drafting_results  # noqa: E402
from scripts.capture_lab import walkthrough as repository_walkthrough  # noqa: E402
from scripts.replay_issue import catalog as replay_catalog  # noqa: E402
from workbench import contract, regression, showcase  # noqa: E402
from benchmarks.repository.score import verify as verify_repository  # noqa: E402
from benchmarks.followup.score import verify as verify_followup  # noqa: E402
from scripts.export_ranker import export_ranker  # noqa: E402
from scripts.export_search import export_search  # noqa: E402
from benchmarks.location import load_results as location_results  # noqa: E402
from benchmarks.transfer import load_results as transfer_results  # noqa: E402
from benchmarks.prospective import load_results as claim_results  # noqa: E402
from benchmarks.strength import load_results as strength_results, strengthened_test  # noqa: E402
from benchmarks.mutations import extended_test, load_results as mutation_results  # noqa: E402

TOUR = ROOT / "web" / "tour"
OUTPUT = ROOT / "dist" / "Still Broken - Interactive.html"


def data_url(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def report_json(filename: str) -> dict:
    return json.loads((ROOT / "benchmarks" / filename).read_text(encoding="utf-8"))


def recordings() -> dict:
    # The viewer is an evidence replay. Python runs each scoped check once
    # during the build. The target is a metadata filter on those observations.
    cases = {}
    for key in ("both", "filter", "update"):
        evidence = investigate({"probe_id": "jsonpath-nonmapping", "params": {"operations": key}})
        matrix = evidence["matrix"]
        if any(row["status"] == "error" for row in matrix["releases"]):
            raise ValueError("A release could not be checked. Verify the wheels first.")
        targets = {}
        for target in ("3.10", "3.11", "3.12", "3.13", "3.14"):
            decision = assess(matrix, target_python=target)
            targets[target] = {"decision": decision, "draft": draft_reply(matrix, decision)}
        cases[key] = {"evidence": evidence, "targets": targets}
    return cases


def linked_investigation(report: dict) -> dict:
    """Record the two reviewed Click inputs with the same local planner as the workbench."""
    catalog = runner.catalog()
    initial = report_text({**report, "linked": []})
    combined = report_text(report)
    first = plan(initial, catalog, mode="local", package=report["package"])
    proposal = plan(combined, catalog, mode="local", package=report["package"])
    if (
        first["status"] != "clarify"
        or not first["question"]
        or proposal["status"] != "ready"
        or proposal["probe_id"] != "click-optional-value"
        or proposal["params"] != {"name": "number", "kind": "integer"}
        or proposal["reported_version"] != "8.3.1"
    ):
        raise ValueError("Review the Click walkthrough. The local planner's decisions changed.")
    linked = report["linked"][0]
    declaration = linked["body"].splitlines()[0]
    sources = proposal["parameter_sources"]
    if not all(sources.get(key) and sources[key] in declaration for key in ("name", "kind")):
        raise ValueError("Check the sources for the Click option and its type.")
    evidence = investigate(
        {
            "probe_id": proposal["probe_id"],
            "params": proposal["params"],
            "reported": proposal["reported_version"],
        }
    )
    rows = evidence["matrix"]["releases"]
    if (
        evidence["decision"]["candidate"] != "8.3.2"
        or any(row["status"] not in ("pass", "fail") for row in rows)
        or any([check["id"] for check in row["checks"]] != ["bare", "omitted", "explicit"] for row in rows)
        or [row["version"] for row in rows if row["status"] == "fail"] != ["8.3.0", "8.3.1"]
    ):
        raise ValueError("Review the recorded Click regression before rebuilding the walkthrough.")
    return {
        "initial": initial,
        "combined": combined,
        "question": first["question"],
        "linked": linked["body"],
        "declaration": declaration,
        "report_url": report["url"],
        "linked_url": linked["url"],
        "engine": proposal["engine"],
        "evidence": evidence,
    }


def pair_exercise() -> dict:
    """Tie the review exercise to the archived paired outcomes and the actual assertion."""
    pairs = json.loads((ROOT / "benchmarks/workflow-pairs.json").read_text(encoding="utf-8"))
    results = report_json("workflow-results.json")
    rows = [r["editor"] for r in results["rows"] if r["id"].startswith("p18-")]
    if len(rows) != 2 or rows[0]["run"] != rows[1]["run"] or not rows[0]["exact"] or rows[1]["exact"]:
        raise ValueError("Check the paired example after changing the editor.")
    current = report_json("review-card.json")
    decisions = {row["id"]: row for row in current["rows"] if row["id"].startswith("p18-")}
    if not (
        decisions["p18-clear"]["candidate"]
        and decisions["p18-ambiguous"]["status"] == "clarify"
        and not decisions["p18-ambiguous"]["run"]
    ):
        raise ValueError("The paired exercise requires a new explanation.")
    run = results["runs"][rows[0]["run"]]
    check = runner.preview_checks(run["probe_id"], run["params"])[0]
    expression = "return repr(result.output.strip())"
    if expression not in check["code"] or check["id"] != "stderr" or not run["candidate"]:
        raise ValueError("The paired example requires a fresh assertion review.")
    return {
        "reports": pairs,
        "results": results,
        "current": current,
        "measurements": report_json("measurement-observations.json"),
        "expected": report_json("workflow-expected.json"),
        "expression": expression.removeprefix("return "),
        "suggestion": run["candidate"],
        "detects": [repr(s.strip()) != check["expected"] for s in ("", "test")],
    }


def example_recordings() -> list[dict]:
    """Record teaching inputs through the same preview and confirmation as the browser."""
    fixtures = json.loads((ROOT / "web/src/replayExamples.json").read_text(encoding="utf-8"))
    recorded = []
    for sample in fixtures:
        request = {"report": {k: sample[k] for k in ("package", "title", "body")}}
        proposal = examples.plan(request)["candidates"][0]
        result = examples.investigate({**request, "confirmed": True, "id": proposal["id"]})
        if result["observed"] != len(result["releases"]) or result["distinct"] < 2:
            raise ValueError(f"Check the local {sample['package']} recording.")
        examples.preview_receipt({"receipt": result["receipt"]})
        recorded.append(
            {
                **sample,
                "scope": proposal["limit"],
                "summary": proposal["summary"],
                "receipt": result["receipt"],
            }
        )
    return recorded


def featured_replay(study):
    """The offline page ships the real test only if it matches its sealed receipt."""
    _, pinned = replay_catalog()
    if pinned != showcase.entries():
        raise ValueError("Replay records do not match the app.")
    entry = pinned["E11"]
    case = next(row for row in study["cases"] if row["case"] == entry["case"])
    ledger = report_json("followup/E/records.json")
    arm = next(row for row in ledger["rows"] if row["case"] == entry["case"])["arms"]["workbench"]
    record = arm["trial"]
    receipt = entry["receipt"]
    spec, expected = receipt["spec"], receipt["expected"]
    test = regression.artifact(spec, expected)
    if (
        contract.fingerprint(ledger) != study["record_digest"]
        or entry["source"] != "proposal"
        or test["sha256"] != receipt["test_sha256"]
        or record["receipt"] != receipt["sha256"]
        or record["upstream"] != ["yes", "yes"]
        or record["tests"] != ["fail", "pass"]
        or record["probes"] != 6
        or any(c["reason"] != "success" for c in case["arms"].values())
    ):
        raise ValueError("The featured regression must match the recorded test.")
    return {
        "call": contract.call_text(spec),
        "expected": contract.format_outcome(expected),
        "outputs": [contract.format_outcome(item["outcome"]) for item in receipt["snapshots"]],
        "test": test,
        "receipt": receipt,
        "usage": arm["usage"],
        "probes": record["probes"],
        "title": entry["summary"],
        "url": entry["url"],
        "merge": "https://github.com/" + case["repo"] + "/pull/" + str(case["pr"]),
        "revisions": entry["revisions"],
    }


def payload() -> dict:
    _, coverage = verify_coverage()
    validation = report_json("validation-results.json")
    consequences = report_json("consequences.json")
    if consequences["total"] != validation["splits"]["eval"]["total"]:
        raise ValueError("Rebuild the consequence study for this validation set.")
    labels = {probe["id"]: probe["label"] for probe in runner.catalog()}
    labels.update(_missing="Needs more detail", _other="Outside the catalog")
    cases = {row["id"]: row["text"] for row in validation["cases"]}
    presets = {item["id"]: item["body"] for item in EXAMPLES}
    walkthrough = linked_investigation(next(item for item in EXAMPLES if item["id"] == "click-linked"))
    presets["click-linked"] = walkthrough.pop("initial")
    presets["known-miss"] = cases["sample-distribution"]
    challenge = claim_results()
    fields = (
        "cases",
        "experiment",
        "field",
        "selection",
        "consequences",
        "repeats",
        "records",
        "release_rows",
    )
    locations = {
        name: {key: results[key] for key in ("version", "ref", "all", "rows")}
        for name, results in (("click", location_results()), ("pytest", transfer_results()))
    }
    repository = verify_repository()
    revised = {k: verify_followup(k) for k in ("D", "E", "F", "G")}
    all_cases = repository["cases"] + [row for result in revised.values() for row in result["cases"]]
    ids = {(r["repo"].lower(), r["number"]) for r in all_cases}
    if len(ids) != len(all_cases) or len(ids) != 197 or len({key[0] for key in ids}) != 58:
        raise ValueError("Refresh the portfolio sample counts.")
    return {
        "drafting": drafting_results(),
        "repository": {
            **repository_walkthrough(),
            "featured": featured_replay(revised["E"]),
            "protocol": repository["trial"],
            "groups": {
                **repository["groups"],
                **{k: result["summary"] for k, result in revised.items()},
            },
            "plans": {k: result["plan"] for k, result in revised.items()},
        },
        "model": export_ranker(),
        "search": export_search(),
        "challenge": {key: challenge[key] for key in fields},
        "locations": locations,
        "exercise": pair_exercise(),
        "state": strength_results()["studies"]["jsonpath-nonmapping"],
        "state_test": strengthened_test("jsonpath-nonmapping"),
        "labels": labels,
        "presets": presets,
        "walkthrough": walkthrough,
        "measurements": recordings(),
        "examples": example_recordings(),
        "coverage": coverage,
        "recent": verify_recent()["scores"],
        "followups": verify_followups(),
        "assertions": verify_upstream(),
        "validation": validation,
        "consequences": consequences,
        "mutations": mutation_results(),
        "extended_test": extended_test(),
    }


def build() -> Path:
    assets = ROOT / "web" / "dist" / "assets"
    screen = ROOT / "docs" / "images" / "investigation.png"
    styles = (TOUR / "style.css").read_text(encoding="utf-8")
    for placeholder, pattern in (
        ("GEIST_FONT", "geist-latin-*.woff2"),
        ("MONO_FONT", "geist-mono-latin-*.woff2"),
    ):
        (font,) = assets.glob(pattern)
        styles = styles.replace(placeholder, data_url(font, "font/woff2"))
    notices = (ROOT / "docs" / "web-notices.txt").read_text(encoding="utf-8")
    font_notices = notices[notices.index("Geist ") :].split("-" * 72)[0]
    licenses = [font_notices] + [
        (ROOT / "docs" / f"{name}-notices.txt").read_text(encoding="utf-8")
        for name in ("embedding", "test")
    ]
    data = json.dumps(payload(), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    # Data is never interpreted as script or markup.
    values = {
        "ICON_DATA": data_url(ROOT / "web" / "public" / "favicon.svg", "image/svg+xml"),
        "SCREEN_DATA": data_url(screen, "image/png"),
        "<!-- LICENSES -->": html.escape("\n\n".join(licenses)),
        "<!-- STYLES -->": f"<style>{styles}</style>",
        "<!-- DATA -->": '<script id="payload" type="application/json">'
        + data.replace("<", "\\u003c")
        + "</script>",
        "<!-- LOGIC -->": "\n".join(
            "<script>\n" + (TOUR / script).read_text(encoding="utf-8") + "\n</script>"
            for script in ("ranker.js", "search.js", "tour.js")
        ),
    }
    page = (TOUR / "index.html").read_text(encoding="utf-8")
    for key, value in values.items():
        if key not in page:
            raise ValueError(f"Missing template slot {key}")
        page = page.replace(key, value)
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(page, encoding="utf-8")
    return OUTPUT


if __name__ == "__main__":
    output = build()
    print(f"{output.name} · {output.stat().st_size:,} bytes")
