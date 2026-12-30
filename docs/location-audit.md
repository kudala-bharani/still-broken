# A changed file can contain the wrong test

This **post-hoc diagnostic** asks how often a suggested example function itself changed. It uses the [original study](retrieval-plan.md), the same 49 Click issues and 48 merges, and unchanged rankings. We added the diagnostic after reading the file results. It played no role in choosing the default.

Keyword search found a later-edited file in its top three for **40 of 49** issues. A suggested function matched for **7 of 49**. In 31 cases, none of the added or modified test functions had the same path and qualified name in the Click 8.1.8 index. Even among the remaining 18, the seven exact matches leave 11 misses.

| Method | File at 1 | File in first 3 | Function at 1 | Function in first 3 |
| --- | ---: | ---: | ---: | ---: |
| Largest files | 15 | 28 | — | — |
| Keyword | 28 | 40 | 4 | 7 |
| Embeddings | 18 | 30 | 1 | 2 |
| Hybrid | 23 | 40 | 2 | 6 |

Each cell counts issues. Each method can earn at most one hit per issue. The largest-files baseline only ranks files.

For [#2897](https://github.com/pallets/click/issues/2897), the first keyword result pointed to `tests/test_options.py`. [PR #2930](https://github.com/pallets/click/pull/2930/files) did change that file. Its changed tests had no exact counterpart in the old index. For [#2899](https://github.com/pallets/click/issues/2899), the first suggestion was `tests/test_utils.py::test_echo_via_pager` and [PR #3470](https://github.com/pallets/click/pull/3470/files) modified that function.

## How the audit works

1. Compare each merge with its first parent. Keep direct `tests/*.py` files added or changed. Check the PR number in the commit message, the file set against the archived labels, and the 321 indexed names against the [historical tree](https://github.com/pallets/click/tree/934813e4d421071a1b3db3973c02fe2721359a6e/tests).
2. Parse the source as Python syntax. Compare top-level functions and class methods beginning with `test`. Count additions and syntax changes, including changes to decorators and docstrings. Ignore line offsets and ordinary comments. Exclude deletions. A rename counts under the destination name.
3. Match each change by exact file path and qualified function name. Compare the representative in each of the first three ranked files with those names. A change to a fixture, helper or external parameter table alone can escape this rule. An incidental edit can qualify. Neither outcome establishes reproduction, fault location or time saved.

The keyword method gained 16 file hits and lost 4 compared with ranking by size, with 29 ties. For 36 issues the merge changed a single test file. For that subset the counts were 28 for keyword, 19 for size, 20 for embeddings and 28 for hybrid. Issues #2894 and #2897 share a merge and are hits for every file ranker. Counting that merge once gives 39 of 48 for keyword and 27 of 48 for size. This is a retrospective sample and issue text can include later edits.

## Verify

From the project root, `python3 -B -m benchmarks.location_audit --check` verifies the [archive](../benchmarks/location-audit.json) against its digest, reconciles the historical IDs and file order with the [frozen results](../benchmarks/location-results.json) and recomputes counts offline. Each row includes the issue number, merge, first parent, historical IDs and representative choices. Names missing from the index are stored as SHA-256 digests of `path::qualified_name`. The archive omits report text and test source.

To rebuild the labels, point `--checkout` at a local Click Git repository containing 8.1.8, the sampled merges and their first parents. One way to obtain a temporary copy is to run the following from a folder with no existing `click-history` directory.

```sh
git clone --single-branch --branch main --no-tags --no-checkout \
  --shallow-since=2024-12-01 https://github.com/pallets/click.git click-history
python3 -B -m benchmarks.location_audit --checkout click-history
```

The clone needs network access. The audit reads Git trees and blobs at the recorded commits and parses them without importing or running Click. It checks the selected merges and their test edits. It relies on the original collection for issue-to-PR attribution.

To verify the representative rankings from separately obtained snapshots, pass `--reports records.json`. Supply a local JSON array of the 49 public issue objects, each with integer `number` and strings `title` and `body`. Extra fields are ignored. A missing, duplicate or edited record fails the comparison. Both optional arguments can be used together.

## What if a reader expands each file?

Each file score can include two other matching functions. We added a disclosure for those contributors and checked the same 49 cases again. This was a **post-hoc** inspection with a larger reading budget. Every leading suggestion matched the original frozen ranks.

| Method | Initial names | Initial hits | Names after expanding all files | Hits after expanding | Hits if only the first file is expanded and read |
| --- | ---: | ---: | ---: | ---: | ---: |
| Keyword | 147 | 7 | 433 | 10 | 6 |
| Semantic | 142 | 2 | 305 | 2 | 1 |
| Hybrid | 147 | 6 | 435 | 9 | 4 |

Each hit counts one report with a function that changed under the same qualified name and relative path. A name counts once per appearance across reports. Expanding every keyword result found three extra cases, [#2945](https://github.com/pallets/click/issues/2945), [#2986](https://github.com/pallets/click/issues/2986) and [#3019](https://github.com/pallets/click/issues/3019), at the cost of 286 additional names. This does not estimate actual reading time. The product keeps the initial file list short and makes the other names available on request.

The [supporting archive](../benchmarks/context-audit.json) stores indices into the pinned Click 8.1.8 metadata. The [auditor](../benchmarks/context_audit.py) checks that each suggestion points to the correct file and recomputes the totals. `python3 -B -m benchmarks.context_audit --check` runs offline. With `--refresh` it re-fetches the original public reports, checks their text hashes and reruns both implementations.
