# How often does a linked fix give us a testable report?

The other prediction studies deliberately looked for an example and an expected
transformation in the issue. That design cannot tell us how often a developer
would find them in a broader mix of solved issues.

Group M starts with the ranked closed-issue histories used in the issue-first
study. Select a separate set of linked issues, requiring a confirmed fix touching
Python behavior and an upstream regression assertion. Select without requiring
a code block, a complete example, a requested result, a particular API or an
installable library. The design can include prose, stateful programs and cases
outside the runner's grammar. Report all shortfalls, failures and abstentions.
One issue per project, at most 32. Exclude already tested issues and fixes.
The sampling commitment and identical report and fix checks are pinned in
[the runner](../benchmarks/grounding/general_trial.py).

The sampler uses completed historical windows from K, including candidates
that did not meet K's report requirements. Keep K's exclusive cutoff of
2026-12-29 01:36:27 UTC and its single nominated pull request per issue.
Exclude earlier tested issues, their fixes and identifiable duplicates.
Reusing projects and historical windows limits independence.

Rank numeric repository IDs and their issue and pull request IDs by SHA-256
with separate group-specific prefixes. Take each project's first candidate
in order, then the second, and so on. Commit at most 192 positions before
looking up the issues. Admit the first 32 eligible cases at most, including
only one per repository ID. Stop at the target, the end of the prefix, a
service stop or the 640-request budget, whichever comes first. Report the
shortfall and keep access gaps separate from exclusions.

Check closing intent, a relevant change to the Python implementation and a
corresponding regression assertion or fixture change. Verify cited changes
against the actual first parent and merged revision and check each admission
again. This is a static upstream check. No upstream test result is assumed.
Keep private reports, patches and individual sampling decisions out of the
portable results. No selected case is replaced after seeing predictions.

Use the same application as in [the editor comparison](app-trial-plan.md).
Run v4, the local application and the application without a model independently,
rotating order by issue. Freeze the method before exposing issues to the planner
developer. Each gets the same first parent, report, deadline of 90 seconds and
budget of four local calls. No execution feedback. Seal the proposals and both
independent AI reviews before retrieving comparison checkouts. Count a success
only if both reviewers accepted the operation and expected behavior, the two
observations on each side were consistent, and the standalone test failed on the
first parent and passed on the merge. Keep narrow checks separate.

This is a diagnostic of selected projects with solved issues and regression
tests. Repository weighting, incomplete linkage and the upstream filter limit
transfer. This sample cannot measure the frequency of testable issues across
all of GitHub. Do not pool it with the transformation studies.
