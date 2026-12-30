# What if every proposed check ran without review?

**Six of the local classifier’s 18 upgrade suggestions came from reports that called for clarification or fell outside the catalog.** A seventh used a different input and happened to name the reference version. The other 11 used the exact labeled plan and matched its reference action.

This post-hoc diagnostic reuses the [60 validation reports](../benchmarks/validation.json) after [planner selection](selection.md). It asks what the service would return if someone accepted every ready proposal unchanged. It leaves the default and the review step in place.

## Where each suggestion came from

| Planner | Ready plans | Suggested upgrades | Exact plan | Outside catalog | Needs clarification | Altered input |
|---|---:|---:|---:|---:|---:|---:|
| Evidence check | 24 | 15 | 12 | 2 | 1 | 0 |
| Local classifier | 27 | 18 | 11 | 3 | 3 | 1 |
| Keyword rules | 22 | 13 | 10 | 2 | 0 | 1 |

The last four columns partition **suggested upgrades**. The service names a candidate only when its release evidence meets the [decision policy](../stillbroken/decision.py). A candidate can be valid for the executed check while leaving the reported symptom untested.

The labels specify 20 runnable reports, 26 outside the catalog and 14 requiring clarification. Only the runnable reports have [reference actions](../benchmarks/validation-references.json), including 12 upgrades. The other 40 have no approved plan to support an upgrade. Some clarification cases describe two plausible checks and need a choice about which one to run first.

## Three cases worth inspecting

- **A dotted key.** All three planners replaced the literal field `part.id` with `name` in `quoted-key`. Using full paths as dictionary keys failed on jsonpath-ng 1.8.0 and passed on 1.9.0. The latter was withdrawn, so the policy selected 1.9.1. The run leaves the dotted field untested.
- **Sampling bias.** The service returned `not_reproduced` for all three proposals on `sample-distribution`. Four pydash releases returned two items as requested. Those observations measure length and leave the selection frequency of each item unknown. This case contributes a ready plan to each row and zero upgrades.
- **The same release from different inputs.** The report `negative-limit` uses index −8 on five items. The local classifier and rules tested one item. Both sizes led to jsonpath-ng 1.9.1. The last-item control returned `[0]` for size one and `[4]` for size five. Both altered suggestions count as coincidental matches, once per affected planner.

## How the replay works

The [diagnostic](../benchmarks/consequences.py) reads the [recorded proposals](../benchmarks/validation-results.json) and reconstructs only the operation ID, validated parameters and reported release for [the service](../stillbroken/service.py). It ran **28 distinct plans across 139 release rows** on CPython 3.12.14. Identical requests shared a run across the 73 ready proposals. No planner was called again.

For exact plans the replay checks the entire release matrix against the reference, including the observations, controls, withdrawal flags, action and candidate. For altered plans it compares the resulting action and candidate separately. In the [archive](../benchmarks/consequences.json), each ready proposal points to a zero-based index in `plans`. A missing mode means it abstained. A null `action_matches` means the label gives no reference action. The `coincident_upgrades` count is a subset of `altered_upgrades`.

These are overlapping cases from a small, fixed catalog. The counts describe local service outputs under a hypothetical acceptance rule. The study measured neither reviewer behavior nor the effect of installing a suggested version.

## Reproduce locally

From the project root, recompute decisions and counts from archived observations with Python 3.11 or later. This step needs no wheels.

```sh
python3 -B -m benchmarks.consequences --check
python3 -B -m unittest tests/test_consequences.py
```

With the [pinned wheels](runner.md) already present, rerun all 28 plans and compare every recorded observation and action. Python versions can differ in exception wording, which counts as a replay difference.

```sh
python3 -B -m benchmarks.consequences --replay
```

Use `python3 -B -m benchmarks.consequences --write` to replace only this diagnostic archive with a fresh run. All three commands operate offline.
