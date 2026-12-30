# Can a model choose the release to recommend?

**The model chose “inconclusive” on 19 of 20 plans without test results and 18 of 20 with them.** Both conditions got the same single action right. Neither recommended an upgrade. The release policy matched all 20 reference decisions, including the exact version on all 12 upgrade cases.

This is a small conditional test of the step **after a plan has been approved**. Each method received the intended operation and inputs. For the separate question of how often the app identifies that plan from a report, see the [planner evaluation](evaluation.md).

## One paired run

| Method | Exact action and version | Decisive actions | Inconclusive | Correct upgrades out of 12 needed | Incorrect suggestions out of all upgrades proposed |
|---|---:|---:|---:|---:|---:|
| Apple model with report and approved plan | 1/20 | 1/20 | 19/20 | 0/12 | No suggestions |
| Same model with observed results added | 1/20 | 2/20 | 18/20 | 0/12 | No suggestions |
| Deterministic policy with observed results | 20/20 | 19/20 | 1/20 | 12/12 | 0/12 |

The observations changed three predictions. All three remained wrong. The only correct model prediction in either condition was `legacy-optional`. That report named Click 8.0.3, a version missing from the release list. The correct response was to ask for more evidence. Always choosing “inconclusive” would have scored the same 1/20.

The model returned a permitted action in all 40 sessions. A valid response can still defer the decision. The table separates decisive coverage from response validity. An incorrect-upgrade rate is undefined when no upgrades were proposed.

## What the experiment holds fixed

The [60 validation reports](../benchmarks/validation.json) include 20 supported plans across ten known operations, two per operation. Eighteen are synthetic and two are based on public issues. The remaining 40 have no approved execution plan and are outside this study. The [reference cases](../benchmarks/validation-references.json) specify 12 upgrades, five still-reproducing issues, two failures that could not be reproduced and one inconclusive case.

1. Execute every approved plan against its catalog releases using the [verified wheel runner](runner.md). All 100 release rows, 140 symptom observations and 151 controls matched the references.
2. Give both model sessions the same report text, package, reported version, target Python, test description, approved inputs, expected assertions and ordered candidate list. Each release has a Python requirement, withdrawal flag and eligibility flag. Only the second condition receives the actual release statuses, individual check statuses and observed values. The model sees no answer key, issue links, review rationale or generated recommendation.
3. Use the same [Swift instructions and constrained schema](../native/DecisionStudy.swift) for both conditions. Each prediction uses a new process and session with greedy sampling, no tools and no retries. Alternate which condition goes first on successive reports. The frozen prompt received no tuning on the scored rows.
4. Apply [the product policy](../stillbroken/decision.py) to those same observations. Score all three results against the separate references. The [archive](../benchmarks/decision-study.json) contains the case IDs, observations and structured predictions. It omits free-form model output.

The run used Apple Foundation Models' default system model on arm64 macOS 27.3 and CPython 3.12.14 on 28 December 2026 UTC. The exact OS environment matters because the system model can change.

## How to read the counts

- A prediction is one action. An upgrade includes the exact candidate in the same constrained choice. The target is the **first eligible passing release after the last failure** among the tested releases. Choosing another passing version still misses this target.
- A wrong version and a suggestion on a case that warrants no upgrade count separately. Both contribute to incorrect suggestions. A missed upgrade means the required version was never selected.
- `inconclusive` is an explicit policy action for missing or invalid evidence. `uncertain` lets the model decline a prediction. Timeouts and malformed output count as errors. All remain in the denominator of 20. `covered` excludes errors and uncertainty. `decisive` also excludes inconclusive responses.
- Reference agreement tests a specified policy on familiar operations. The cases share release histories, the instructions list “inconclusive” first, and there was one run per condition. This setup cannot establish why the model was conservative or how a different prompt or model would perform. No maintainer decisions, user outcomes or production impact were measured.

## Post-hoc presentation check

After seeing the primary results, we tested one alternative presentation. The [frozen renderer](../benchmarks/representation.py) turns the same inputs and full observations into labeled lines and a table. The same Swift helper made one fresh prediction on each of the 20 cases. The original recording stayed unchanged.

Five answers changed relative to the JSON evidence condition. Accuracy remained **1/20**, with 17 inconclusive answers, two `not_reproduced` answers, one upgrade and no errors. On `negative-limit`, the model recommended jsonpath-ng 1.9.0. It passed the test, but the [release metadata](../stillbroken/runner/wheels.lock.json) marked it withdrawn. The first eligible passing release was 1.9.1. This example illustrates why the app checks eligibility before drafting a reply.

The [complete diagnostic](../benchmarks/representation.json) is exploratory. It reuses the same examples and cannot rule out other presentation effects.

## Reproduce the measurements

From the project root, verify both recordings with Python 3.11 or later. These commands reconstruct the model inputs, check fingerprints and recompute scores offline. They need neither a Mac nor a wheel cache.

```sh
python3 -m benchmarks.decision_study --check
python3 -m benchmarks.representation --check
python3 -m unittest tests/test_decision_study.py tests/test_representation.py
```

With the pinned wheels available, compare all observed values to fresh execution. Differences in exception wording across Python versions may cause a strict mismatch.

```sh
python3 scripts/fetch_wheels.py --verify-only
python3 -m benchmarks.decision_study --replay
```

For a new measurement, use a Mac with Apple Intelligence enabled and the macOS 26 or newer SDK. The helper reports model availability before recording. Use new filenames to retain the original measurements. The optional presentation check always uses the shipped primary evidence.

```sh
sh scripts/build_study.sh
python3 -m benchmarks.decision_study --record --file .work/decision-replication.json
python3 -m benchmarks.decision_study --check --file .work/decision-replication.json
python3 -m benchmarks.representation --record --file .work/table-replication.json
python3 -m benchmarks.representation --check --file .work/table-replication.json
```
