#!/usr/bin/env python3
"""Verify the offline workbench and its recorded studies without publishing anything."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--web", action="store_true", help="Also rebuild the UI, run browser tests and check the tour."
    )
    parser.add_argument(
        "--historical",
        action="store_true",
        help="Also reconstruct the previous planner in a temporary folder. Requires patch.",
    )
    parser.add_argument(
        "--live-lab",
        action="store_true",
        help="Also require and test macOS isolation, installed on-device weights, replay sources and agent controls.",
    )
    parser.add_argument("--verbose", action="store_true", help="Show successful subprocess output.")
    parser.add_argument(
        "--exact-runtime",
        action="store_true",
        help="Also require the same Python patch version as the recorded study.",
    )
    args = parser.parse_args()
    if not (3, 11) <= sys.version_info[:2] <= (3, 15):
        parser.error("Use CPython 3.11–3.15. The strict reference runs used 3.12.14.")
    environment = {key: value for key, value in os.environ.items() if not key.startswith("STILLBROKEN_")}
    environment.update(
        PYTHONDONTWRITEBYTECODE="1",
        STILLBROKEN_EXHAUSTIVE="1",
        STILLBROKEN_LIVE="0",
        SKIP_AXE="0",
        PYTHON=sys.executable,
    )
    if "STILLBROKEN_WHEELS" in os.environ:
        environment["STILLBROKEN_WHEELS"] = str(
            Path(os.environ["STILLBROKEN_WHEELS"]).expanduser().resolve()
        )
    image = os.environ.get("STILLBROKEN_BOX_IMAGE", "")
    if re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        environment["STILLBROKEN_BOX_IMAGE"] = image
    if os.environ.get("STILLBROKEN_REQUIRE_BOX") in ("0", "1"):
        environment["STILLBROKEN_REQUIRE_BOX"] = os.environ["STILLBROKEN_REQUIRE_BOX"]
    if args.live_lab:
        if sys.platform != "darwin" or not args.web:
            parser.error("--live-lab requires macOS and --web.")
        environment.update(
            STILLBROKEN_TEST_AGENTS="1",
            STILLBROKEN_TEST_BOX="macos",
            STILLBROKEN_REQUIRE_BOX="1",
            STILLBROKEN_MLX="1",
            STILLBROKEN_REPLAY_ISSUE="1",
        )
    python = (sys.executable, "-EsBS")
    start = monotonic()

    def run(*command: str, cwd: Path = ROOT, stdin: bytes | None = None) -> None:
        print("→", shlex.join(("python", *command[2:]) if command[:2] == python else command), flush=True)
        job = subprocess.run(
            command,
            cwd=cwd,
            env=environment,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=False,
        )
        log = job.stdout.decode("utf-8", "replace").strip()
        if job.returncode or args.verbose:
            print(log, flush=True)
        elif "unittest" in command:
            print("\n".join(log.splitlines()[-3:]), flush=True)
        elif log:
            lines = log.splitlines()
            message = next(
                (
                    line
                    for line in lines
                    if line.startswith(("Reproduced ", "Replayed ", "Checked ", "Recorded "))
                ),
                None,
            )
            print(" ", message or (lines[0] if lines[-1] == "}" else lines[-1]), flush=True)
        if job.returncode:
            raise SystemExit(job.returncode)

    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="verify-", dir=work) as tmp:
        scratch = Path(tmp)
        environment["TMPDIR"] = tmp
        run(*python, "scripts/fetch_wheels.py", "--verify-only")
        run(*python, "scripts/fetch_examples.py", "--verify-only")
        run(*python, "scripts/wheel_notices.py", "--check", "docs/wheel-notices.txt")
        run(*python, "scripts/index_tests.py", "--check")
        run(*python, "-m", "unittest", "discover", "-s", "tests")
        run(*python, "-m", "unittest", "discover", "-s", "benchmarks/repository/sampling")
        run(*python, "-m", "benchmarks.repository.trial", "verify")
        run(*python, "-m", "benchmarks.repository.score", "check")
        run(*python, "-m", "benchmarks.repository.checkout_study", "--check")
        run(*python, "-m", "benchmarks.followup.wheel_study", "--check")
        run(*python, "-m", "benchmarks.followup.development", "check")
        for study in ("score", "recheck", "transfer", "field"):
            run(*python, "-m", f"benchmarks.assistance.{study}", "check")
        for sample in ("D", "E", "F", "G"):
            run(*python, "-m", "benchmarks.followup.final", sample, "verify")
            run(*python, "-m", "benchmarks.followup.score", sample, "check")
        run(*python, "scripts/capture_lab.py", *(["--rerun"] if args.live_lab else []))
        run(*python, "scripts/replay_issue.py", "--list")
        run(*python, "scripts/verified_drafts.py")
        run(*python, "scripts/verify_discovery.py")
        run(*python, "scripts/replay_prediction.py", "--list")
        run(*python, "-m", "benchmarks.grounding.control_trial")
        run(*python, "-m", "benchmarks.grounding.setup_trial")
        run(*python, "-m", "benchmarks.grounding.original_recovery")
        run(*python, "-m", "benchmarks.grounding.claim_controls")
        run(*python, "-m", "benchmarks.grounding.app_controls")
        run(*python, "-m", "benchmarks.grounding.service_replay")
        run(*python, "-m", "benchmarks.grounding.diagnostics")
        run(*python, "-m", "benchmarks.grounding.readiness_audit")
        run(*python, "scripts/replay_assisted.py", "--list")
        run(*python, "scripts/draft_pack.py", "--audit")
        run(*python, "-m", "benchmarks.grounding.sample_proof")
        run(*python, "-m", "benchmarks.grounding.report_fit")
        groups = "GHIJKL"
        run(
            *python,
            "-m",
            "benchmarks.grounding.editor_trial",
            *(flag for g in groups for flag in ("--group", g)),
        )
        for group in groups:
            run(*python, "-m", "benchmarks.grounding.claim_trial", "--group", group, "audit")
        for group in "KL":
            run(*python, "-m", "benchmarks.grounding.app_trial", "--group", group, "audit")
        for module in ("general_trial", "broader_trial"):
            run(*python, "-m", "benchmarks.grounding." + module, "audit")
        for group in "KLMNO":
            module = "fixture_trial" if group == "O" else "revision_trial"
            run(*python, "-m", f"benchmarks.grounding.{module}", "--group", group, "audit")
        for dataset in ("original", "holdout"):
            for name in ("run", "history", "device"):
                run(*python, "-m", f"benchmarks.{name}", "--dataset", dataset, "--check")
        for name in ("validation", "field", "decision_study", "representation", "consequences"):
            run(*python, "-m", f"benchmarks.{name}", "--check")

        for name in (
            "location",
            "location_audit",
            "context_audit",
            "transfer",
            "strength",
            "prospective",
        ):
            run(*python, "-m", f"benchmarks.{name}", "--check")
        run(*python, "-m", "benchmarks.recheck", "--check")
        run(*python, "-m", "benchmarks.coverage", "--check")
        run(*python, "-m", "benchmarks.coverage_display", "--check")
        run(*python, "-m", "benchmarks.coverage_consumers", "--check")
        run(*python, "-m", "benchmarks.coverage_search", "--check")
        # Rebuild both follow-up studies and their rendered summary from the pinned records.
        run(*python, "-m", "benchmarks.coverage_more", "--check")
        run(*python, "-m", "benchmarks.coverage_upstream", "--check")
        run(*python, "-m", "benchmarks.observations", "--check")
        run(*python, "scripts/review_card.py", "--check")
        run(*python, "-m", "benchmarks.mutations", "--check")
        run(*python, "-m", "benchmarks.pilot", "--check")
        for dataset in ("original", "holdout", "validation"):
            prefix = "" if dataset == "original" else dataset + "-"
            name = prefix + "replay-results.json"
            recorded = ROOT / "benchmarks" / name
            replayed = scratch / name
            options = [] if dataset == "validation" else ["--archived-device"]
            run(
                *python,
                "-m",
                "benchmarks.replay",
                "--dataset",
                dataset,
                *options,
                "--output",
                str(replayed),
            )
            current = json.loads(replayed.read_text(encoding="utf-8"))
            reference = json.loads(recorded.read_text(encoding="utf-8"))
            if current.get("python") != sys.version.split()[0] or not reference.get("python"):
                raise SystemExit(f"Unexpected interpreter metadata in {name}.")
            if reference["python"] != current["python"] and not args.exact_runtime:
                print(
                    f"  Comparing outcomes on Python {current['python']} with Python {reference['python']}."
                )
                # Only the interpreter label may vary. All counts, cases, decisions,
                # versions, policy controls and recorded model metadata must agree.
                reference["python"] = current["python"]
            if current != reference:
                raise SystemExit(f"Saved replay differs from fresh evidence in {name}.")
        for name in ("decision_study", "consequences", "prospective"):
            run(*python, "-m", f"benchmarks.{name}", "--replay")

        if args.historical:
            if not shutil.which("patch"):
                parser.error("Install the POSIX patch utility to reproduce the previous planner.")
            previous = scratch / "previous"
            for folder in ("stillbroken", "benchmarks"):
                shutil.copytree(
                    ROOT / folder, previous / folder, ignore=shutil.ignore_patterns("__pycache__")
                )
            diff = (previous / "benchmarks/archive/planner-v1.patch").read_bytes()
            run("patch", "-E", "-p1", cwd=previous, stdin=diff)
            for dataset in ("original", "holdout"):
                run(*python, "-m", "benchmarks.history", "--dataset", dataset, "--reproduce", cwd=previous)

        if args.web:
            if not shutil.which("pnpm") or not (ROOT / "web/node_modules").is_dir():
                parser.error("Install the frontend dependencies with pnpm first. See README.md.")
            run(*python, "scripts/web_notices.py", "--check", "docs/web-notices.txt")
            for step in ("format:check", "test", "build", "e2e"):
                run("pnpm", "--dir", "web", "run", step)
            run(*python, "scripts/build_tour.py")
            run("pnpm", "--dir", "web", "run", "tour")
            run("pnpm", "--dir", "web", "run", "cover")

    print(f"Verification passed in {monotonic() - start:.1f} s on Python {sys.version.split()[0]}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
