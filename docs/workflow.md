# Two reports can lead to the same test

This page preserves the original comparison. The [follow-up audit](recommendations.md) traces all six mismatches and tests the revised editor on new GitHub reports.

Open **Benchmarks → Claim check → Compare reports**. Pair p18 is the first example. In report A the entire stderr line disappears. In B the text survives and only the newline disappears. The original classifier and Claim check agreed on exactly the same test both times.

The [test implementation](../stillbroken/runner/_recipes.py) contains this line.

```python
return repr(result.output.strip())
```

An empty string fails the check. Stripping whitespace makes the missing newline invisible. The same release evidence could lead to a useful recommendation for A and an unjustified one for B. In the current app, choose **Try report B → Analyze report**. The editor explains the missing measurement and stops before running. Use **Copy question** to ask about line endings. A manual run is still available for measurements alone. For A, compare the actual measurements with the report before confirming the match.

## What I measured

I joined the Python planners to the TypeScript editor’s real selection and advice functions, then replayed the approved recipes on pinned releases. The [audit](../web/tests/workflow.mjs) covered 150 reports, 79 distinct selections and 401 release rows. Each observation had three repeats. No externally generated code entered the worker.

* **Local alone** takes the frozen classifier’s proposal.
* **Require agreement** keeps that proposal, but limits it to measurements when Claim check disagrees about the test, inputs or reported release.
* **Editor** adds the original [preflight checks](../stillbroken/preflight.py) to both paths. These prompt for clarification about conflicting literals, competing inputs or releases, and output order in a single-line check. The normal browser target and release selection logic runs in every scenario. The fallback Python target is 3.12.

**Every result below assumes the reviewer accepts every available proposal and confirms every possible match.** I added the explicit confirmation after looking at the results. The test reruns the same scenario with all confirmations accepted. It separately checks that an upgrade cannot appear before confirmation. These data say nothing about how often people would reject a bad match.

### A separate set of paired reports

Another AI agent wrote [30 synthetic pairs](../benchmarks/workflow-pairs.json) and [expected clear-side inputs](../benchmarks/workflow-expected.json) with access to the catalog and recipes. Each pair has one report with an intended runnable plan and a second report with an ambiguous release, uncertain input or different symptom. The author saw no predictions. The [plan](workflow-plan.md) includes the hashes and the borderline label. Neither labels nor outputs have human validation.

| Policy | Exact plans allowed / 30 clear | Proposed on ambiguous / 30 | Allowed on ambiguous / 30 | Mismatched upgrades / upgrades | Both sides correct / 30 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local alone | 23 | 25 | 25 | 12 / 20 | 2 |
| Require agreement | 18 | 25 | 14 | 9 / 17 | 8 |
| Editor | 18 | 17 | 8 | 6 / 14 | 12 |

An allowed plan can inform the release policy. It can still produce no eligible upgrade. “Both sides correct” requires an exact plan allowed for A and no advice for B, including a proposal restricted to measurements. Requiring the editor to offer **no test at all** for B reduces that last score to 5/30. Removing debatable pair p20 gives 11/29 with both sides correct, still with six mismatched upgrades out of 14.

Compared with the local model alone, the editor held back five additional correct plans on the clear reports. It also allowed 17 fewer incorrect proposals through on the changed reports. The weakest category was a change in what had to be measured. Only two of ten such pairs passed. In p21, recognizing the correct parameter source says nothing about how many times the converter ran. In the clear example of p16 the test was correct but the extractor missed the reported version, which fails the exact-match criterion.

### The earlier 90 reports, now used for development

I had already read the errors in this set and changed the preflight rules in response. These are **regression results**. Keep the [original five-planner evaluation](claim-check.md) separate.

| Policy | Exact plans allowed / 30 | False proposals / 60 | False plans allowed / 60 | Mismatched upgrades / upgrades |
| --- | ---: | ---: | ---: | ---: |
| Local alone | 22 | 26 | 26 | 23 / 35 |
| Require agreement | 21 | 26 | 5 | 5 / 17 |
| Editor | 21 | 19 | 0 | 0 / 12 |

The five cases that slipped through agreement alone were b006, b016, b041, b042 and b050. They involved competing flag types, a line-order complaint, competing exit statuses and uncertain releases. The [regression tests](../tests/test_preflight.py) retain the original predictions and check that the live workflow now pauses. The separate pairs show why a perfect result on known mistakes is insufficient.

## What changed in the app

1. When a custom proposal leads to a candidate, review the actual scope, its limits, the selected release and the original report. Choose **Confirm match** only if the result answers the complaint. Otherwise, copy a follow-up question or edit the plan.
2. A match can be undone. The clarification draft and confirmed reply stay separate. An unchanged rerun retains the decision. A new plan or changed evidence requires fresh review. Already-reviewed sidebar examples and direct manual tests from the library have no custom report to verify.
3. A planner disagreement or negative cross-check still withholds advice. Confirmation cannot remove those restrictions. Exports carry the restricted decision until resolved. Imported runs lack the original report and remain measurements in the browser.
4. This is an interface rule. The local run API, CLI and standalone tests evaluate an explicitly selected recipe. A caller who supplies a recipe directly is responsible for checking the report against it. A matching fingerprint alone cannot establish that connection.

## Reproduce the audit

This command uses the [original editor logic](../benchmarks/evidence_study.py) to preserve the original decisions. The [current replay](recommendations.md#reproduce) includes the additional release and assertion checks.

With the wheels, compatible interpreter, Node and web dependencies from the [setup guide](reproducing.md), run this from the project root. It uses no network or generative model.

```sh
export PYTHON="$(sh './Launch Still Broken.command' --python)"
node --experimental-strip-types --test web/tests/workflow.test.mjs
```

The [reference output](../benchmarks/workflow-results.json) includes individual predictions, release selections, results by category and the sensitivity check. To inspect a new run independently, redirect `node --experimental-strip-types web/tests/workflow.mjs` to a new file in `.work`. The [browser checks](../web/tests/enhancements.mjs) exercise the same review controls and exports through the UI.
