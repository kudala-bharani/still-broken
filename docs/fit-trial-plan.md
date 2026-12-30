# Can an issue with a concrete example become a regression test?

This is the pre-prediction protocol for cohort F. The question is whether a small, self-contained input and an explicit desired result in a library issue are enough for the current planner to propose a useful test. A researcher selected the cases independently of the planner. Freeze this document, the sampling hashes, all planner sources and the indexed source snapshots before starting the run.

## Inputs and exclusions

Use all 32 reports selected under the [sampling protocol](../benchmarks/followup/precise/protocol.md). An independent AI curator screened recently merged pull requests in the fixed candidate order, at most 100 per project and two included reports per project. The curator read the report before checking the implementation and regression evidence. No project overlap with A through E is allowed. Verify earlier issue identities and normalized content hashes as well. The reports are new to this evaluation. Their authors may have edited them and the model may have encountered them in training.

These are solved cases with short inputs, visible expectations, a linked merge and an upstream Python regression. This sampling method cannot estimate coverage of an incoming issue queue. The original studies and the D/E development examples remain separate. Do not pool their success rates, replace a case, retry an unfavorable answer or select a later proposal.

## Five paired runs per issue

Give each arm the same title, body and bounded Python index of the first parent of a merge. No comments, history, labels, later source, private reference coordinates or worker results enter planning. No project or issue code runs during planning. Rotate order for each successive issue.

| Arm | Available tools |
| --- | --- |
| Still Broken v3 | Current report parser, project index, evidence checks, local planning loop and conservative fallback. A single explicit assertion or a uniquely marked failing one can skip generation. |
| Still Broken v2 | The [unchanged planner from D and E](observation-trial-plan.md) with the same model. |
| Rules v3 | All current extraction and evidence rules with model selection disabled. |
| mini-SWE-agent | DefaultAgent using the current validated examples and read-only tools. |
| Aider | AskCoder using the same validated examples and tools through its own prompt assembly. |

Use the pinned 4-bit Qwen3 4B model, warmed once. Use greedy generation, at most four calls, 384 generated tokens and 12,288 input tokens per turn. The planning budget is 90 seconds. Both [framework adapters](agent-adapters.md) use the same local transport. The product can abstain early. An arm with no proposal receives no credit. Measure planner time, steps, input and output tokens, failures and local API fees. Compare the selection and stopping policies only. These restricted framework configurations do not measure general coding ability.

Resume only missing records after an interruption, with the same version, machine configuration, input hashes and plan. Lock every decision before exposing the later revisions to the evaluation. Retain unsupported imports, partial indexes and worker errors in the denominator. Use the strict snapshot without generated version modules, injected dependencies or any editable install.

## Scoring

Retain the [D and E criterion](observation-trial-plan.md). The primary outcome per issue is a relevant **pre-stated test that fails before the merge and passes after it**. Two independent AI reviewers blind to arm and execution must both endorse the operation and its exact expected result from the report. Record these labels before measurement. Deduplicate equivalent checks and require the same ruling for each copy.

Run the operation twice in fresh macOS workers on each revision. Both observations on each side must agree. For a stable result and a stated expectation, actually execute the generated unittest separately on both snapshots. Require agreement with the observations and a failure followed by a pass. Preparation failures are inconclusive. A new test derived later from the merged output can count only as a separate characterization.

Record secondary outcomes separately. These include stable relevant differences, two independent blind AI reviews of whether the initial observation shows the symptom, and a separate comparison with the upstream regression's exact input and expectation. An operation can address the issue without duplicating the maintainer's test. Report per-arm counts and paired wins, ties and losses. These small clustered samples, automated votes and restricted runtimes support descriptive comparisons. No developer time savings or claims of superiority follow from this study.
