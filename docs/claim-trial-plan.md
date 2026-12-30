# Does a second reading add supported assertions?

Use the v8 decisions already sealed for each cohort. The new reader tries to recover a single literal, display or exception in prose for the same proposed input. A local model classifies the quote, then checks the assertion with a different prompt without its previous reply. Both decisions must agree. Each uses at most 12 generated tokens from the existing budget. A separate setup check can remove proposals where a snippet changed the receiver or left an input undefined.

## What counts

The comparisons use the same [execution and review rules](grounding-plan.md), including the original four model turns and 90 seconds per arm. Compare v9 with v8, then with v9 without model calls. Generate the new arms independently in alternating order on the original report and first parent. Use archived v8 decisions, review identical proposals once and reuse their verified measurements. No retries after measurement, runtime examples in the prompt, extra dependencies, prepared metadata, alternate inputs, or alternate revisions. Count all selected issues. Treat a source-limit miss as a failure in all arms.

Only the [issue-first sample](transfer-trial-plan.md) and the [package sample](profile-trial-plan.md) are prospective. Keep them separate. Freeze this supplement before any primary predictions in either study. Blind all proposals together, deduplicate them and seal both AI reviewers’ votes before fetching comparison trees for execution. Identical proposals have identical decisions and measurements across arms. Original sample selection, primary results and earlier plans remain unchanged.

For G through J repeat the workflow on development data. The developer has seen outcomes and examples. These results measure recovery and regressions only. Reuse both prior votes for identical proposals. Obtain new independent issue-only decisions for any new proposals before running them. Report the number of expected and endorsed results, verified changes, narrower checks and full results, cost, paired wins and losses. Separately disclose any diagnostics using human-supplied claims or different environments.

## Controlled examples

The first 150 synthetic cases are development data for v9. An independent author created 80 additional reports, 40 with a requested result and 40 requiring abstention, without the planner, existing measurements or real reports. Pin both files before the developer opens either. The SHA-256 digest of the additional reports is `6ecd418107dad05e4066da99dc3b3df5ebbee98c1036b147d3db17cc2ae20839`. The digest of the labels is `6f957fd0a9dcf7fd7109c02a21fcbbe3f0888db914563ddff85679bea14f1421`. Keep the author’s labels unchanged even on disagreement.

Use the original synthetic module and expression and value scorer. Share each v8 trace with the additional reading and count its earlier turns against the same four-call ceiling. Compare correct answers, unanswered cases, incorrect answers, unsupported assertions and appropriate abstentions. Repeat with the model disabled. These controls test interpretation only. They cannot establish how often a regression test runs on GitHub code. The new study is supplemental and cannot alter the score of a registered primary comparison.
