# Can the agent predict a regression assertion before running a check?

This is a second prospective experiment. The first [107 issues](repository-trial-plan.md) are now development data. The new planner was informed by their failure modes. Do not replace first-run scores or present new runs on those issues as validation.

## Selection

Use two independent draws. Both use the same exclusive cutoff as the first trial. Keep all selected reports, including inaccessible APIs, truncated indexes, worker failures, limited budgets, stops and disagreements. No replacements. These are deterministic, example-enriched samples of resolved issues. They cannot estimate ordinary queue coverage.

- **D** requires a linked behavior fix, a Python regression assertion and an example of package usage from the reporter. An independent curator selected 22 of 36 target reports from 11 projects outside the original comparison. [Selection plan](../benchmarks/followup/sampling/protocol.md)
- **E** further requires a specific desired outcome in the report. A separately sealed curator plan chose 16 projects, up to three per project. Reusing repositories is allowed. Any earlier selected issue identity or report fingerprint is excluded. The curator must assess the expectation from the issue before opening fix evidence. Record the final shortfall. Public issue text may have been edited. We cannot reconstruct every historical edit.

Each curator uses merged PRs in descending merge time, up to 100 per project, with explicit closing references. Keep the two groups separate. Compare arms within the same group, never compare percentages across selection methods as though they were randomized treatments.

## Arms

Use each issue's title, body and the first parent of the linked merge. Keep post-change source, changed locations, labels, comments and other cases out of the planner. No target code runs in planning. Use the first terminal proposal or stop. Seal every prediction before review and measurement. The application cannot access the issue tracker on its own.

| Arm | Planner and tools |
| --- | --- |
| Still Broken v2 | Structured observations, report-specific expectation checks and local model. Can bypass generation for an explicit assertion and stop after two consecutive invalid actions. |
| v1 | Original frozen workbench, with the original one-call grammar, agent and prompt. |
| Rules v2 | Same v2 extraction, static binding and expectation rules without a generative model. |
| mini-SWE-agent | DefaultAgent with the v2 index, prompt, validated tools and numbered examples. |
| Aider | AskCoder with the same v2 inputs, tools and local model transport, retaining its own prompt assembly. |

All generation uses the same pinned Qwen3 4B 4-bit model, warmed once, four 384-token completions at most, 12,288 input tokens per turn, greedy decoding and a 90-second budget as in the [original design](repository-trial-plan.md). Rotate arm order. The framework bridges are [restricted to read-only tool use](agent-adapters.md). They receive v2 examples and can use their full turn budget. This tests proposal selection, including a matched comparison that shares the product's new tools with the two frameworks. It does not compare patch generation, autonomous shell use or general coding skill. Models may have encountered public reports in training.

Do not tune software from either sample before both sets of predictions are frozen. Use the same planner revision for both samples. If interrupted, resume missing records with identical code and inputs. No host execution of issue text. Run strict checkout mode only, without synthetic version files.

## Primary and secondary outcomes

The primary metric in **each** new group is the count of **pre-stated, relevant tests that fail before and pass after the merge**. A reviewer must be able to support the chosen operation *and* its exact expected value or exception from the report. Use two independent AI reviewers. Both must answer yes on both questions. Freeze the labels before replay. An absent expectation cannot count. This is stricter than the original comparison's main criterion.

Each execution uses the same operation twice per revision in new isolated macOS workers. On stable observations with a predicted expectation, actually replay the generated unittest once on each side. Require agreement with typed observations and a failure on the original snapshot followed by a pass on the new one. Treat a failure during preparation of a composed expression as inconclusive. Reject inconsistent or unavailable measurements. A newly introduced assertion can only count if it was proposed before measurement.

Report three secondary measures separately. First, how many directly relevant operations with supported or absent expectations caused a stable difference? Second, do two new independent AI reviewers see the reported symptom in the initial outcome? Third, does a further blinded reading of the upstream regression cover the very same input and expectation? Randomize reviewer identifiers, hide arm information, deduplicate equivalent checks and blind the first two reviewer pairs to later outcomes and fixes. Reviewer votes are fallible. None are developer feedback.

As in the original experiment, a secondary characterization may use the later output to create a new test after measurements. Keep that count separate and exclude it from the primary metric. Report per-arm counts, paired wins, ties and losses, planner latency, token usage and failures. Use descriptive results only. Small quotas, shared repositories, edited reports, limited runtime support and unknown training overlap preclude broad performance claims.
