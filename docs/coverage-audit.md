# Review of 240 earlier editor reports

This is a development audit of the existing 90 queue, 60 topic, 50 fieldtest and 40 downstream records. The groups retain their original benchmark order. Their differing collection methods make this a diagnosis of these reports only.

## Input verification

On 2026-12-28 between 22:11 and 22:14 UTC, I read only the requested IDs through the GitHub connector. Three public issue searches returned the 90 requested queue records after intersection with the benchmark IDs. Each search was restricted to one upstream repository and its inclusive earliest and latest queue creation timestamps, ordered newest first, with a 100-result cap. I read the other 150 directly by repository and issue number. No comments, linked material, or pull requests contributed evidence.

The title and body are verbatim, with null bodies represented by an empty string. Strip each part, omit empty parts, join with two newlines, encode in UTF-8 and compute SHA-256. Every record matched its benchmark digest and creation time. I removed retrieval pages and the early duplicate queue file after verification. The temporary source text was used only for development and review. The [sanitized audit](../benchmarks/coverage-audit.json) identifies the primary blocker for each report.

## Decision rule

I judged the reported operation, symptom and essential inputs against the original ten reviewed recipes. I did not run issue content, call the application or use its predictions. First exclude sensitive reports, then identify concrete runtime observations. Requests about documentation, static typing, product ideas and test maintenance without a reported runtime failure are non_behavior. A question accompanied by a concrete discrepancy can still describe a behavior.

For each remaining report I chose one primary blocker. For reports with multiple independent symptoms, I prioritized a directly measurable package observation over an unrelated integration failure. A usage claim, compatibility change or parser rejection can be measured even if the maintainers intended the observed behavior. An application symptom alone does not establish a library defect.

| Blocker | Reports | Meaning |
| --- | ---: | --- |
| non_behavior | 104 | Advice, enhancement, documentation, release, typing, coverage or maintenance without a primary runtime failure |
| environment_or_integration | 37 | Requires the downstream application, installation, external tools, OS-specific behavior, concurrency or timing |
| new_check_sufficient | 88 | The report identifies an operation, essential inputs and observable discrepancy that a different controlled check could test |
| different_behavior_incomplete | 7 | A distinct behavior lacks the exact triggering setup, expression or unambiguous comparison |
| existing_check_incomplete | 1 | The old symptom is plausible but the write to stderr and cause of the exit need confirmation |
| supported | 0 | The original check directly targets the reported symptom with enough evidence |
| out_of_scope | 3 | Screened out without technical diagnosis |

The 88 potential cases cover 45 families. Of these, 32 concern Click, 29 pydash and 27 jsonpath-ng. Their distribution is 45 in queue, 26 in topic, five in fieldtest and 12 in downstream. Counting by actual repository instead gives 74 upstream and 14 downstream cases. Five candidate titles bear rejection markers. A separate automation_reference marker records text mentions only. It cannot establish provenance or independent reproduction.

## Limits and examples

A candidate warrants test design, and may still need a new package version, a controlled fixture or a more specific expected value. Grouping two reports together does not imply one test handles both. Some fixtures require predefined, reviewed constants or callbacks. Never execute text from an issue. In particular, a regex case requires a fixed reviewed pattern, and an oversized chunk example requires a tiny finite collection and strict allocation bounds. Additional families mark secondary observations only and do not add to the counts.

Click issues 1951, 1976 and 1980 describe default conversion counts. Issues 2035 and 2081 use callable conversion. A counting fixture can separate these observations from parameter-source inspection. Click issue 2179 concerns separate stderr access while the original test measures the combined stream. JSONPath issues 89 and 93 involve integer indexing on mappings. Pydash issues 289 and 394 describe two different number-formatting errors. Each example refers to the public issue by number in its package repository.
