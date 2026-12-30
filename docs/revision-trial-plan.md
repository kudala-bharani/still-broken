# From a selected call to the reported result

The first application reader, `repo-v9-review.1`, verified no tests in K (24 issues), L (8) or M (one). It even dropped a correct result on K14. Those first attempts remain visible. We used them to develop a revision, `repo-v10`. This plan distinguishes the four comparisons below.

| Group | Role | Sampling commitment |
| --- | --- | --- |
| K and L | Development reruns on every previously admitted case. No new selection. | [K](transfer-trial-plan.md) and [L](profile-trial-plan.md) |
| M | Repeat the incomplete one-case search for parity. It cannot estimate rates. | [M](general-trial-plan.md) |
| N | Additional comparison on the same broader issues. Collection was in progress when the revision was specified. The reader was developed using only aggregate counts from N. The issue texts, chosen cases and results were still unknown to the developer. Preserve the first three-arm result independently. | [N](broader-replication.md) |
| O | First prospective test of the revision on different projects. Freeze this reader and the sample design before opening candidate pull requests or issues. | [O protocol](../benchmarks/grounding/selection/O/protocol.md) |

## Why the new reader might help

An agent may pick a parser but miss the field a reporter asserts on the next line. Or it may present a call to a constructor when the reported error happens in a method. The new reader checks the data flow in a restricted syntax worker. It can recover a cited field, an explicitly guarded method and contrasting transcripts. It also checks for a Boolean described as the current bug. A named exception on a direct function can be tested even if a successful return is a complex object. In that case a built-in identity check records only whether a value came back. Any normal return fails the exception test. Setup failures are still inconclusive.

The local model can link an input to a table of returned names if the return annotation supplies the type. Two separate readings must endorse the same order. The earlier planner's calls count toward the total. No new tools or extra attempts are allowed. The report and the earlier source remain the only evidence available to the planner. No repository names, benchmark IDs or observed outcomes direct its decisions.

## Procedure

1. Stage each earlier snapshot with the same archive and indexing limits. Keep every report and all source failures. Reuse exact local archive bytes where possible. Do not pass the merge, upstream tests added by the fix, execution results or prior judgments to the reader.
2. Run the [four-arm comparison](../benchmarks/grounding/revision_trial.py) on each report. The arms are the original v4, the revised reader, the previous application reader and the revised reader without a model. Rotate the starting arm by report. Recompute all four arms. Keep the same on-device model, up to four calls and the original 90-second limit per arm. There is no outcome feedback or retry for a bad draft.
3. Merge identical proposed checks for the same report into one review item. Where an identical packet was already judged, reuse its two judgments. For new items use two AI reviewers with separate contexts. Give them just the report and the proposed check. They judge the input and result separately. A missing result stays open.
4. After decisions and reviews are sealed, stage both revisions for execution. Repeat each operation twice per revision. Run the generated unittest in a separate worker on each side when the results allow. Retain all failures, setup problems, uncertainties and abstentions.
5. Require both reviewers to approve the operation and expected result, stable mismatch before the fix and a match after it, plus the actual test failing before and passing after. Keep the [original scoring rules](../benchmarks/grounding/outcomes.py). Distinguish exact values for the selected operation from limited checks. Describe fields, output and other narrow assertions explicitly, even if a field's exact value counts as a value in the original scoring code. Assisted experiments stay separate.
6. Check identities, digests, stage order and paired results, including declines. Report successes for each arm, model-only gains and losses, and project counts. Keep studies separate. The project mix, repeated repositories and sample sizes do not support a single deployment rate.

## Prospective project search

A curator nominated 1,000 distributions by name and public rank in the intended application areas. Package metadata and a pure Python wheel profile yielded 205 candidates. Removing previous projects, duplicates and empty histories left 172 projects with 14,875 nominal merged pull request positions. The target is the first 20 qualifying issue and fix pairs, up to two per project. Leave the sample short if the roster ends. A report needs a specific failing operation, literal input and an exact requirement. Confirm a corresponding implementation change and upstream test independently. The detailed cutoff, order, exclusions, screening and limits are in the protocol.

The GitHub and package metadata are public. The app uses an on-device model. The study files and source checkouts stay local. The two AI reviewers read separate copies of a blinded review packet. A package's current dependency declarations are an imperfect proxy for whether a historical source tree can be imported in isolation. This search cannot estimate the fraction of ordinary GitHub reports a developer could use.
