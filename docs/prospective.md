# Can the test answer the actual question?

## Plan before running any new predictions

A report can name the right API and ask about the wrong property. For example, a sample can have the right length and be badly biased. The first three studies, the earlier Click audit and every example in the product count as development material for this experiment.

**Hypothesis.** Checking the requested property and the literal inputs will cut the number of irrelevant proposals compared with Evidence check, without losing more than two exact plans. A secondary question is how much a learned comparison of similar complaints adds to the explicit checks.

Two other AI agents prepared the new reports independently of the planner work. They received the supported test contracts and no model predictions. The challenge writer had no access to older evaluations or routing code. The agent sampling GitHub needed a list of previously used issue IDs. Agents share a model family. Neither set is independently adjudicated by humans. Their files were held out from the developer agent until the candidate and scoring rules were frozen locally. The hashes record the versions we used. They do not constitute a public timestamp or access control.

## Five runs on the same inputs

1. Keyword rules
2. Local classifier
3. Evidence check
4. Claim check with its learned comparison switched off, for attribution only
5. Claim check, the candidate for review

No configured model, network inference, on-device language model, retuning on the new reports, label edits or retrying failures. A timeout or invalid proposal counts as a miss. Preserve discrepancies, including labels the reviewer might contest. Report each study separately. Never estimate maintainer time saved from these data.

### Challenge

Use all 90 generated reports. Each of ten test families has three actionable reports, two missing critical information and four outside its contract. Give planners the entire catalog and no package hint. Use one attempt per report.

- **Exact** requires the correct test ID, every input including defaults, and the reported package version. Count correct operation separately. Denominator 30.
- **False proposal** means selecting any test on the 60 reports requiring abstention. Report wrong inputs on actionable requests separately.
- **Precision** is exact plans divided by all proposals, including false proposals. An empty proposal set cannot qualify.
- **Status** scores ready, clarification and unsupported as distinct outcomes. Also show paired wins and losses on exact plans, and differences in false proposals.
- **Consequence** is a diagnostic replay of each distinct proposal through the same reviewed runner and advice policy. Use the recommended pinned releases plus any available reported version, three repeats and a Python 3.12 metadata target. Count upgrade advice following a non-exact plan. A plan mismatch flags an unsupported inference about this report. It does not establish that the library is broken. No proposed or labeled outcome substitutes for the measured result.

### Field sample

Use the 90 independently selected public issues, 30 from each of three repositories. Include both open and closed issues and exclude PRs and previously used issue IDs. Use the package known from the repository and the same normalized title and body for every route. Keep public issue URLs, input hashes, short original reasons, scope labels and operation decisions. Do not distribute copied issue bodies. Measure operation coverage and false proposals only. The labels do not specify exact inputs or a correct release. A small or empty positive class is a result about the sample, not evidence of accuracy on eligible reports.

### Decision

A change of review default requires **all** of these conditions on the challenge.

- At least 24 of 30 correct operations and at least 21 of 30 exact plans.
- At most 3 of 60 false proposals, the same 5% tolerance as the previous study.
- At most two fewer exact plans than Evidence check and strictly fewer false proposals.
- Precision at least as high as each of the three existing planners.

The field sample can veto a change if the candidate produces more false proposals than Evidence check or misses more than one additional eligible operation. If these criteria fail, retain the local classifier as the default and label the candidate experimental. Passing would only change which plan appears for review. Nothing in this experiment authorizes automatic execution, posting a reply or skipping review.

## Frozen input digests

These are SHA-256 over the original files as delivered by the authors, including whitespace. The public issue file is temporary.

| File | SHA-256 |
| --- | --- |
| Synthetic challenge | `3990f9151d33d871124a8a11359024d997e1e7f8601b4f447c34be5da4780d9c` |
| Public issues including text | `9273a85797c913da06abc0e7ab04ed74c7a2f0e4143523895c3ff1fa8638b8d3` |
