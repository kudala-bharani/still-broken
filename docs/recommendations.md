# Why six upgrade suggestions failed review

**Five needed a question. One needed the right failing release.** The old editor could run the right library and obtain repeatable measurements even when a report and the test described different failures. The repair connects the version to the failing run and checks what the assertion actually observes. No planner was retrained.

In the running workbench, open **Benchmarks → Claim check → Inspect all six**. Select a row to compare reports A and B, see what changed and try either report in the editor. In p18 and p21, open **See the three release checks** to inspect the underlying observations. **GitHub results** shows the public replay. The standalone HTML also has all six decisions under **Evaluation → Inspect the six mismatched recommendations**.

![The six original decisions, each paired with a correction or follow-up.](images/recheck.png)

## What failed

All six came from the [original 30 synthetic pairs](workflow.md). Each A had an intended test. Each B changed a detail that should prevent advice. The simulation accepts every proposal and approves every available confirmation. A recommendation counts as mismatched if the operation, any argument or the reported release differs from the reference, or no plan was justified. A lucky upgrade guess still fails.

| Report | Earlier suggestion | Reason and current behavior |
| --- | --- | --- |
| p01 B · jsonpath-ng | 1.8.0 → 1.9.1 | Two workers shared a log. Proximity to the package name gave 1.8.0 an advantage. Ask which worker raised the error and which release it ran. |
| p16 A · Click | Unknown → 8.2.1 | The two explicitly named releases tied. The extractor missed the contrast between losing output and capturing it. Use 8.2.0 as the failure, run with exit code 4, and retain 8.2.1 after verifying the failure and controls. |
| p16 B · Click | 8.2.0 → 8.2.1 | Two runs had no labels. The working stdout control cannot tell which release lost stderr. Ask for the version from that run. |
| p18 B · Click | 8.2.0 → 8.2.1 | The text remained and only a newline vanished. The assertion calls `strip()` and erases the distinction. Ask about line endings before proposing a test. |
| p21 B · Click | 8.4.0 → 8.4.1 | The complaint was repeated conversion. Checking which source a converter sees cannot establish its invocation count. Ask which behavior needs testing. |
| p25 B · jsonpath-ng | 1.8.0 → 1.9.1 | Two installed releases and a saved failure without a version label left the origin unresolved. Ask for output and release from the same invocation. |

The [old extractor](../stillbroken/planner/_versions.py) scored nearby words. Both planners can agree because they share that code. The new [release logic](../stillbroken/releases.py) looks for package ownership, a failing context, a successful control, an unrelated environment or ambiguous attribution. [Installation evidence](../stillbroken/installation.py) distinguishes a resolved installation from a bound, a guess, a planned release or a known-good rollback. A report with genuinely no version can still support an explicitly unversioned comparison.

[Scope checks](../stillbroken/report_fit.py) match the claimed difference to the reviewed test. For example, raw bytes, trimmed text, record counts, the source visible in a callback and the number of conversions are different observations. This layer considers the primary report independently of linked reports. It runs after the earlier preflight checks for every planner and the automatic second opinion. An unresolved plan cannot authorize an upgrade through the UI, even if someone manually runs a recipe. A direct API caller can still measure a recipe without a report.

## Two measurements that explain the decision

The [instrumented check](../benchmarks/observations.py) reran the pinned Click releases with three repeats each, recording raw results alongside the regular assertion. It uses reviewed Python code only. [Inspect the raw observations and wheel hashes](../benchmarks/measurement-observations.json).

| p18 · exit 3 | Captured output | After `strip()` |
| --- | --- | --- |
| 8.1.8 | `"test\n"` | `"test"` |
| 8.2.0 | `""` | `""` |
| 8.2.1 | `"test\n"` | `"test"` |

The release change accounts for a missing line. None of these runs lost just the newline. A simulated output of `"test"` passes the original check even if the newline is required.

| p21 · `--profile explicit` | Source inside `convert` | Source inside callback | Calls |
| --- | --- | --- | ---: |
| 8.3.3 | COMMANDLINE | COMMANDLINE | 1 |
| 8.4.0 | None | COMMANDLINE | 1 |
| 8.4.1 | COMMANDLINE | COMMANDLINE | 1 |

The source changed inside conversion. The number of calls never changed. The separate counterexamples in the observation file are simulated, including a duplicate call returning the same source.

## Did the fix just suppress advice?

| Same 60 reports | Original | Current |
| --- | ---: | ---: |
| Mismatched upgrades / all upgrades | 6 / 14 | **0 / 9** |
| Correct upgrades | 8 | **9** |
| Exact plans allowed on 30 clear reports | 18 | 19 |
| Tests proposed on the 30 changed reports | 17 | 7 |
| Changed reports allowed to inform advice | 8 | 0 |
| Both sides handled correctly | 12 / 30 | 19 / 30 |
| Both correct, with no proposed test for B | 5 / 30 | 14 / 30 |

All eight earlier correct upgrades survived with the same release. The ninth is p16 A. All five other mismatches now stop before a run. Of the 11 remaining misses on clear reports, seven are restricted to measurements, two ask for clarification and two have no matching test. The earlier 90-case challenge still has 21 exact allowed plans and 12 supported upgrades. A test that blocks everything [fails the regression checks](../tests/test_recheck.py).

These are **regression results**. The examples informed development. They cannot tell us how accurate the tool is on future reports.

## Real GitHub issues

I used **582 distinct new issue IDs** across two tasks. “New” means unseen in the earlier evaluations. Some issues are years old. The cutoff was 28 December 2026 at 21:08:50 UTC. Each report used the public title and body as retrieved, with the same repository hint as the importer. Comments, linked conversations and attachments were excluded. Current issue text may include edits made since filing.

Separate AI reviewers from the same model family labelled reports without planner predictions. Their judgments can share blind spots. No maintainer adjudicated the labels. The [sampling log](../benchmarks/sampling.json) contains search terms, ordering, counts, filters and exclusions. The [recorded results](../benchmarks/recheck-results.json) contain issue identifiers, creation times, input hashes, both labels and the decisions. Raw public reports are omitted.

### 240 new reports through the full editor

| Sample | Issues | Proposed tests, old → first test → current | Upgrades, old → first test → current |
| --- | ---: | ---: | ---: |
| Newest eligible upstream issues, 30 per package | 90 | 4 → 4 → 4 | 0 → 0 → 0 |
| Symptom searches, 34 upstream and 26 downstream | 60 | 13 → 10 → 8 | 0 → 0 → 0 |
| Further upstream issues without a topic filter | 50 | 0 → 0 → 0 | 0 → 0 → 0 |
| Further downstream symptom searches | 40 | 8 → 5 → 6 | 1 → 0 → 0 |

The first two rows were first scored on revision 1. The last two were reserved for revision 5. The initial 150 found no upgrade errors for either policy. The last 90 exposed one earlier mismatch. The current replay produced **18 proposals** versus 25 originally. Sixteen were restricted to measurements and two needed a Python target. None was allowed to inform an upgrade. Both reviewers classified 239 issues as unsupported and one as needing clarification. **There are no eligible positives and no current offers. Neither recall nor precision can be estimated.** This is a test of withholding advice.

**The consequential example was [Fiona #414](https://github.com/Toblerity/Fiona/issues/414).** The report expected 134 records. The application could not find its dataset and aborted. The old editor recognized a Click runner and a captured message. It tested whether a line survived a nonzero exit and proposed Click 8.2.1. That could not establish whether Fiona produced the data. Revision 5 correctly withheld advice but focused on an escaped newline in the trace. The current editor prioritizes the assertion counting output records. It asks whether the command produced the expected output before exit and what was captured.

The first symptom sample drew from 38 searches, 388 distinct hits and 196 eligible candidates. The later downstream group used 20 searches, 503 distinct hits and 126 candidates after screening. Three of those searches reached the first-page limit. Selection favored technical cues and variety. No assumption of random sampling is warranted. Two supplemental screens checked an additional 134 and 284 candidate reports for possible supported cases. Neither yielded a clear positive. These single-review screens are excluded from all scores.

### Eight older controls where a match was plausible

These were deliberately reused from the [earlier Click study](field.md). Six had identical reference plans from both reviewers. Among the six, the editor went from **one mismatch in three suggestions to zero in four**. The two earlier correct recommendations survived. [Click #3085](https://github.com/pallets/click/issues/3085) gained the missing failing release and [#3163](https://github.com/pallets/click/issues/3163) gained a valid recommendation. Both used 8.3.0 and found 8.3.2 as the eligible pass. Two agreed cases still require review.

The two reviewers differed on [#3547](https://github.com/pallets/click/issues/3547) and [#2926](https://github.com/pallets/click/issues/2926). The original editor also made an offer on #2926. Counting all eight against each reviewer separately gives one or two mismatches in four original offers, and zero in four current offers for either reviewer. These selected examples cannot establish generalization.

### 342 additional reports for release attribution

Four of the original six errors involved selecting the affected version. This narrower test only asks whether a full affected package version can be identified. Any selected release is wrong if reviewers identify a different one, no attributable release or an unresolved choice. The primary counts use exact agreement. The first four groups are distinct. A fifth check reused the 50 additional upstream reports above. Neither policy chose a version there, and neither reviewer found an affected full version.

| First encounter | Agreed / total | Clear | Correct, old → tested | Wrong, old → tested | Questions asked |
| --- | ---: | ---: | ---: | ---: | ---: |
| [1 · multiple version strings](../benchmarks/evidence-results.json) | 68 / 72 | 57 | 47 → 43 | 6 → 3 | 11 |
| [2 · older Click issues](../benchmarks/replication-results.json) | 75 / 80 | 69 | 61 → 61 | 5 → 3 | 7 |
| [3 · remaining Click pool](../benchmarks/confirmation-results.json) | 98 / 100 | 89 | 84 → 88 | 3 → 2 | 1 |
| [4 · one or more versions](../benchmarks/recommendation-results.json) | 83 / 90 | 27 | 25 → 25 | 16 → 9 | 1 |

Each row tests a **different revision** on a previously unseen group. The first reduced wrong choices at a cost of four correct choices. In the last group, the 43 agreed multiple-version cases improved from seven wrong to one, with nine correct under both policies. On 40 agreed single-version cases there were nine wrong before and eight after, with 16 correct under both. A lone version can belong to a runtime or another dependency.

Across these first encounters the reviewers agreed on 324 of 342 issues, including 242 clear releases. Correct choices totaled 217 for both the old and tested versions. Wrong choices fell from 30 to 17. Each first test evaluated a different build. The final build has no independent estimate on this combined group. After fixing errors and reusing the samples, the current editor correctly identifies 239 of the 242 clear cases and leaves three unresolved. There were no wrong selections on the agreed subset. Including all 18 disputed cases instead gives 14 wrong selections against one reviewer and three against the other. The per-reviewer scores remain in each summary under `by_judge`.

For instance, [Click #2904](https://github.com/pallets/click/issues/2904) originally selected 8.1.8. The first revision abstained and the current one chooses 8.2.0. [Click #1999](https://github.com/pallets/click/issues/1999) compared 8.0.1 with older behavior on 7.1.2. [Click #3435](https://github.com/pallets/click/issues/3435) described a release announcement. The current editor leaves the failing version unset there.

## What the first attempts missed

Each new synthetic set was written separately from predictions. Later fixes reused the sets. The table shows mismatched upgrades divided by offers and the cost in earlier correct offers on the first attempt.

| New pairs | Original | First attempt | Correct offers lost / gained | Current regression |
| --- | ---: | ---: | ---: | ---: |
| 20 | 8 / 18 | 1 / 9 | 2 / 0 | 0 / 11 |
| 24 | 9 / 29 | 7 / 24 | 3 / 0 | 0 / 20 |
| 32 | 8 / 25 | 6 / 24 | 1 / 2 | 0 / 20 |
| 24 | 9 / 25 | 3 / 18 | 1 / 0 | 0 / 16 |

Each round exposed a new failure mode, including unclear package ownership, version constraints mistaken for installations, guesses about one run hidden by a valid control on another, and release announcements. There are 350 synthetic reports in total, including the earlier 90 and the original 60. Every earlier supported upgrade is retained on the current replay. These cases are now regression data.

The [first protocol](repair-plan.md), [release criterion](release-test-plan.md), [replication](replication-plan.md), [installation check](confirmation-plan.md), [mixed releases](final-replay-plan.md) and [last field check](field-recheck-plan.md) document the sequence. The five source snapshots and results remain separate. The [final update](../benchmarks/editor-update.json) records the seven changed decisions after another replay of all 990 comparisons. It includes the clarification for Fiona and a recovered synthetic upgrade where trimming a test description was mistaken for trimming the output. There has been no further held-out study of this last update. File hashes detect drift and provide no independent timestamp.

## Reproduce

Use the project root and the [reference environment](reproducing.md). The offline report checks all five archives, recomputes scores, verifies sample membership and rejects a lost valid upgrade. It does not retrieve any input. The replay commands also need Node 24 and the pinned wheels.

```sh
PYTHON="$(sh './Launch Still Broken.command' --python)"
"$PYTHON" -EsBS -m benchmarks.recheck --report
"$PYTHON" -EsBS -m benchmarks.observations --check
"$PYTHON" -EsBS -m benchmarks.recheck --replay --history
```

The optional public replay reads only GitHub. Run groups separately to stay within anonymous request limits. A changed hash, missing issue, identity mismatch or exhausted budget aborts the comparison. No substitution or score update occurs. For a faster offline check, use `--check`.

```sh
"$PYTHON" -EsBS -m benchmarks.recheck --refresh fieldtest
"$PYTHON" -EsBS -m benchmarks.recheck --refresh downstream --history
```

The optional [browser check](../web/tests/public-check.mjs) reimports Fiona #414 and Click #3085, verifies their hashes and checks the real question, release run and JSON exports. It passed on the reference Mac. These are repeat observations of the same reports.

Other group names are `queue`, `topic`, `roles`, `replication`, `confirm`, `final` and `anchors`. The [replay driver](../web/tests/repair.mjs) sends only report fields to the planners. [Scoring](../benchmarks/evidence_score.py) joins the saved reference plans to the returned decisions after execution. Selection and scope come from the same TypeScript functions as the browser. Workers use only approved recipes. The offline bundle contains the audit and code, with no new raw GitHub bodies.
