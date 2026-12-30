# Do merged changes provide independent evidence?

This is a retrospective source audit. The graders and scores are already known. A merged assertion provides evidence independent of our reviewers' interpretation, even though reviewers could already know public reports. No change to the reader or the recorded grades follows from this audit.

## Fixed population

Take all 21 first example proposals among the 2026 upstream reports in the first Python-Markdown and dateutil evaluations. Those queues contained 47 and 28 2026 issues respectively. Use the first-pass reports from [the third trial](../benchmarks/coverage-expansion.json), SHA-256 `598b470c8520ea4ce2411106e5510593ac2f80a85e9bab6089527f702e9577d5` and [the fourth](../benchmarks/coverage-transfer.json), `e1f7eef4fefe21d2468c77c7faa88c0c6fa84b6c92a0b27e9c8ee80be3e5cd51`. Include all first examples regardless of reviewer agreement, observed symptom, failure to measure or lack of any change between releases.

## Source and decision rule

Search public, merged pull requests in the same repository. Look for a literal issue reference (`#N` or an issue URL) in the title, body or changed lines of a test or change log. Search by reference as well as reviewing merged requests from 2026, stopping at the study cutoff of 2026-12-28 22:10:51 UTC. A comment, a similar title, a merge after the cutoff or a reference to another project cannot establish a fix. Verify a candidate's merge status before crediting it. Read diffs only as data. Do not run upstream patches, commands or issue code. Store links, hashes and judgments without distributing the source corpus.

Record absence of evidence separately from disagreement. Require an explicit link to a fix plus an added or updated regression assertion that checks the issue. For the strongest comparison, require a test with the same essential operation, literal input, settings and directly comparable output as the app's unedited first proposal. Compare the assertion to measured values. Record separately whether a measured release satisfies it, whether another violates it, and whether the transition coincides with the originally graded symptom. Count a different input that exercises a related mechanism only as context. Keep rejected proposals and all missing tests in the denominator. A supporting assertion cannot establish that a release is appropriate to install.
