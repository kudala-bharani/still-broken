"""Old and revised release advice on identical inputs, without access to labels."""

from __future__ import annotations

from hashlib import sha256
import json

from stillbroken import preflight, runner, service
from stillbroken.claim import assess_claim
from stillbroken.intake import REPOSITORIES, report_text
from stillbroken.planner import plan
from stillbroken.planner._versions import version_from_text
from stillbroken.releases import attribute


def previous(report: dict, package: str | None = None) -> dict:
    """Reconstruct the former default planner and its second opinion.

    The check in web/tests/workflow.test.mjs verifies exact reproduction of
    the full 150-case archive, including every selected release and action.
    """
    text = report_text(report)
    probes = runner.catalog()
    first = preflight.check_inputs(text, plan(text, probes, package=package, mode="local"))
    second = preflight.check_inputs(text, assess_claim(text, probes, package=package))
    if "ready" in {first["status"], second["status"]} and any(
        first[key] != second[key] for key in ("status", "probe_id", "params", "reported_version")
    ):
        first["fit_review"] = second
    return first


def compact(plan: dict) -> dict:
    if plan.get("error_code"):
        raise ValueError("A planner failed.")
    result = {k: plan[k] for k in ("status", "package", "probe_id", "params", "reported_version")}
    if "fit_review" in plan:
        result["fit_review"] = {"status": plan["fit_review"]["status"]}
    for signal in plan["signals"]:
        if signal["name"] in {"Scope check", "Input check"}:
            result["finding"] = signal["value"]
    return result


def predict(item: dict) -> dict:
    """Use only the same fields a public import or a pasted report supplies."""
    report = {"body": item["body"], "title": item.get("title", "")}
    package = REPOSITORIES.get(item.get("repo", "").lower())
    text = report_text(report)
    digest = sha256(text.encode()).hexdigest()
    if item.get("component"):
        if not package:
            raise ValueError("The release component needs a known package.")
        versions = {v["version"] for v in runner.release_info(package)}
        prior = version_from_text(text, package, versions)[0]
        current = attribute(text, package, prior)
        return {
            "sha256": digest,
            "before": {"status": "clear" if prior else "none", "version": prior},
            "after": {"status": current.status, "version": current.version},
        }
    first = previous(report, package)
    second = service.analyze({"report": report, "package": package, "review_fit": True})
    return {"sha256": digest, "before": compact(first), "after": compact(second)}


if __name__ == "__main__":
    import sys

    json.dump([predict(x) for x in json.load(sys.stdin)], sys.stdout, allow_nan=False)
