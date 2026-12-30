"""Check how the selected GitHub reports reached the scorecard.

Only portable metadata is read. Fingerprints bind our local records to each
other. They do not independently timestamp a study or reconstruct private
screening decisions from the original GitHub pages.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from .outcomes import validate
from .study import HERE, digest, load


def _time(value):
    stamp = datetime.fromisoformat(value)
    validate(stamp.tzinfo is not None, "Missing timezone.")
    return stamp


def _rows(group, manifest, bases, cases):
    rows = manifest["rows"]
    n = len(rows)
    validate(
        n > 0
        and group == manifest["group"]
        and n == manifest["selected"] == len(cases) == len(bases)
        and n + manifest["shortfall"] == manifest["target"]
        and manifest["shortfall"] >= 0,
        "Sample size or target changed.",
    )
    repos = Counter()
    identities = set()
    for k, (row, base, case) in enumerate(zip(rows, bases, cases, strict=True), 1):
        validate(
            set(row) == {"repo", "number", "url", "created_at", "sha256", "skip"}
            and set(base) == {"repo", "number", "base"}
            and case["case"] == f"{group}{k:02}"
            and all(case[name] == value for source in (row, base) for name, value in source.items()),
            "Ordered report or pre-fix revision changed.",
        )
        repos[case["repo"]] += 1
        identities.add((case["repo"].casefold(), case["number"]))
    validate(
        n == len(identities) == len({r["sha256"] for r in rows})
        and max(repos.values()) <= manifest["quota_per_repository"]
        and len({r["repo"] for r in manifest["repositories"]}) == len(manifest["repositories"])
        and dict(repos) == {r["repo"]: r["selected"] for r in manifest["repositories"] if r["selected"]},
        "Duplicate report or inconsistent sampling quotas.",
    )


def _chronology(planner, seals, frozen, *, prospective):
    locked = _time(planner["sealed_at"])
    decisions, blinded, reviews, runs = (
        _time(seals["stages"][stage]["at"]) for stage in ("decisions", "blinding", "reviews", "runs")
    )
    validate(
        max(frozen, locked) <= decisions <= blinded <= reviews <= runs,
        "A recorded stage precedes its inputs.",
    )
    if prospective:
        validate(locked <= frozen, "The prospective reader was locked after selection closed.")


def _binding(root, group, bound, pins, plan, selected):
    previous = root / "selection"
    validate(
        bound["precommit"] == pins["precommit.json"]
        and _time(plan["sealed_at"]) <= _time(bound["sealed_at"]) <= selected,
        "The selection does not match the registered search.",
    )
    for name in {"L": "K", "M": "K", "N": "KM", "O": "N"}[group]:
        source = previous / name / "freeze.json"
        validate(
            bound[name + "_freeze"] == digest(source)
            and _time(load(source)["sealed_at"]) <= _time(bound["sealed_at"]),
            "This search was bound to a different sample.",
        )
    if group == "N":
        validate(
            bound["M_bound"] == digest(previous / "M/bound.json")
            and bound["M_precommit"] == digest(previous / "M/precommit.json"),
            "The continuation differs from the original search.",
        )
    if group == "O":
        lock = _revision(root)
        validate(
            bound["reader_sha256"] == lock["readers"]["O"]
            and bound["method"] == plan["method"] == pins["method.json"]
            and bound["prior_exclusions"]["sha256"] == plan["prior_sha256"]
            and _time(lock["sealed_at"]) <= _time(bound["sealed_at"]),
            "The project search used a different method or reader.",
        )


def audit(group, root=HERE):
    validate(group in tuple("GHIJKLMNO"), "Unknown sample.")
    source = root / "selection" / group
    freeze = load(source / "freeze.json")
    pins = freeze["sha256"]
    extra = ("counts.json",) if group in ("M", "N") else ("method.md",)
    if group == "O":
        extra = ("method.json", "funnel.json", "method.md", "accounting.json")
    if group in ("L", "M", "N", "O"):
        extra += ("bound.json",)
    if group == "L":
        extra += ("extension.md", "census.md", "strata.json", "accounting.json")
    for name in ("precommit.json", "manifest.json", "bases.json", "protocol.md", *extra):
        file = source / name
        validate(
            file.is_file() and not file.is_symlink() and digest(file) == pins[name], "Sample file changed."
        )
    plan = load(source / "precommit.json")
    protocol = (
        plan["method"][f".work/improve/sampling-{group}/protocol.md"]
        if group in ("M", "N")
        else plan["plan"]["protocol.md"]
    )
    validate(protocol == pins["protocol.md"], "The sampling protocol changed after registration.")
    manifest = load(source / "manifest.json")
    bases = load(source / "bases.json")
    frozen = _time(freeze["sealed_at"])
    validate(
        _time(plan["sealed_at"]) <= _time(manifest["selected_at"]) <= frozen,
        "Invalid selection chronology.",
    )
    if group in "LMNO":
        _binding(root, group, load(source / "bound.json"), pins, plan, _time(manifest["selected_at"]))
    primary = root / group
    first = primary if group in ("M", "N", "O") else root / ("app" if group in "KL" else "claims") / group
    revision = root / "revised" / group if group in "KLMN" else first
    for folder in dict.fromkeys((primary, first, revision)):
        seals = load(folder / "seals.json")
        validate(
            digest(source / "freeze.json") == seals["sample"]
            and digest(folder / "planner.json") == seals["planner"]
            and digest(folder / "cases.json") == seals["files"]["cases.json"],
            "Sampling evidence and planner records disagree.",
        )
        _rows(group, manifest, bases, load(folder / "cases.json"))
        planner = load(folder / "planner.json")
        prospective = group in "KLMNO" and (folder != revision or group in "NO")
        _chronology(planner, seals, frozen, prospective=prospective)
        if group in "KLMNO" and folder == revision:
            lock = _revision(root)
            pin = lock["readers"][group] if group == "O" else lock["recheck"][group]
            validate(
                seals["planner"] == pin and planner["policy"]["precommit"][group] == pins["precommit.json"],
                "Different revision planner or protocol.",
            )
            if group == "O":
                validate(
                    lock["precommit"] == pins["precommit.json"]
                    and lock["protocol"] == pins["protocol.md"]
                    and all(plan["plan"][name] == pins[name] for name in ("method.json", "funnel.json"))
                    and _time(planner["sealed_at"]) < _time(lock["sealed_at"]) < frozen,
                    "Different project confirmation sample.",
                )
    return {k: manifest[k] for k in ("target", "shortfall", "selected", "selected_at")}


CONFIRMATION = "22ddcd919923cc226a9992d9605cb76f23f20cd327f016edc41055a99eb45f8c"
CONTINUATION = "4996e9e7de1156fbf7304764636f0569ab4dff9acd8b085f12842fd715af987f"
HISTORY = "cb2e6ace58c51d26b4a4515b7d1fd5143aaea3c793945c565f6ebaa763f9265f"


def _revision(root):
    file = root / "selection/project-confirmation.json"
    validate(digest(file) == CONFIRMATION, "Project confirmation changed.")
    plan = load(file)
    validate(plan["original"] == HISTORY, "Different project comparison.")
    return plan


def _projects(manifest):
    names = {r["repo"]: r["repository_id"] for r in manifest["repositories"]}
    projects = [names[r["repo"]] for r in manifest["rows"]]
    validate(all(type(i) is int and i > 0 for i in projects), "Missing repository ID.")
    return projects


def reference():
    registration = HERE / "selection/project-overlap.json"
    validate(digest(registration) == HISTORY, "Project comparison changed.")
    plan = load(registration)
    validate(
        digest(HERE.parents[1] / "docs/project-overlap.md") == plan["protocol"],
        "Project comparison method changed.",
    )
    projects = set()
    for key in "GHIJ":
        name = f"selection/{key}/manifest.json"
        path = HERE / name
        validate(digest(path) == plan["reference"][name], "Different development reports.")
        projects.update(_projects(load(path)))
    validate(len(projects) == 43, "Different development projects.")
    return plan, projects


def _breakdown(cards, project_ids, known):
    groups = {"in_development": [], "outside_development": []}
    for card, project in zip(cards, project_ids, strict=True):
        segment = "in_development" if project in known else "outside_development"
        groups[segment].append((card, project))
    counts = {}
    for segment, items in groups.items():
        sides = [Counter(c["stages"][index] for c, _ in items) for index in range(2)]
        counts[segment] = {
            "projects": len({project for _, project in items}),
            "reports": len(items),
            "cases": [c["case"] for c, _ in items],
            **{
                name: {
                    "verified": side["full"] + side["narrow"],
                    "full": side["full"],
                    "narrow": side["narrow"],
                }
                for name, side in zip(("model", "without_model"), sides, strict=True)
            },
        }
    return counts


def project_history(group, cards):
    validate(group in ("K", "L", "M", "N", "O"), "Project history only applies to new samples.")
    plan, known = reference()
    source = HERE / "selection" / group
    trial = HERE / group if group in ("M", "N", "O") else HERE / "app" / group
    lock = group if group in ("M", "N", "O") else group + "app"
    if group == "O":
        plan = _revision(HERE)
    if group == "N":
        record = HERE / "selection/project-continuation.json"
        validate(digest(record) == CONTINUATION, "Continuation comparison changed.")
        plan = load(record)
        validate(
            plan["original"] == HISTORY
            and digest(HERE.parents[1] / "docs/broader-replication.md") == plan["protocol"],
            "The project comparison must retain the original method.",
        )
    validate(
        digest(trial / "planner.json") == plan["readers"][lock]
        and _time(plan["sealed_at"]) < _time(load(source / "freeze.json")["sealed_at"]),
        "Expected a separate project comparison before the sample was sealed.",
    )
    manifest = load(source / "manifest.json")
    validate([c["url"] for c in cards] == [r["url"] for r in manifest["rows"]], "Different report order.")
    projects = _projects(manifest)
    if group == "O":
        consulted = set().union(
            *(_projects(load(HERE / "selection" / k / "manifest.json")) for k in "GHIJKLMN")
        )
        validate(consulted.isdisjoint(projects), "Reused project in project confirmation.")
    return _breakdown(cards, projects, known)


if __name__ == "__main__":
    for folder in sorted((HERE / "selection").iterdir()):
        if folder.is_dir() and not folder.name.startswith("."):
            data = audit(folder.name)
            print(
                folder.name,
                data["selected"],
                "selected for a target of",
                data["target"],
                data["selected_at"],
            )
