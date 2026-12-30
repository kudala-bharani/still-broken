"""Offline audit of GitHub sample identities, prior exclusions, and optional local inputs."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

if __package__:
    from . import screen
else:
    import screen


HERE = Path(__file__).resolve().parent
BENCH = HERE.parents[1]
CUTOFF = "2026-12-29T01:36:27Z"
HEX = re.compile(r"(?<![0-9a-f])[a-f0-9]{64}(?![0-9a-f])", re.I)
SLUG = r"[a-z0-9_.-]+/[a-z0-9_.-]+"
ISSUE = re.compile(rf"(?<![a-z0-9_.-])({SLUG})(?:#|/issues/)([1-9][0-9]*)\b", re.I)
URL = re.compile(rf"https://github\.com/({SLUG})/issues/([1-9][0-9]*)", re.I)
FIELDS = {"repo", "number", "created_at", "sha256", "skip", "url"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def utc(value):
    require(isinstance(value, str), "Missing timestamp.")
    timestamp = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    require(timestamp.strftime("%Y-%m-%dT%H:%M:%SZ") == value, "Noncanonical timestamp.")
    return timestamp


def read(name):
    return json.loads((HERE / name).read_bytes())


def digest(obj):
    content = json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n"
    return sha256(content.encode()).hexdigest()


def extract(obj, ids, hashes):
    if isinstance(obj, list):
        for row in obj:
            extract(row, ids, hashes)
    if not isinstance(obj, dict):
        return
    repo = obj.get("repo") or obj.get("repository")
    if isinstance(repo, str) and re.fullmatch(SLUG, repo, re.I) and type(obj.get("number")) is int:
        ids[repo.lower()].add(obj["number"])
    if isinstance(obj.get("title"), str) and "body" in obj and isinstance(obj["body"], (str, type(None))):
        if screen.normalized(obj["title"], obj["body"]):
            hashes.add(screen.fingerprint(obj["title"], obj["body"]))
    for key, value in obj.items():
        if re.fullmatch(SLUG, key, re.I) and isinstance(value, list):
            if all(type(n) is int and n > 0 for n in value):
                ids[key.lower()].update(value)
        extract(value, ids, hashes)


def prior(index):
    """Rebuild the original digest superset without importing any benchmark module."""
    ids = defaultdict(set)
    hashes = set()
    files = {}
    for name in index["sources"]:
        path = (BENCH / name).resolve()
        require(path.is_relative_to(BENCH) and path.is_file(), "Missing archived source.")
        raw = path.read_bytes()
        files[name] = sha256(raw).hexdigest()
        text = raw.decode("utf-8")
        hashes.update(h.lower() for h in HEX.findall(text))
        for repo, number in ISSUE.findall(text):
            ids[repo.lower()].add(int(number))
        if path.suffix == ".json":
            extract(json.loads(text), ids, hashes)
    archive = index["archive"]
    require(len(files) == archive["source_count"], "Changed archive size.")
    require(digest(files) == archive["inventory_sha256"], "The archived sources have changed.")
    union = {"issues": {k: sorted(v) for k, v in ids.items()}, "digests": sorted(hashes)}
    require(digest(union) == archive["union_sha256"], "Prior exclusion union differs.")
    require(len(hashes) == archive["digest_count"], "Prior fingerprint count differs.")
    require(sum(map(len, ids.values())) == archive["identity_count"], "Prior identity count differs.")
    return {(r, n) for r, numbers in ids.items() for n in numbers}, hashes


def check_group(group, spec, ids, hashes):
    quota, count = (12, 6) if group == "A" else (3, 6 if group == "B" else 10)
    repos, rows = spec["repositories"], spec["rows"]
    require(len({r["repo"] for r in repos}) == len(repos) == count, "Repository list differs.")
    require(len({r["repository_id"] for r in repos}) == count, "Duplicate GitHub repository.")
    require(spec["target"] == count * quota == len(rows) + spec["shortfall"], "Target mismatch.")
    require(spec["quota_per_repository"] == quota and spec["page_size"] == 100, "Changed quota.")
    if group != "A":
        require(spec["max_pull_requests_per_repository"] == 100, "Changed PR limit.")
    require(spec["selected"] == len(rows), "Selected count differs.")
    require(spec["withheld"] == sum(row["skip"] for row in rows), "Withheld count differs.")
    require(not spec["withheld"] or group == "A", "Withheld case entered a matched cohort.")
    require(min(row["created_at"] for row in rows) == spec["earliest_issue"], "Wrong earliest date.")
    require(max(row["created_at"] for row in rows) == spec["latest_issue"], "Wrong latest date.")
    offset = 0
    for item in repos:
        repo = item["repo"]
        require(re.fullmatch(SLUG, repo) and item["canonical"].lower() == repo, "Bad repository.")
        n = item["selected"]
        require(type(n) is int and 0 <= n <= quota and n + item["shortfall"] == quota, "Bad count.")
        require(n <= item["screened"] <= item["returned"] <= 100, "Wrong screening counts.")
        require(n == quota or item["screened"] == item["returned"], "Unexplained shortfall.")
        subset = rows[offset : offset + n]
        offset += n
        require(len(subset) == n and sum(r["skip"] for r in subset) == item["withheld"], "Bad totals.")
        if group == "A":
            keys = [(r["created_at"], r["number"]) for r in subset]
            require(keys == sorted(keys, reverse=True), "Issue order changed.")
        for row in subset:
            require(set(row) == FIELDS and row["repo"] == repo, "Unexpected issue fields or order.")
            number = row["number"]
            require(type(number) is int and number > 0 and type(row["skip"]) is bool, "Bad identity.")
            expected = f"https://github.com/{item['canonical']}/issues/{number}"
            require(row["url"] == expected, "Noncanonical issue link.")
            require(utc(row["created_at"]) < utc(CUTOFF), "Issue created beyond cutoff.")
            require(
                HEX.fullmatch(row["sha256"]) and row["sha256"] == row["sha256"].lower(), "Invalid digest."
            )
            key = (repo, number)
            require(key not in ids, "Duplicate or previously seen identity.")
            require(row["sha256"] not in hashes, "Duplicate or previously seen fingerprint.")
            ids.add(key)
            hashes.add(row["sha256"])
    require(offset == len(rows), "Rows outside repository assignments.")


def validate(data, index):
    require(data["schema"] == 1 and data["cutoff"] == CUTOFF, "Wrong schema or cutoff.")
    require(data["cutoff_inclusive"] is False, "The cutoff is exclusive.")
    groups = data["groups"]
    require(list(groups) == ["A", "B", "C"], "Cohorts changed.")
    order = {g: [r["repo"] for r in spec["repositories"]] for g, spec in groups.items()}
    require(order["A"] == order["B"] and set(order["A"]).isdisjoint(order["C"]), "Bad strata.")
    ids, hashes = prior(index)
    for name in ("A", "B"):
        check_group(name, groups[name], ids, hashes)
    # Other reviewed A/B identities belong solely to the six A/B repositories.
    # C uses ten disjoint repositories. Its exclusion check still needs their text hashes.
    replication = index["replication"]
    hashes.update(replication["additional_report_sha256"])
    require(len(hashes) == replication["digest_count"], "Replication exclusions differ.")
    require(digest(sorted(hashes)) == replication["digest_set_sha256"], "Changed replication pool.")
    check_group("C", groups["C"], ids, hashes)


def compare(rows, reports):
    """Compare the fixed ordinary inputs. Do not print or execute any report text."""
    wanted = {(r["repo"], r["number"]): r for r in rows}
    seen = set()
    require(isinstance(reports, list), "Supply a JSON array of selected issues.")
    for item in reports:
        require(isinstance(item, dict) and "pull_request" not in item, "Unexpected PR or invalid data.")
        if "html_url" in item:
            match = URL.fullmatch(item["html_url"])
            require(match and int(match[2]) == item["number"], "Issue URL mismatch.")
            repo = match[1].lower()
        else:
            repo = item["repo"].lower()
        key = (repo, item["number"])
        require(type(item["number"]) is int and key in wanted and key not in seen, "Unexpected issue.")
        expected = wanted[key]
        require(item["created_at"] == expected["created_at"], "Issue date changed.")
        if expected["skip"]:
            require(not item.get("title") and not item.get("body"), "Omit all withheld text.")
        else:
            title, body = item["title"], item["body"]
            require(screen.fingerprint(title, body) == expected["sha256"], "Issue text changed.")
            require(not screen.withhold(title, body), "This input requires withholding.")
        seen.add(key)
    required = {key for key, r in wanted.items() if not r["skip"]}
    require(required <= seen, "A selected issue is missing.")
    return len(required)


def verify():
    lock = read("freeze.json")
    for name in ("manifest.json", "prior.json", "screen.py", "verify.py"):
        require(
            sha256((HERE / name).read_bytes()).hexdigest() == lock["sha256"][name],
            "Changed public sampling artifact.",
        )
    data = read("manifest.json")
    validate(data, read("prior.json"))
    group = data["groups"]
    timestamp = {key: utc(row["selected_at"]) for key, row in group.items()}
    a, c = (utc(lock["plans"][key]["sealed_at"]) for key in ("AB", "C"))
    require(
        utc(CUTOFF) < a < timestamp["A"] < timestamp["B"] < c < timestamp["C"],
        "Sampling chronology differs.",
    )
    return group


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, help="Optional local JSON array of selected issues.")
    parser.add_argument("--groups", nargs="+", choices=("A", "B", "C"), default=["A", "B", "C"])
    args = parser.parse_args()
    try:
        groups = verify()
        for key, group in groups.items():
            print(f"{key}  {group['selected']}/{group['target']} selected, {group['withheld']} withheld")
        if args.reports:
            require(args.reports.stat().st_size <= 16_000_000, "Input file too large.")
            rows = [row for name in dict.fromkeys(args.groups) for row in groups[name]["rows"]]
            n = compare(rows, json.loads(args.reports.read_bytes()))
            print(f"Verified {n} local report fingerprints.")
        else:
            print("Verified public metadata and prior exclusions offline. Held-out text was not supplied.")
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
        if type(exc) is ValueError and str(exc) in {
            "Issue text changed.",
            "A selected issue is missing.",
            "The archived sources have changed.",
            "Changed public sampling artifact.",
            "Issue date changed.",
            "Omit all withheld text.",
        }:
            parser.error(str(exc))
        parser.error("Sample audit failed. Check the frozen files and any supplied input array.")


if __name__ == "__main__":
    main()
