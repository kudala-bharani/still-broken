# How much of a GitHub issue can Still Broken? check?

**Use it when a report contains a small, observable Python example.** Markdown rendering and date parsing are the strongest cases so far. On the fifth trial, a check fit 17 of 120 Python-Markdown issues and 25 of 120 python-dateutil issues. The same reader covered only 5 of 197 Click reports. Treat a general issue queue as a source of questions for a maintainer. The tool cannot safely automate that queue.

[Run an example](example-replay.md) · [Inspect the fifth trial](../benchmarks/coverage-replication-card.json) · [Inspect the follow-ups](../benchmarks/coverage-followups-card.json) · [Verify locally](reproducing.md#inspect-example-coverage)

## What went wrong with the original 240

The [recommendation recheck](recommendations.md) asked whether ten known regressions could justify an upgrade. The editor stopped an erroneous recommendation on [Fiona #414](https://github.com/Toblerity/Fiona/issues/414). It offered no upgrades across 240 reports. That result left the practical question unanswered. Could it test the issue in front of the user?

I re-read the same title and body snapshots, verified all 240 fingerprints and [classified the main obstacle](coverage-audit.md). The catalog contained no complete match. Adjusting ranker confidence could only change which of those ten tests appeared.

| Main obstacle | Reports | Product response |
| --- | ---: | --- |
| No concrete runtime discrepancy | 104 | Leave documentation, proposals and maintenance work to a reviewer. |
| A different check looked feasible | 88 | Extract the inputs into a bounded library call. There were 45 kinds of behavior across 32 Click, 29 pydash and 27 jsonpath-ng reports. |
| External context or environment needed | 37 | Ask for a smaller example or find relevant upstream tests. |
| Missing inputs | 8 | Ask a focused question. Seven involved other behavior, one a plausible catalog case. |
| Withheld | 3 | Keep them in the count and skip technical diagnosis. |

I kept the curated decision policy and added [Example replay](example-replay.md) alongside it. Each package adapter turns supported literals or descriptions into a structured operation. The UI shows the exact evidence and limits. The runner accepts a fixed data schema, rechecks the chosen candidate and calls the library in fresh processes. It never runs Python supplied in an issue. A saved receipt can become a [repeatable check in CI](example-replay.md#use-a-behavior-check-in-ci).

**Development result.** Across five passes the numbers of matching checks on the original 240 were 57, 67, 69, 79 and 79. In the fifth, 81 first examples were proposed, both reviewers accepted 80, and one accepted example lacked two reliable measurements. Of the 79 runnable matches, 77 came from the initial 88 and two from outside that group. The symptom appeared in 76 cases, including 31 on a release the reviewers agreed the reporter named. Forty-six had multiple outcomes after disregarding JSONPath formatting alone. Variation, symptom reproduction and release advice answer different questions.

| Original group | Matched | Symptom seen |
| --- | ---: | ---: |
| Recent upstream | 42 / 90 | 41 |
| Topic search | 23 / 60 | 23 |
| Field test | 5 / 50 | 4 |
| Downstream | 9 / 40 | 8 |

These reports influenced the software. **79/240 is a development result.** The differences across the four groups also show how much the choice of queue matters.

## First encounters with unseen issues

All samples use real public GitHub issue titles and bodies. The cutoff was December 28, 2026 at 22:10:51 UTC. Both open and closed reports qualified. Pull requests, prior identities and repeated normalized text were excluded. The earlier queues were depleted by repeated sampling, including the eligible upstream pydash and jsonpath-ng issues. Several follow-ups therefore test older reports. A previously unseen issue can predate the available wheels.

**Proposed** counts the first example supplied by the reader, even if it was wrong. **Matched** requires two agreeing fit grades and stable observations on at least two releases. **Seen** requires both reviewers to identify the reported discrepancy on at least one common measured release. **Named** further requires that release to be the agreed affected version. Withheld reports, unavailable releases, abstentions, disagreements and incorrect proposals stay in the issue denominator. The original curated tests matched zero in every group below. No example comparison authorizes an upgrade.

| Trial and first-pass group | Created | Issues | Proposed | Matched | Match rate | Seen | Named |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [1 · Initial upstream](coverage-plan.md) | 2016–25 | 138 | 6 | 5 | 3.6% | 4 | 0 |
| [2 · Upstream mix](coverage-followup-plan.md) | 2014–24 | 122 | 5 | 2 | 1.6% | 1 | 0 |
| 2 · Example-enriched search | 2014–26 | 112 | 12 | 9 | 8.0% | 7 | 4 |
| [3 · Click](coverage-expansion-plan.md) | 2014–23 | 150 | 4 | 3 | 2.0% | 3 | 1 |
| 3 · Python-Markdown | 2024–26 | 120 | 40 | 27 | 22.5% | 26 | 7 |
| [4 · Click](coverage-transfer-plan.md) | 2014–23 | 150 | 5 | 3 | 2.0% | 3 | 2 |
| 4 · Python-Markdown | 2022–24 | 120 | 28 | 15 | 12.5% | 12 | 0 |
| 4 · python-dateutil | 2023–26 | 120 | 29 | 15 | 12.5% | 15 | 7 |
| [5 · Click](coverage-replication-plan.md) | 2014–23 | 197 | 8 | 5 | 2.5% | 5 | 1 |
| 5 · Python-Markdown | 2020–22 | 120 | 46 | 17 | 14.2% | 7 | 0 |
| 5 · python-dateutil | 2021–23 | 120 | 38 | 25 | 20.8% | 25 | 8 |
| [Other projects · import search](coverage-consumers-plan.md) | 2026 | 24 | 8 | 3 | 12.5% | 3 | 0 |
| [Click · search follow-up](coverage-routing-plan.md) | 2014–22 | 181 | 10 | 7 | 3.9% | 6 | 1 |
| [Markdown · extended archive](coverage-history-plan.md) | 2019–20 | 120 | 36 | 21 | 17.5% | 17 | 1 |

The [deduplication check](../benchmarks/coverage_more.py) counts **2,034 distinct issue identities and 2,034 distinct normalized text digests**. This includes 240 development reports and 1,794 further issues, each listed once at first encounter. Later reuse of an earlier group for development, retrospective grading or a different interpreter adds no new issues. These readers, selection rules and time periods differ. A pooled success percentage would obscure the differences.

### What improved and what regressed

The target was a ten percentage point coverage increase over the curated checks on each new library queue. It was a practical target. The first two trials missed it, even on the example-enriched sample. Adding more Click declarations and observers never reached it on a fresh Click sample. Markdown and dateutil exceeded it on every fresh upstream queue tested. The search for recent downstream imports was a separate check with small, uneven groups.

In trial four, the Markdown reader **lost two matches** compared with its predecessor on the same reports, from 17 to 15. The next revision recovered [#1378](https://github.com/Python-Markdown/markdown/issues/1378) and [#1316](https://github.com/Python-Markdown/markdown/issues/1316) on reuse. In the dateutil sample, two reviewers endorsed 16 checks, but the harness failed on all nine releases for [#1684](https://github.com/dateutil/dateutil/issues/1684). It counted as a miss. The next revision could measure it on all nine.

For the fifth trial, the old and revised readers used the same 437 inputs. Each column below keeps the original denominator.

| Sample | Previous reader | Revised reader | Gains / losses | Matches per proposed example | Agreed symptom on named release |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Click example](https://github.com/pallets/click/issues/415) | 5 / 197 | 5 / 197 | 0 / 0 | 5 / 8 | 1 |
| [Markdown example](https://github.com/Python-Markdown/markdown/issues/1119) | 15 / 120 | 17 / 120 | 2 / 0 | 17 / 46 | 0 |
| [dateutil example](https://github.com/dateutil/dateutil/issues/1155) | 21 / 120 | 25 / 120 | 4 / 0 | 25 / 38 | 8 |

**All 1,302 example-release measurements completed.** Execution success alone would be highly misleading. Among 92 proposed checks, 20 covered a different behavior, 18 covered only part, three were illustrations, and reviewers disagreed on four. The remaining 47 matched, and 37 showed a shared symptom. Many needed manual scrutiny. These judgments evaluate the first check on the unedited issue, before a maintainer reviews it.

## Which issues were actually recent?

Of 1,794 new inputs, 112 were created in 2026. A [post hoc calendar breakdown](../benchmarks/coverage-2026-card.json) keeps each first-pass reader. It excludes 123 other 2026 issues in the original development set. The first three rows below are subsets of earlier trials. The last is the separate 2026 import sample.

| 2026 subset | Issues | Proposed | Matched | Seen | Named |
| --- | ---: | ---: | ---: | ---: | ---: |
| Trial 2, example-enriched | 13 | 1 | 1 | 1 | 0 |
| Trial 3, Python-Markdown | 47 | 15 | 12 | 12 | 5 |
| Trial 4, python-dateutil | 28 | 6 | 4 | 4 | 3 |
| Separate downstream search | 24 | 8 | 3 | 3 | 0 |

The [import search](coverage-consumers-plan.md) sought 25 reports per library, capped at two per project for each search. Only 24 of 125 slots filled across 22 repositories before exhaustion or the search limit. It found two Click issues, no jsonpath-ng issues, one pydash issue, one Markdown issue and 20 dateutil issues. An import could be incidental. The three accepted examples showed the symptom on every tested release. Two are from apparent repository copies or practice exercises. The clearest application case is [OpenVoiceOS #477](https://github.com/OpenVoiceOS/ovos-utils/issues/477), where a date string intended as day first was parsed month first. No upgrade follows from that observation.

A verification discrepancy in this companion study was repaired after measurement. The source file used `null` for ordinary screening results and the runner used `false`. The verifier restores that distinction for hashing and accepts the same release suffixes used during collection. The [original collector](../benchmarks/archive/coverage-consumers/benchmarks/coverage_consumers.py), packet hashes, observations, grades and scores are preserved.

## What the upstream tests say

For a check independent of our fit labels, I [looked for explicit links to merged regression tests](coverage-upstream-plan.md) for **all 21 proposals** among the first Markdown and dateutil queues filed in 2026. These were the first 15 and six proposals in the two relevant calendar subsets above. I kept the unsuccessful cases. This is a retrospective comparison. It adds no new issues and changes no scores.

I searched by reference and inspected 97 merged Python-Markdown and 48 merged dateutil requests through the cutoff. I checked titles and bodies and looked at changes in test and change-log files. I also checked the available source for four missing text patches in dateutil. A binary fixture was outside the text comparison. Eleven issues linked to Markdown changes with related test work. Six used different inputs, including one with a trailing newline difference. Four other Markdown issues and all six dateutil issues lacked a qualifying explicit link in this search. These gaps do not show that the symptoms were invalid.

In the remaining **five cases** the merged test used the identical Markdown text and settings. A [static reader](../benchmarks/coverage_upstream.py) extracted the literal HTML expectation from each test without running any upstream source. It checked the original issue, test file, structured check and observation fingerprints, then compared the original reader's 16 results against the merged HTML assertion. A package exception counts as different. All 80 first-pass release observations also reproduced on a live read from GitHub.

| Issue | Upstream source | Expected HTML | Different | Specific symptom |
| --- | --- | ---: | ---: | ---: |
| [#1712](https://github.com/Python-Markdown/markdown/issues/1712) | [PR #1714](https://github.com/Python-Markdown/markdown/pull/1714) · [assertion](https://github.com/Python-Markdown/markdown/blob/2c96e36ba4750cf18583d62e2fcecff49e077419/tests/test_syntax/extensions/test_toc.py#L1618-L1631) | 15 | 1 | 1 |
| [#1694](https://github.com/Python-Markdown/markdown/issues/1694) | [PR #1696](https://github.com/Python-Markdown/markdown/pull/1696) · [assertion](https://github.com/Python-Markdown/markdown/blob/6f69248cc23651727b168b62bf0f12fd0bf2b8a0/tests/test_syntax/inline/test_emphasis.py#L921-L924) | 2 | 14 | 3 |
| [#1668](https://github.com/Python-Markdown/markdown/issues/1668) | [PR #1669](https://github.com/Python-Markdown/markdown/pull/1669) · [assertion](https://github.com/Python-Markdown/markdown/blob/59f6dbc53bf4688c66ca832abb66c6a424f0626f/tests/test_syntax/inline/test_code.py#L86-L89) | 13 | 3 | 3 |
| [#1657](https://github.com/Python-Markdown/markdown/issues/1657) | [PR #1659](https://github.com/Python-Markdown/markdown/pull/1659) · [assertion](https://github.com/Python-Markdown/markdown/blob/90cdcf5f5388ceb1d58c5e22dd81cab93983d938/tests/test_syntax/inline/test_emphasis.py#L410-L413) | 15 | 1 | 1 |
| [#1647](https://github.com/Python-Markdown/markdown/issues/1647) | [PR #1649](https://github.com/Python-Markdown/markdown/pull/1649) · [assertion](https://github.com/Python-Markdown/markdown/blob/7a29324e03725fe279790c2f59d13ebda0eecbe1/tests/test_syntax/inline/test_raw_html.py#L46-L49) | 5 | 11 | 1 |

Every one of the five checks could distinguish a release that met the HTML assertion from one that violated it. Of the 80 readings, 50 matched the expected HTML and 30 differed. All nine symptom readings marked by both reviewers were among those 30. Three issues had exactly the same failing and symptom sets. On #1647 and #1694, another 21 older outputs differed without showing the specific complaint. Treating any difference as that bug would overstate the result. This comparison covers the returned HTML only. For #1712 the upstream test also checks table-of-contents metadata, which the first proposal did not observe.

I also tested the file a maintainer can keep. I re-imported these five public issues in the browser, verified each snapshot, ran the current reader and selected the output of 3.11.4. In all five cases its digest matched the literal upstream expectation. The [downloaded Python tests](example-replay.md#keep-a-regression-test-in-your-own-project) ran against the same 16 wheels per file. All 80 outcomes agreed with the audit. There were 50 passes, 29 assertion failures and one `TypeError`. This [independent execution](reproducing.md#inspect-example-coverage) checks the export on five known cases and adds no new coverage.

Open **Benchmarks → Example coverage → Merged tests for 2026 issues** to see the [stored results](../benchmarks/coverage-upstream.json), select any of the five issues or [compare any expected HTML locally](example-replay.md#check-an-upstream-expectation). The exact tests corroborate five narrow behaviors. They cannot estimate how many issues were missed or how much time maintainers save.

## What the archive changed

A matching test can miss a past failure if the affected version is absent. None of the six agreed affected versions in the fifth Markdown sample were among the default 16. I added ten optional [historical wheels](../stillbroken/lab/markdown-archive.lock.json). Both sets were measured on CPython 3.11.18, with a single pair of symptom judgments for the shared versions. The default comparison remains unchanged.

| Markdown comparison | Matched | Seen on a default release | Seen including the archive | Seen on agreed affected version |
| --- | ---: | ---: | ---: | ---: |
| All previously matched cases from trial 5 | 17 / 17 | 7 | 13 | 0 → 5 |
| Next 120 unseen issues | 21 / 120 | 10 | 17 | 0 → 1 |

All 17 shared readout hashes agreed with the earlier Python 3.12.14 measurement. Reviewers kept the old fit grades, agreed on the fit category of all 36 fresh proposals, and independently gave identical symptom lists for the 38 accepted checks. Every proposed release run succeeded, including 442 observations in the first row and 936 in the second. The new comparison added no new matches or upgrade actions. In the fresh group, only one of six agreed affected releases was available. All seven extra symptoms needed Markdown 3.2.2. Five historical wheels require Python 3.11 here. [Repeat #979 and save a receipt](example-replay.md#when-an-older-report-looks-fine).

## When Click cannot run the report

An independent opportunity review on the fifth Click sample identified 50 potentially testable issues. The app matched four of those and one outside the group. Of the remaining issues, 102 described other work, 36 required integration, eight lacked inputs and one was withheld. Closures, command registration, terminal state and callback behavior often depend on the surrounding application. The app cannot infer those safely from the name of a command.

I trained a [local logistic model](test-search.md#choosing-a-click-test-to-read) on 418 graded report and function pairs from 188 earlier Click reports. It can highlight a single leading test or abstain. The [fresh comparison](../benchmarks/coverage-routing.json) collected 181 of the planned 198 Click issues after earlier queues were exhausted. Two were withheld. Eleven had at least one proposal. Seven checks matched and six symptoms appeared. The remaining **168** were eligible for a search comparison.

| First result | Offered | Both reviewers found useful | Direct matches included | Useful among offered | Both judged unrelated |
| --- | ---: | ---: | ---: | ---: | ---: |
| Keyword | 166 | 59 | 14 | 35.5% | 101 |
| Semantic | 168 | 35 | 8 | 20.8% | 128 |
| Hybrid | 166 | 58 | 12 | 34.9% | 102 |
| All three agree | 16 | 11 | 4 | 68.8% | 4 |
| Model highlight | 76 | 47 | 13 | 61.8% | 24 |

Thirty-four of the 47 useful highlights offered a reusable setup without directly checking the report. The model kept 41 useful defaults, found six additional leads and passed over 18 useful defaults. Keyword stays available first. Unanimity was more selective but returned only 16 leads. See [#1064](https://github.com/pallets/click/issues/1064) for a direct hit and [#1823](https://github.com/pallets/click/issues/1823) for a rejected lead. **A reading suggestion adds zero runnable checks.**

## How to audit these results

- Open **Benchmarks → Example coverage**. Filter to disagreements, reported-version cases or symptoms. Import an issue to compare its current title and body with the stored fingerprint. Import and execution are separate choices.
- [Verify the records](reproducing.md#inspect-example-coverage) offline, including code digests, sample exclusions, predictions, grades, paired changes, model weights and derived summaries. Optional public replays check the current issue before measuring anything. A changed or unavailable issue can block a fresh replay. Raw issue queues are excluded from the distribution.
- Read the [grading criteria](coverage-review.md). Pairs of AI reviewers saw the same untrusted text and operation before seeing measured values. The symptom pass used the actual observations. The same model family can make correlated mistakes. These are provisional judgments. No maintainer has validated these labels or measured time saved, adoption, bug closure or upgrade precision.
- The sequence is recorded locally. File hashes detect drift but cannot independently attest timing. The selected queues are neither random nor representative of all GitHub. A test suite released after a report can contain the eventual fix. The separate [file-location studies](test-search.md) use earlier snapshots and a different outcome.

The practical boundary is a report with a self-contained input and an observable output. For a missing environment, a difficult-to-isolate callback or a disputed proposal, start with the source and ask for the smallest example that reproduces the complaint.
