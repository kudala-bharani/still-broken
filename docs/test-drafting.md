# How a report becomes a regression test

A useful regression test says what the software **should** do before we run it. A reliable observation of a bug can still leave us with no test to export. The difference matters when a maintainer is about to change code.

## What went wrong in the original 16

The original transformation study is [still available](../benchmarks/followup/G/plan.json). Its fourth planner proposed 15 operations but supplied just one expectation. The app reproduced six relevant changes, and zero proposed tests satisfied the full rule. Replaying the original model and code recovered the same first operations and proposed expectations. The diagnosis below groups each report by its first problem. Problems can overlap.

| Cases | First problem | What changed |
| --- | --- | --- |
| G01–04, G09–10 | The input worked but the output stayed blank. Examples included an ordered transcript, an answer above the call, a named empty list, multilingual alternatives and fenced results. | A separate reader tracks inputs through assignments and small loops, matches complete values to them, and keeps the source lines. |
| G05 | The only proposed answer copied an assertion the author explicitly disputed. | The reader checks for a correction or leaves the result open. This package also needs an external dependency. |
| G06–07, G11–12 | The final value was a string subclass or a parser object the worker could not represent. | Check the reported display, parse completion or a shown terminal method. Keep the limited scope explicit. |
| G08 | A console session used an alias, a repeated literal and a failing tuple beside a working list. The original model produced no usable operation. | Require a single change of container type with matching elements and other arguments. Compare the failing input to the working display. |
| G13–16 | The selected source root, missing packages, package metadata or unindexed files prevented execution. | Explain missing setup, flag identical staged sources and suggest another root when the source supports it. Keep the original failure. |

### Would keeping every model answer have worked?

We traced the [original planner decisions](../benchmarks/followup/G/records.json) separately from their execution failures. There were four ways a prediction could go wrong.

- **Nine selections.** The model picked an example in a single turn. The reader never established the expected result. That left the worker with a call to observe and no assertion to test.
- **Five discarded results.** The model proposed a literal but the host could not confirm it against the text. The later diagnostic below tests what would have happened if all five had survived.
- **One disputed result.** On G05 the literal reader copied the disputed check. It never asked the model. Both reviewers rejected the answer.
- **One invalid operation.** On G08 the model submitted a string repetition expression twice. The literal-only input rules stopped it before a test was possible.

The original run saved removal counts, tool use and chosen operations. The private diagnostic repeated the model calls, then compared all 16 chosen operations, expectations, event sequences and token counts to the first run. It recovered the rejected candidates from that second run. Their raw text was not in the original ledger. We held the calls, source pair, value grammar and isolated workers fixed for the [five replays](../benchmarks/grounding/setup/original-reader.json).

| Case | What the reader removed | What happened when we kept it |
| --- | --- | --- |
| G01, G02 | The Portuguese phrase `'cem milhões'` and the Turkish word `'sıfır'` | Both tests failed before and passed after the fix. Each file and receipt matches the revised reader exactly. |
| G12 | A proposed dictionary for a parser object | The worker could not compare either object. The revised test checks the final SQL text. |
| G13 | The Boolean `True` | Same answer as the revised reader. Neither checkout imported. The later assisted test changes the package root and the assertion. |
| G14 | A string containing extra quotes around the answer | The package could not import. With the same assisted setup used below, that test failed on both sides. The revised string passed after the change. |

Keeping every proposed answer would have recovered **two measured changes** in this diagnostic. It would still have left the nine selections unanswered. These retrospective executions have no first-attempt credit.

## Work through an example

[Turkish zero](https://github.com/savoirfairelinux/num2words/issues/346) illustrates why proximity alone fails. The author gave the desired translation first, an empty actual translation next, and the Python call last. The reader checks that the typed input on the left of the arrow equals the selected argument. It keeps the right-hand spelling, quotes the relevant line and presents the proposed assertion for human review.

A heading alone cannot establish intent. For example, changing the left-hand input to another number should leave the answer blank. An old assertion can be disputed, and an expected result may belong to another function. [The negative controls](../tests/test_report_links.py) exercise these boundaries.

## How the current reader works

1. **Find a call.** The [first reader](../workbench/guided.py) searches the issue and the indexed first checkout. When an example is ambiguous, the local model can inspect a source excerpt or select a validated operation. The comparison checkout is unavailable at this stage.
2. **Bind input to answer.** A [bounded Python parser](../workbench/reading_worker.py) tracks literal assignments, aliases and method calls. The [paired reader](../workbench/paired_planner.py) links each operation to the relevant console session, comparison, comment or expected output.
3. **Check the meaning.** Explicit assertions and a few exact named results can be read directly. For less direct [claims](../workbench/claim_planner.py) the local model first identifies the target and then reviews the proposed test independently of its first answer. The two votes can only accept or reject an existing quotation. The [editor](../workbench/editor.py) screens for retractions, observed output and unresolved changes to the example's state. It can ask which input failed.
4. **Build the file before executing.** The host checks the signature, literal types and selected observation against a fixed grammar. It generates a standalone `unittest`. The model cannot supply Python code to the worker. You can inspect the source and change the check. Edits and values copied from a checkout carry their own provenance.
5. **Verify the behavior.** After approval, two fresh workers observe each revision. A separate run uses the generated test on both sides. The receipt identifies the source snapshots, operation, expected result, repeated outcomes and test digest. The optional citation search can point to a relevant line when the answer is still blank.

An exact failure followed by a pass is necessary and can still be misleading. The historical scorer also requires two independent AI reviewers to endorse both the input and the expectation before running code. Neither reviewer sees the planner identity, comparison source or execution results. These judgments have not been validated in a human study.

## The same 16 reports after development

| Reader | Operations | Answers | Both reviewers agreed | Stable on both sides | Verified | Full | Narrow |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Original v4](../benchmarks/grounding/G/summary.json) | 15 | 1 | 0 | 6 | 0 | 0 | 0 |
| [First repair, v5](../benchmarks/grounding/G/summary.json) | 16 | 13 | 13 | 11 | 11 | 7 | 4 |
| [Paired examples, v8](../benchmarks/grounding/paired/G/summary.json) | 16 | 13 | 13 | 11 | 11 | 7 | 4 |
| [v9, model disabled](../benchmarks/grounding/claims/G/summary.json) | 10 | 9 | 9 | 7 | 7 | 4 | 3 |
| [v9, model enabled](../benchmarks/grounding/claims/G/records.json) | 16 | 16 | 16 | 11 | 11 | 7 | 4 |

The last three new answers made the drafts more useful for review. Every one of those three checkouts still needed setup. All eleven verified tests have identical test and receipt digests in v8 and v9. The median v9 planning time on this Mac was 2.84 seconds. The reader made 23 local calls across 16 issues. The model-off arm took a median 0.70 seconds.

**Seven complete results.** G01, G02, G03, G04, G09, G10 and G12 verify the entire selected value, materialized list or terminal method result. A complete result is still only one example.

**Four narrow results.** G06, G07 and G08 compare all displayed lines, retaining internal whitespace and blank lines. These checks ignore newline conventions and one final line terminator. G11 verifies only that a parser returns a value other than `None`. It could pass with a wrongly structured object.

### When did the model add value?

The model and the literal reader shared the same input, checker and runtime limits. On the original 16, both verified seven identical files. Only the model verified G01, G03, G11 and G12. Neither verified the remaining five. Three of the four additional tests check a complete result. G11 checks only that parsing returned something.

Two reports from the same library show why the distinction matters.

| Report | Model off | Model enabled |
| --- | --- | --- |
| [G01 · Portuguese](https://github.com/savoirfairelinux/num2words/issues/435) | No supported call. Planning took 336 ms. | Chose the first item in a loop of four and matched it with the first displayed translation. The generated test checks that 100 million becomes `'cem milhões'`. One model call, 4.79 s of planning. |
| [G02 · Turkish](https://github.com/savoirfairelinux/num2words/issues/346) | Recovered the answer from an explicit mapping. Planning took 386 ms. | Produced the identical test and receipt. One model call, 2.23 s of planning. |

These are individual [recorded decisions](../benchmarks/grounding/claims/G/records.json), including startup and scheduling effects on one Mac. They suggest a product improvement worth testing. Try explicit mappings first, then ask the model for help when the reader cannot bind a call or resolve an expected result. A new routing policy would need its own evaluation. Current results use the recorded policy.

In **Benchmarks → Repository lab**, select **G**, **v9**, then choose **v9 vs v9 (no model)** in **Paired results**. Select **Only v9** to inspect the four gains or **Neither verified** to see the five shared misses. The interactive file has the same comparison under **With and without the model** on each issue.

## The five inconclusive tests

The [first attempts](../benchmarks/grounding/setup/first-drafts.json) include all 16 test files and original receipts, including the five that never reached a reliable assertion. The [assisted ledger](../benchmarks/grounding/setup/original.json) keeps all 23 follow-up configurations, including five inconclusive runs and six that matched on both sides. The other 12 fail-to-pass runs include repeated configurations of the same cases. Only one illustrative replay per issue is featured. None changed the benchmark score.

| Report | What let the example run | What the evidence shows |
| --- | --- | --- |
| [G05 · Apostrophes](https://github.com/un33k/python-slugify/issues/17) | Supplied a pinned Unidecode wheel. Both 0.04.20 and 1.4.0 worked. | Same test. The result changed from `'cest-deja-lete'` to `'c-est-deja-l-ete'`. |
| [G13 · File URL](https://github.com/python-validators/validators/issues/481) | Opened the package directory and manually changed the assertion to `validators.url.url('file:///var/www') is True`. | Rewritten test. Acceptance changed from false to true. The original failure object was outside the result grammar. |
| [G14 · Unicode and comments](https://github.com/PyCQA/isort/issues/2846) | Added temporary distribution metadata and a pinned `mypy_extensions` wheel. Both 1.0.0 and 1.1.0 worked. | Same test. The later return value preserves the `# keep` comment marker. |
| [G15 · Sorting a commented import](https://github.com/PyCQA/isort/issues/2673) | With metadata and the dependency in place, the test passed on both benchmark revisions. The reporter supplied an [earlier commit](https://github.com/PyCQA/isort/commit/c85a44fd9f27881ce16b7fa10a833afdf8d919ec) 105 commits before the benchmark parent. | Same test on a different revision pair. The historical failure is real. These results cannot attribute the change to [PR 2674](https://github.com/PyCQA/isort/pull/2674). |
| [G16 · Pinyin syllables](https://github.com/mozillazg/python-pinyin/issues/41) | Two literal dictionaries exceeded the source limit. Loading the original bytes exceeded the worker memory limit. The runner generated smaller modules preserving the entries. | Same test on transformed source. `['panghuang']` became `['pang', 'huang']`. The receipt records the different worker bytes. |

## How well did the changes transfer?

The [sampling evidence](../benchmarks/grounding/selection/README.md) shows the planned quotas and shortfalls. The offline checker compares each cohort with the original ordered issue list and pre-fix commits. The clocks and commitments are local. Reports are selected for the experiment, so the counts do not measure general GitHub coverage.

Results on a report stop being fresh once the report informs a change. The earlier held-out results below remain in the record. Do not read the development column as generalization.

| Sample | Reports | Earliest unseen comparison | Later v9 development result | v9 without model |
| --- | ---: | --- | ---: | ---: |
| [G · original transformations](../benchmarks/grounding/claims/G/summary.json) | 16 | [v4 verified 0](../benchmarks/grounding/G/summary.json) | 11 | 7 |
| [H · linked fixes](../benchmarks/grounding/claims/H/summary.json) | 28 | [v5 verified 3](../benchmarks/grounding/H/summary.json) | 12 | 9 |
| [I · wider roster](../benchmarks/grounding/claims/I/summary.json) | 14 | [v6 verified 0](../benchmarks/grounding/I/summary.json) | 3 | 0 |
| [J · replication](../benchmarks/grounding/claims/J/summary.json) | 20 | [v6](../benchmarks/grounding/J/summary.json) and [v7](../benchmarks/grounding/semantic/J/summary.json) verified 0 | 5 | 2 |

On these 78 known issues, v9 proposed 67 operations and 51 answers. Reviewers endorsed all 51 answers. **31 tests verified a change, with 17 full and 14 narrow assertions.** The remaining 20 approved predictions had inconclusive execution. Two unavailable source snapshots, nine abstentions and 16 calls without an assertion also count. Disabling the model left 18 verified tests. All 18 also passed with the model enabled.

The [execution audit](../benchmarks/grounding/diagnostics.json) separates missing answers from blocked workers. Of those 20 approved tests, 19 failed twice during import on each revision. One worker could not finish the operation on either revision. We only assign a specific error when both attempts support it. The viewer shows both revisions even if an earlier problem, such as a missing answer, determined the score. Worker details come from a separate local record. A receipt alone cannot establish the reason for an incomplete run.

A [manual comparison with upstream tests](../benchmarks/grounding/upstream.json) found ten matches to the same example, seven narrower checks and fourteen related examples among the 31. The comparison took place after scoring. A related check may cover a different input or a different observable. Its success does not establish equivalence to the maintainer's test.

The [290 controlled examples](intent-controls.md) isolate mistakes in reading the report, including withdrawn answers. They require no execution and do not count as GitHub successes.

## What the next issues exposed

The [reviewed v9 reader](app-trial-plan.md) had learned to reject withdrawn answers. It verified no tests on the next 24 issues in K, eight in L or one in the interrupted search M. Those first results are preserved. On [python-titlecase #21](https://github.com/ppannuto/python-titlecase/issues/21) the earlier v9 reader actually had the right answer. The extra review removed it.

The [v10 revision](revision-trial-plan.md) follows assignments into attributes and methods, checks for a reported exception and distinguishes a Boolean described as the current bug from a requested result. It uses the same four-call budget. Every new proposal goes through the same review and execution rules. Here is what changed on the two development samples.

| Sample and reader | Calls | Answers | Both reviewers agreed | Stable | Verified | Model off |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [K · reviewed v9](../benchmarks/grounding/app/K/summary.json) | 11 | 3 | 2 | 1 | 0 | 0 |
| [K · v10](../benchmarks/grounding/revised/K/summary.json) | 13 | 7 | 7 | 2 | 2 | 1 |
| [L · reviewed v9](../benchmarks/grounding/app/L/summary.json) | 5 | 0 | 0 | 1 | 0 | 0 |
| [L · v10](../benchmarks/grounding/revised/L/summary.json) | 5 | 4 | 3 | 4 | 3 | 3 |

These counts have different denominators. Stability includes exploratory calls with no asserted result. The final column counts verified tests in a separate run with the same reader and no model.

- **K05** checked that an unmatched brace raises `ParseError`. The old [pycparser](https://github.com/eliben/pycparser/issues/603) raised `AssertionError`. **K14** recovered the lowercase `and/or` in the title. Only K14 needed the model in these two groups.
- **L01** tested whether [durationpy](https://github.com/icholy/durationpy/issues/11) rejects a malformed duration with `DurationError`. The expression checks whether a normal call returned a value, so the runner can represent a result even when the duration object is outside its grammar. Any normal return fails this exception test.
- **L05** compared only the displayed [return type](https://github.com/rr-/docstring_parser/issues/242). **L06** compared the exact name of [one parameter](https://github.com/rr-/docstring_parser/issues/97). The scorer counts the latter as an exact result for that field. Neither test establishes that the rest of the parsed object is correct.
- **L03** illustrates why the review matters. The test failed and then passed. The report didn’t establish that the result had to be a Python list, so both reviewers rejected the expected value. The score excludes it.

### A correct test can still fail to import

All five remaining reviewer-approved K tests stopped during package import. In [pyexcel #219](https://github.com/pyexcel/pyexcel/issues/219), the agent had already selected the correct sheet names and their order. Both revisions needed external packages before either could run.

We staged pinned `lml` 0.0.9 and `pyexcel-io` 0.5.20 wheels in the isolated worker. The original file then caught the difference between alphabetical order and insertion order. Omitting either dependency prevented import. Adding `texttable` 1.6.2 produced the same fail-to-pass result. The [evidence](../benchmarks/grounding/setup/sheet-order.json) includes both successful setups, the original receipt and the omission controls. These versions were available when the issue was filed. The reporter’s exact environment is unknown.

In **GitHub cases → Assisted cases**, inspect **K08** or use `scripts/replay_assisted.py K08`. The app keeps this experiment outside the score. Other blocked packages required a native extension or a wheel over the archive limit. The worker limits stayed the same.

## Testing on new projects

**Two verified tests from 20 reports, across two of 13 new projects.** The same reader with the model disabled verified one. The earlier reviewed reader also verified two. The improvement over rules was one paired win with no losses. This small comparison cannot establish a general advantage for the new reader.

The [project roster and procedure](../benchmarks/grounding/selection/O/method.md) were fixed before reading candidate issues. This sample favors Python libraries and requires a concrete example, a requirement, a linked fix and an upstream regression assertion. It took 12,532 screened pull requests to find these 20 reports. The denominator for drafting is 20.

| New issue | What changed | What the model added |
| --- | --- | --- |
| [JSONata #21](https://github.com/rayokota/jsonata-python/issues/21) · O16 | `true = 1` returned `True` before the fix and `False` afterward. | Rules alone found the call. With Qwen3 the reader paired line 5 with the requested answer on line 15. The test covers the first upstream assertion. The maintainers also tested `false = 0`. |
| [AwesomeVersion #26](https://github.com/ludeeus/awesomeversion/issues/26) · O03 | Two versions differing by a leading space started comparing equal. | Both modes produced the same comparison. It checks just this pair. |

The [four-way comparison](../benchmarks/grounding/O/summary.json) counts every report. The reader proposed 11 calls. Two included answers, both verified. Six calls had reviewer support but lacked an answer. Three had disputed operations and nine reports lacked a call. Six of the 11 operations also hit import failures. A setup failure can overlap with a missing answer.

One compatibility adjustment was needed after review. The frozen reference validator rejected a `.diff` fixture used as non-executable context in O18. A [separate adapter](../benchmarks/grounding/fixture_trial.py) admits that exact path in the context field. It preserves the original coordinates, every proposal and the original scoring rules. No fixture runs. Audit this group with `python3.12 -EsBS -m benchmarks.grounding.fixture_trial --group O audit`.

### What happens on a broader sample?

The [N study](../benchmarks/grounding/selection/N/protocol.md) accepted a wider range of reports with linked tests, including issues without a literal example or exact answer. The original reader and [secondary v10 comparison](../benchmarks/grounding/revised/N/summary.json) each verified **0 of 25**. Two exceeded source limits, 13 produced no call and ten produced calls without expectations. Only five of those calls had agreement on relevance. Nine failed during import.

To understand the gap, two more AI reviewers read the reports without predictions. Both found concrete examples in 18 reports and a testable requirement in 23. Only four appeared expressible as a simple bounded call and three of those also had a requirement. These are [retrospective judgments](../benchmarks/grounding/setup/report-fit-N.json). A requirement can describe an ordering, formatting rule or compound object the runner cannot compare.

In a separate exploratory replay of N02, supplying a pinned pyflakes wheel made both autoflake revisions importable. A person using the app could review just the changed import line instead of adopting the entire measured output. The resulting fixed-position check failed before and passed after. I chose that narrow requirement after the first attempt. It has no maintainer confirmation and earns no benchmark credit.

## Does a normal Python test runner find the exported files?

The application verifies each export by calling its test method in an isolated worker. As a separate check, we gave Python’s [standard test loader](../scripts/discovery_worker.py) a clean directory containing the saved file. It had to find exactly one test under the expected name. We ran the resulting suite against each pinned source snapshot. Both sides used a fresh isolated process.

**All 38 verified files** passed on the new code under CPython 3.12.14. On the earlier code, 33 raised an assertion failure and five surfaced an exception from the operation under test. The original group accounted for eight failures and three exceptions. The exception type had to match the one in the receipt.

| File | Earlier behavior recorded by `unittest` |
| --- | --- |
| G03 and H14 | `IndexError` |
| G08 | `TypeError` |
| G11 | `ParseError` |
| J01 | `PathNotFound` |

The first 31 exported files (G–J) produced the same results on CPython 3.11.18, 3.12.14, 3.13.18, 3.14.11 and 3.15.3 on this Mac. That is 31 distinct tests, each checked on five runtimes and two revisions. We compared file hashes, test status and exception types across runtimes. This portability check does not increase the number of issues solved.

For a maintainer, both kinds of result make the suite red. A missing import, skipped test, unexpected exception or empty suite does not qualify. [Inspect the file-level outcomes](../benchmarks/grounding/drafts/discovery.json) or [repeat discovery locally](reproducing.md#run-the-exported-tests-with-unittest). This checks the exported files in the measured environment. It does not run the upstream projects’ full suites or prove that a maintainer would merge the tests.

## Can the app warn you before you run the test?

We replayed the editor’s setup check on 106 operations across the nine samples. This includes calls without answers and those disputed by a reviewer. For each valid preview the app checks the import paths of the selected operation in both frozen indexes. It sees no measured outcomes. It cannot run the package or approve execution.

| Sample | Calls | Package import failed | Setup clue on a failing revision | Both sides stable | Stable calls with a setup clue |
| --- | ---: | ---: | ---: | ---: | ---: |
| [G](../benchmarks/grounding/setup/readiness-G.json) | 16 | 5 | 4 | 11 | 0 |
| [H](../benchmarks/grounding/setup/readiness-H.json) | 23 | 10 | 10 | 12 | 0 |
| [I](../benchmarks/grounding/setup/readiness-I.json) | 12 | 6 | 6 | 5 | 0 |
| [J](../benchmarks/grounding/setup/readiness-J.json) | 16 | 9 | 8 | 7 | 0 |

Across K–O, 39 calls included 25 import failures. The editor flagged 22 of those failures and none of nine stable calls. The records for [K](../benchmarks/grounding/setup/readiness-K.json), [L](../benchmarks/grounding/setup/readiness-L.json), [M](../benchmarks/grounding/setup/readiness-M.json), [N](../benchmarks/grounding/setup/readiness-N.json) and [O](../benchmarks/grounding/setup/readiness-O.json) retain the individual warnings.

Across G–J, the app flagged **28 of 30** import failures. None of the 35 stable calls raised an import warning. Two other operations failed for different reasons. 19 of the 30 import failures were on complete, endorsed tests. The other 11 came from the wider set of attempted calls. On G16 the app separately noticed that both workers had identical indexed source. This helps identify an incomplete comparison but gives no reason to attribute the import failure to a specific file. J14 received no warning.

These are retrospective checks on known projects. A setup clue could point to a different problem from the actual exception. It never changes a score or blocks a test. A clean result cannot rule out missing files, native packages, dynamic imports or setup code.

## Check the product against the benchmark

We repeated planning through the same service as the editor on the 78 known reports. Each mode got 76 available source snapshots. Two were unavailable. The on-device model produced 51 drafts, 16 calls without answers and nine abstentions. The rules produced 30 drafts, 12 calls without answers and 34 abstentions. All 109 proposed calls survived the editor's preview step, including the 81 with a generated test. Every test digest and model call count matched the corresponding recorded v9 decision.

A separate [full browser check](../web/tests/start-report.mjs) ran all 16 original issue texts through **GitHub cases → Start from report** on this Mac. Every case opened without a saved call or receipt. We selected **Analyze report**, checked the proposed file before approval, then ran it. All 16 tests and all 16 receipt hashes matched the saved v9 drafts. Eleven failed before and passed after, and the remaining five were inconclusive. This is a reproducibility check on familiar inputs.

We repeated the browser check with **Literal examples** selected. It left six reports without a supported call and proposed one observation without a test. The other nine produced exact copies of the predicted files. All ten receipts matched. Seven tests verified, two tests stopped during import and the observation also stopped during import.

In K, L, N and O we repeated all 77 report flows in the browser with the model on and off. All 154 outcomes matched their records, including abstentions and source limits. On O the model produced two exact files and 11 matching receipts. With the model off, two files were drafted, seven receipts matched and one test verified. No predictions or saved tests were passed in with the issue.

The [78-report application replay](../benchmarks/grounding/controls/service-replay.json) checks the path from a report to the editable preview. It does not execute the proposed checks or change earlier scores. The original evaluation verifies behavior independently. To keep working on a draft when execution is blocked, see [how to retry a changed setup](repository-lab.md#keep-working-after-a-blocked-run).

## Inspect and reproduce

For a fast offline audit, run `python3.12 -IBS scripts/verified_drafts.py` from the project root. It checks the ledgers, review counts, test files and receipts, then prints each study separately. Add `--json` to see the exact IDs for gains, losses and ties, the reasons for misses and model usage. This command reads recorded evidence. It never imports the projects or reruns their tests.

In **Benchmarks → Repository lab**, select **G**, then **v9**. Open **G02** to inspect the Turkish translation or **G15** to see how the first attempt differs from an assisted replay. The **GitHub cases** picker in the repository lab also opens saved predictions and assisted examples for a new local run.

```sh
python3.12 -IBS scripts/draft_pack.py --audit
python3.12 -IBS scripts/verified_drafts.py
python3.12 -IBS scripts/replay_assisted.py --list
python3.12 -IBS scripts/replay_assisted.py G15-1.1.0
python3.12 -IBS scripts/replay_assisted.py G15
python3.12 -IBS scripts/replay_prediction.py G02 --open
```

The first five commands inspect recorded evidence without running project code. The last opens the pinned check for review. The extracted offline bundle includes recorded test and receipt files. Replaying needs the optional matching sources, an isolation backend and approval. The assisted cache is local to the original Mac and is excluded from the bundle. For new issues, see [checkout support](checkout-support.md), [dependency wheels](dependency-wheels.md) and the [project guide](repository-lab.md).

```sh
python3.12 -EsBS -m benchmarks.grounding.claim_trial --group G audit
python3.12 -EsBS -m benchmarks.grounding.original_reader
python3.12 -EsBS -m benchmarks.grounding.diagnostics
python3.12 -EsBS -m benchmarks.grounding.readiness_audit
python3.12 -EsBS -m benchmarks.grounding.service_replay
python3.12 -EsBS -m benchmarks.grounding.original_recovery
python3.12 -EsBS -m benchmarks.grounding.setup_trial
```

Historical audits verify hashes, evidence consistency and the recorded scores. They cannot independently replicate a human judgment, recover a deleted public repository or regenerate a missing local model. The bundle excludes raw issue bodies, private model traces and private source caches.
