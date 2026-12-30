# Second evaluation of report examples

The [first frozen comparison](../benchmarks/coverage-holdout.json) found 57 executable examples on 240 development reports and five on 138 unseen issues. It did not meet the target on the unseen set. Classify those 138 as development material from this point onward. Preserve the original decisions, grades and code hashes. The poor transfer to earlier reports motivates broader parsing of older call conventions, explicit argument tables, help and group invocations, and rejection of proposals that only demonstrate a workaround. Keep the same original baseline and evidence requirement.

## New evidence

1. Use the 112-report reserve already frozen under the [initial plan](coverage-plan.md). This example-enriched cohort has a different sampling frame. Do not pool it with ordinary issues or claim that every match is a bug.
2. Collect a separate unfiltered follow-up among previously unseen upstream issues. Exclude every previously screened identity and known title/body digest, including the primary and reserve samples. For Click use the newest ten eligible issues from each calendar year 2014 through 2025 inclusive, both states. The 2026 Click queue has already been heavily sampled. For pydash and jsonpath-ng, take up to 60 remaining newest reports using the original cutoff and accept any shortfall. Allow no topic, version or report-quality requirement. Include skipped reports in the denominator. These IDs can be old. The calendar slices reduce dependence on a single time period. They do not form a random sample. Prior screening can alter the remaining issue mix.
3. Keep the practical ten percentage point goal for new ordinary reports, regardless of the result in the enriched sample. Show each numerator, denominator, number of proposals, reviewer agreement, repeatability and confirmed symptoms. Do not present a rise on reused issues as new evidence. Preserve adverse outcomes.

## Integrity

Freeze both unopened samples, the source, blind opportunity labels and review method before scoring either. Re-run both older cohorts under the same code to check for losses. For an identical check on an identical report with identical measured outputs, carry forward its independent reviews unchanged. For new or altered checks use two new independent AI reviewers and the [same grade procedure](coverage-review.md). Keep the same blind review sequence. Only outcomes that both reviewers attribute to the report count as reproduced symptoms.

The first grading import encountered development build suffixes. The [format extension](../benchmarks/coverage-format.json) preserves both original reviewer files. It accepts version labels with prerelease, development or post-release suffixes and leaves the whole release string intact. It does not convert a development build to a stable pin or change an agreement. Record its hash with the later runs.
