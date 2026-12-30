"""Local paired planning and blind review. No comparison revision enters this stage.

A study owns a private output directory. The public record has hashes, votes
and aggregate metrics only. The comparison loader lives in measurement.py.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import tempfile
import time

from benchmarks.followup import archives, inputs
from benchmarks.repository.sampling import verify as sampling
from workbench import check_privacy, contract, grounded, guided, index, model, observations, tools

from .outcomes import ARMS, SECS, VOTES, validate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(path):
    if path.is_symlink():
        raise ValueError("Unexpected link.")
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    """Atomic first write. A resumed run must reproduce the identical bytes."""
    data = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError("Refusing to replace a link.")
    if path.exists():
        validate(data == path.read_bytes(), "A sealed file changed.")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(stream.name, path)
    finally:
        os.unlink(stream.name)


def policy():
    baseline = load(ROOT / "benchmarks/followup/G/plan.json")["policy"]
    source = baseline["sources"].copy()
    for name, sha in source.items():
        validate(digest(ROOT / name) == sha, "The previous planner changed.")
    for name in (
        "docs/grounding-plan.md",
        "benchmarks/followup/archives.py",
        "benchmarks/followup/measure.py",
        "benchmarks/repository/sampling/verify.py",
        "benchmarks/repository/sampling/screen.py",
        "workbench/check_privacy.py",
        "workbench/result_review.py",
        "workbench/intent_review.py",
        "workbench/alignment.py",
        "workbench/answer_spans.py",
        "workbench/grounded.py",
        "workbench/observations.py",
        "workbench/report_blocks.py",
        "workbench/report_links.py",
        "workbench/report_examples.py",
        "workbench/report_values.py",
        "benchmarks/grounding/study.py",
        "benchmarks/grounding/measurement.py",
        "benchmarks/grounding/outcomes.py",
        "benchmarks/grounding/__main__.py",
    ):
        source[name] = digest(ROOT / name)
    validate(tools.MAX_STEPS == 4 and tools.MAX_TOKENS == 384, "Generation limits changed.")
    return dict(
        arms=list(ARMS),
        sources=source,
        seconds=SECS,
        steps=tools.MAX_STEPS,
        tokens=tools.MAX_TOKENS,
        prompt=12288,
        model=baseline["model"],
        revision=baseline["revision"],
        backend="macos",
        comparison="strict",
        repeats=2,
        reviewers=2,
    )


def freeze(path, group):
    validate(re.fullmatch(r"[A-Z]", group), "Choose one group letter.")
    if not path.exists():
        write(path, dict(group=group, sealed_at=now(), python=platform.python_version(), policy=policy()))
    lock = load(path)
    validate(
        lock["policy"] == policy() and lock["group"] == group, "Planner or scoring changed after freeze."
    )
    return lock


class Study:
    def __init__(self, group, sample, out, lock):
        seal = load(lock)
        validate(
            seal["policy"] == policy()
            and seal["group"] == group
            and seal["python"] == platform.python_version(),
            "Use the frozen planner, scorer and Python version.",
        )
        self.seal = seal
        self.sample = sample
        self.out = out
        self.group = group
        self.pins = load(sample / "freeze.json")["sha256"]
        manifest = self._pinned("manifest.json")
        bases = self._pinned("bases.json")
        self.raw = manifest["rows"]
        self.canonical = {
            r["repo"]: r["canonical"].split("/")[1]
            for r in manifest["repositories"]
            if r["canonical"].lower() == r["repo"] and re.fullmatch(sampling.SLUG, r["repo"])
        }
        self.rows = []
        for i, (row, base) in enumerate(zip(self.raw, bases, strict=True), 1):
            validate(
                row["repo"] == base["repo"]
                and row["number"] == base["number"]
                and row["repo"] in self.canonical
                and not row["skip"]
                and 0 < row["number"]
                and re.fullmatch("[a-f0-9]{40}", base["base"]),
                "Invalid frozen input.",
            )
            validate(not any(p in (".", "..") for p in row["repo"].split("/")), "Unsafe source path.")
            self.rows.append({"case": f"{group}{i:02}", **row, "base": base["base"]})
        validate(
            len(self.rows) == len({r["sha256"] for r in self.rows}) > 0, "Empty or duplicated sample."
        )
        validate(len(self.rows) == len({(r["repo"], r["number"]) for r in self.rows}), "Repeated issue.")
        if group == "H":
            validate(
                digest(sample / "freeze.json")
                == "f3ccd860ec41aa0eba8a4fbf2af7abe91114a5c50a24754a7727c5c5ea476760",
                "Unexpected sampling archive.",
            )
            validate(
                digest(sample / "precommit.json")
                == "2af408b205b897fce9ae831772ac6872af88ecc6a56b4f717445a479239070b5",
                "Unexpected sampling commitment.",
            )
        write(
            out / "inputs.json",
            dict(lock=digest(lock), sample=digest(sample / "freeze.json"), rows=self.rows),
        )

    def _pinned(self, name):
        path = self.sample / name
        validate(digest(path) == self.pins[name], "Sampling input changed.")
        return load(path)

    def location(self, root, repo, sha):
        validate(repo in self.canonical and re.fullmatch("[0-9a-f]{40}", sha), "Unknown source.")
        return root / "trees" / sha / self.canonical[repo]

    def reports(self):
        raw = self._pinned("private/runtime.json")
        sampling.compare(self.rows, raw)
        reports = {(r["repo"], r["number"]): {"title": r["title"], "body": r["body"] or ""} for r in raw}
        return {r["case"]: reports[r["repo"], r["number"]] for r in self.rows}

    def stage(self, *, later=None, workers=2):
        """Download inert Python sources only. Only the measurement module supplies merge pins."""
        from concurrent.futures import ThreadPoolExecutor

        def fetch(row):
            k, repo = row["case"], row["repo"]
            sha = later[k]["merge"] if later else row["base"]
            path = archives.download(self, self.out, repo, sha, merge_pin=(repo, sha) if later else None)
            print(k, "staged", flush=True)
            return k, self.staged(path)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            records = dict(pool.map(fetch, self.rows))
        write(self.out / ("target-index.json" if later else "base-index.json"), records)

    @staticmethod
    def staged(path):
        inputs._check_cache(path)
        snapshot = index.scan(path)
        return dict(
            archive=(path.parent / "archive.sha256").read_text().strip(),
            snapshot=snapshot.digest,
            files=len(snapshot.files),
            stats=snapshot.info(),
        )

    def snapshot(self, row, *, later=None):
        k = row["case"]
        sha = later[k]["merge"] if later else row["base"]
        path = self.location(self.out, row["repo"], sha)
        saved = load(self.out / ("target-index.json" if later else "base-index.json"))[k]
        snap = index.scan(path)
        validate(snap.digest == saved["snapshot"], "Indexed source changed.")
        return snap

    def decision(self, k, arm):
        return self.out / "decisions" / f"{k}-{arm}.json"

    def _commit(self, name, paths, previous):
        path = self.out / f"{name}.json"
        pins = {str(p.relative_to(self.out)): digest(p) for p in [*previous, *paths]}
        if not path.exists():
            write(path, dict(sealed_at=now(), sha256=pins))
        validate(load(path)["sha256"] == pins, "Evidence has changed.")

    def decisions(self):
        paths = [self.decision(r["case"], arm) for r in self.rows for arm in ARMS]
        self._commit("decisions", paths, [self.out / "inputs.json", self.out / "base-index.json"])
        return [load(p) for p in paths]

    def plan(self):
        validate(model.installed(), "The pinned local model must be installed.")
        reports = self.reports()
        engine = model.LocalModel()
        try:
            for n, row in enumerate(self.rows):
                k = row["case"]
                ordered = ARMS[n % len(ARMS) :] + ARMS[: n % len(ARMS)]
                todo = [a for a in ordered if not self.decision(k, a).exists()]
                if not todo:
                    continue
                snap = self.snapshot(row)
                for arm in todo:
                    pick = predict(arm, snap, reports[k], engine)
                    write(self.decision(k, arm), dict(case=k, arm=arm, **pick))
                    print(k, arm, pick["status"], pick["ms"], flush=True)
        finally:
            engine.close()
        self.decisions()

    def blind(self):
        decisions = self.decisions()
        reports = self.reports()
        items = {}
        for row in decisions:
            packet = packet_for(row, reports[row["case"]])
            if packet:
                validate(items.setdefault(packet["id"], packet) == packet, "Duplicate blind code.")
        packets = [items[k] for k in sorted(items)]
        path = self.out / "blind.json"
        write(path, packets)
        self._commit("blinding", [path], [self.out / "decisions.json"])
        return packets

    def review(self):
        packet = {r["id"]: r for r in self.blind()}
        paths = [self.out / f"review-{k}.json" for k in (1, 2)]
        pair = []
        for path in paths:
            items = load(path)
            votes = {r["id"]: r for r in items}
            validate(set(votes) == set(packet) and len(votes) == len(items), "Missing or duplicate vote.")
            for key, item in votes.items():
                validate(
                    item["operation"] in VOTES
                    and (
                        item["expectation"] in VOTES
                        if packet[key]["expected"]
                        else item["expectation"] == "open"
                    )
                    and isinstance(item["reason"], str)
                    and item["reason"].strip(),
                    "Incomplete judgment.",
                )
            pair.append(votes)
        self._commit("reviews", paths, [self.out / "blinding.json"])
        return {key: [[v[key]["operation"], v[key]["expectation"]] for v in pair] for key in packet}


def predict(arm, snap, report, engine):
    start = time.monotonic()
    status = "ok"
    usage = {}
    plan = raw = issue = None
    try:
        planner = guided if arm == ARMS[0] else grounded
        raw = planner.investigate(snap, report, model=None if arm == ARMS[2] else engine)
        elapsed = time.monotonic() - start
        usage = raw["usage"]
        if elapsed > SECS:
            status = "late"
        elif usage["errors"]:
            status = "model_error"
        elif raw["reason"] == "budget":
            status = "step_limit"
        if raw["plan"]:
            probe = raw["plan"]
            check_privacy.operation(probe["spec"], probe["expected"])
            cat = contract.Catalog(snap)
            call, _, test = observations.describe(probe["spec"], cat, probe["expected"])
            validate(call == probe["call"] and bool(test) == bool(probe["expected"]), "Invalid draft.")
            plan = dict(
                spec=probe["spec"],
                expected=probe["expected"],
                call=call,
                artifact=test["sha256"] if test else None,
            )
    except Exception as exc:
        elapsed = time.monotonic() - start
        status = "invalid" if raw else "error"
        issue = type(exc).__name__
    return dict(ms=round(elapsed * 1000), status=status, issue=issue, trace=raw, usage=usage, plan=plan)


def packet_for(row, report):
    plan = row["plan"]
    if not plan:
        return None
    expected = plan["expected"]
    answer = contract.format_outcome(expected) if expected is not None else None
    token = contract.fingerprint([row["case"], plan["call"], answer])[:16]
    return {"id": token, **report, "call": plan["call"], "expected": answer}
