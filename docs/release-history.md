# Release coverage and recommendation quality

[Back to Still Broken?](../README.md) · [Reproduce the experiments](reproducing.md)

This earlier work compares published releases. The [repository study](test-drafting.md) instead starts with Python source from the development history of a project.

## How often does a GitHub issue match?

The first **240 real reports** exposed a product gap. The classifier could choose among only ten regression tests. None matched. An [audit](coverage-audit.md) found 88 plausible checks spread across 45 kinds of behavior. Another 104 reports asked about things like documentation or features, and 37 depended on a larger application or environment.

I built a second path. **Example replay** turns a small example in the report into a constrained library operation. The maintainer checks the inputs before running it. Back on the same 240 reports, 79 had a matching runnable check and 76 showed the symptom. Those reports guided development.

Here is the fifth trial on **437 previously unseen issues**, keeping open and closed reports, all topics and every miss. These archives cover 2014–2023.

| Library | Issues | First examples proposed | Matched | Symptom seen |
| --- | ---: | ---: | ---: | ---: |
| Click | 197 | 8 | 5 (2.5%) | 5 |
| Python-Markdown | 120 | 46 | 17 (14.2%) | 7 |
| python-dateutil | 120 | 38 | 25 (20.8%) | 25 |

Two AI reviewers had to agree that the first example checked the complaint before seeing outputs. A match also needed stable observations on two releases. To count a symptom, they had to see it on the same release. **45 of the 92 proposals missed that first bar.** The original tests matched zero in each row. No upgrade advice came from Example replay.

On another 120 unseen Markdown reports, 21 checks matched. Adding historical versions raised visible symptoms from **10 to 17** with the same inputs and reviewers. For a recent application example see [OpenVoiceOS #477](https://github.com/OpenVoiceOS/ovos-utils/issues/477). The 2026 import search found three matches in 24 issues, two from apparent practice or library copies.

**I checked the labels against upstream code.** Of 21 proposals from the original 2026 Markdown and dateutil subsets, five used exactly the same input and settings as merged Markdown assertions. All five distinguished passing from failing HTML on the tested releases. I downloaded the five tests through the app and reproduced all 80 comparisons. [Inspect the five assertions and the missing evidence](coverage-results.md#what-the-upstream-tests-say).

[All trials and their limitations](coverage-results.md) · [Review rubric](coverage-review.md) · [Run the checks](reproducing.md#inspect-example-coverage)

<details>
<summary>Inspect a replay and the report-level evidence</summary>

![An exact comparison of library behavior across releases.](images/example-replay.png)

![The coverage workbench separates proposals, matching checks, symptoms and upgrades.](images/coverage.png)

</details>

## When the model should wait

I compared five approaches on **90 synthetic reports**. Only 30 had a supported test. An exact plan had to match the operation, every input and the reported release. The other 60 needed clarification or were outside scope.

| Frozen planner | Exact / proposed | False proposals / 60 | Mismatched upgrades if every proposal ran |
| --- | ---: | ---: | ---: |
| Local classifier | 22 / 51 | 26 | 23 / 35 |
| Evidence check | 21 / 43 | 19 | 16 / 28 |
| Claim check without the second model | 23 / 29 | 6 | 6 / 20 |
| Claim check | **23 / 28** | **5** | **5 / 19** |

[Full results, including keyword rules](claim-check.md) · [Selection criteria](prospective.md) · [Report-level outcomes](../benchmarks/claim-results.json)

Claim check asks whether the proposed test measures the reported behavior. It avoided 14 false proposals compared with Evidence check. The additional rules accounted for 13, and a small model trained on 164 contrasting pairs accounted for one. I replayed all 52 distinct proposals across 266 release rows to see how errors affected the advice.

**I kept Claim check experimental.** It missed the minimum of 24 correct operations and the limit of three false proposals. The app keeps the original classifier as the default, shows disagreements and withholds release advice for disputed plans. I added checks for competing inputs, conflicting releases and incompatible literals after scoring.

## Six wrong recommendations

On 30 synthetic pairs, **six of 14** upgrades used a mismatched plan when every proposal was accepted. Four mistakes involved the failing release. Two came from tests that could never detect the reported difference. I added checks for which run produced the failure and which behavior the assertion measures.

On the same reports, the editor kept all eight correct suggestions, recovered one missing release and asked questions in the five other cases. That left **zero mismatches in nine recommendations**. Both sides passed in 19 of 30 pairs, up from 12. These are regression results.

I then tested the curated workflow on **240 new GitHub issues**. The old editor suggested upgrading Click for [Fiona #414](https://github.com/Toblerity/Fiona/issues/414), where a missing dataset caused the command to abort. The current editor asks about the missing records and offered no upgrades across the sample. Neither AI reviewer found a complete match for a curated test, so this sample cannot estimate recommendation precision or recall. Another 342 distinct issues tested failing-version identification only.

[Inspect the six decisions, first attempts and public results](recommendations.md) · [Original audit](workflow.md)

```sh
"$(sh './Launch Still Broken.command' --python)" -EsBS -m benchmarks.recheck --report
```

<details>
<summary>Inspect the six decisions and the earlier planner comparison</summary>

![A review of six mismatched upgrades shows five follow-up questions and a verified 8.2.0 to 8.2.1 comparison.](images/recheck.png)

![The synthetic challenge compares exact proposals, false proposals and mismatched upgrades with and without the second model.](images/claim.png)

</details>

## When no test fits

In an earlier sample of 90 recent public issues, AI reviewers found no matches for the original ten tests. For reports that need more context, search a pinned index of 1,302 test definitions, or start with your own Python checkout.

```sh
sh './Launch Still Broken.command' --project .
```

Replace `.` with a project folder. The launcher builds an in-memory index from test syntax without importing the checkout. The browser can see relative paths and identifiers. A search hit is a place to read.

I tested whether a future fix touched one of the first three files returned from an older checkout. Keyword search found a changed file for **40 of 49 Click issues**. With no tuning, the same method found one for **56 of 80 pytest issues**, compared with 35 for filename overlap and 51 for test names and paths. Hybrid found 58 at three, but keyword put the right file first more often, 48 to 41.

<details>
<summary>See the transfer study and the cost of extra suggestions</summary>

![A comparison of six search methods on pytest, using a snapshot of 2,209 tests that predates the issues.](images/transfer.png)

On Click, a changed file was much easier to find than a changed function. The initial suggestions matched a function by name and path on seven issues. Expanding every group found three more at the cost of nearly three times as many names. [See the audit](location-audit.md).

</details>

I also trained a small local model to highlight a single promising test or stay silent. In a separate trial on 181 unseen Click reports, 168 had no proposed check and were eligible for search. Two AI reviewers judged **47 of 76 highlights** useful, including 13 direct matches and 34 reusable setups. Keyword search offered more leads, with 59 useful among 166 first results. It remains available by default. Inspect [a hit](https://github.com/pallets/click/issues/1064) and [a miss](https://github.com/pallets/click/issues/1823) under **Benchmarks → Example coverage → When no example fits**.

The [search studies](test-search.md) distinguish file-level comparisons with linked merges from direct readings of individual tests. The text may include later edits. AI agents prepared the planning challenge and public scope labels. The [reviewer pilot](pilot.md) has been tested with scripted answers only. No human study has measured adoption or time saved.
