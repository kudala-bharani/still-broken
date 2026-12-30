# The editor found the right line and still gave the wrong answer

**Product decision** · I removed the button that turned a second model pass into an expected result. That pass is off by default. When enabled, the [current implementation](../workbench/report_pointer.py) can only show nearby report text. It can highlight the wrong line. A developer must supply a missing answer.

![The optional reader quoting the expected spelling for zero in Turkish, with the editor still set to Observe only](images/editor-suggestion.png)

The ordinary planner still proposes assertions when it finds evidence for them. Review those too. The experiment below concerns an extra pass that tried to fill gaps left by the planner. These studies give the editor an operation up front. They cannot establish how often the full product discovers a useful call, reproduces a bug or helps a developer.

## The field test that changed the product

A curator screened **1,007 of 1,146 returned issues** in 16 Python projects. The goal was 40 cases. The fixed sampling rules yielded 28 distinct, previously unseen reports from ten projects. Each contained an actual call and unexpected behavior. There was no requirement for the author to specify an answer. The sample favors small literal inputs and is heavily screened. The 979 exclusions include 617 withheld by screening or subsequent review, 119 over the length limit and 121 with no applicable literal example.

The two AI readers independently supplied a typed answer or left it blank. They agreed on six exact expectations and 20 blanks. Two more were unresolved and remain in the totals. No method offered a value on those two. The scoring script compared exact Python types and contents, so an integer and a float were different predictions even when numerically equal.

| Method | Right / all offers | Wrong value | Should have left blank | Correct blank | Missed a clear answer | Unresolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First model selector | 1 / 12 | 2 | 9 | 11 | 3 | 2 |
| Revised rules | 0 / 4 | 0 | 4 | 16 | 6 | 2 |
| Revised rules + model | **1 / 14** | **3** | **10** | **10** | **2** | **2** |

The revised model made 16 local requests with 17,879 input tokens and 96 output tokens. There were no inference errors or rejected replies. On the 26 agreed cases it won two decisions against the revised rules, tied 17 and lost seven. A small, conditional sample and AI labels cannot give a general reliability estimate. The errors were concrete enough to change the interface.

[Decision plan](editor-field-plan.md) · [Sampling rules](../benchmarks/assistance/field/method.md) · [Screening totals](../benchmarks/assistance/field/counts.json) · [28 issue IDs and coordinates](../benchmarks/assistance/field/manifest.json) · [Predictions and votes](../benchmarks/assistance/field/records.json) · [Recomputed totals](../benchmarks/assistance/field/summary.json)

### What went wrong

| Public report | How a quoted answer went wrong |
| --- | --- |
| [ultrajson #653](https://github.com/ultrajson/ultrajson/issues/653) | The example displayed serialized JSON. Treating it as a dictionary discarded the string type and the very whitespace in dispute. |
| [dateparser #1672](https://github.com/scrapinghub/dateparser/issues/1672) | The reader extracted the day from a date as if it were the full return value. The desired calendar date did not establish the complete Python object. |
| [shapely #2440](https://github.com/shapely/shapely/issues/2440) | A number in a failure message displaced the requested exception class. |
| [SymPy #32074](https://github.com/sympy/sympy/issues/32074) | A different input in a neighboring example contributed a boolean with the wrong sign for this operation. |

A citation proves that some text appeared in a report. The meaning can change with the operation, arguments, formatting and return type.

### What is different in the app?

1. **Find expected-result evidence** starts unchecked. Enabling it can make at most one extra local request with 64 output tokens. The model can pick an existing candidate index or abstain.
2. A separate boundary discards the candidate’s type and literal. It checks the quoted text against whole source lines, requires a nearby cue and a valid line for the selected operation, and skips distant or intervening calls. The API returns only an excerpt, adjacent context and provenance for this step. The expected field stays blank. A disputed prior assertion can still be cleared with lookup off.
3. Enter the result manually after reading the surrounding example. Changing the call or selecting another example clears the pointer. Running the test requires a separate approval.

The [tests](../tests/test_report_pointer.py) check that no answer fields pass through the reader, including all 240 saved decisions in the paired challenge. On a development replay of the 84 sealed field decisions, the same boundary emitted only quotations or no evidence. With the revised local selector, three of the 28 reports retained a quotation. This checks the data flow. The usefulness of the displayed lines is unmeasured.

## Why the earlier tests looked promising

A researcher might have stopped at the synthetic result or at six successful replays. Those would have been poor reasons to ship this feature.

### First independent check

The [original plan](result-review-plan.md) sealed two sets separately. An independent AI author supplied 60 fictional reports. The 14 other issues came from the earlier screening of G, qualified on report content and lacked sufficient accessible merge evidence. They were outside the 197 end-to-end cases.

| Set | Method | Exact | Wrong offers | Correct blank | Missed |
| --- | --- | ---: | ---: | ---: | ---: |
| 60 fictional reports | Original rules | 14 | 13 | 18 | 15 |
| 60 fictional reports | Original rules + model | 21 | 15 | 17 | 7 |
| 14 real reports | Original rules | 3 | 1 | 1 | 9 |
| 14 real reports | Original rules + model | 3 | 1 | 1 | 9 |

I used those mistakes to improve input alignment, protect against setup changes and distinguish the intended observation from its downstream uses. Those reports became development data. [Fictional examples](../benchmarks/assistance/synthetic/reports.json) · [Answers](../benchmarks/assistance/synthetic/labels.json) · [Public issues](../benchmarks/assistance/issues.json) · [Results](../benchmarks/assistance/summary.json)

### New paired challenge

A separate AI author supplied **40 fictional pairs**. Each pair had one exact result and one input that required abstention. The [plan](result-transfer-plan.md) made both decisions correct on a pair the primary criterion. All 240 decisions were sealed before labels were opened.

| Method | Complete pairs | Exact / offered | Wrong answers on 40 blanks | Missed positives | Model turns |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original model selector | 8 / 40 | 19 / 30 | 11 | 21 | 31 |
| Revised rules | 11 / 40 | 13 / 17 | 4 | 27 | 0 |
| Revised rules + model | 11 / 40 | 15 / 19 | 4 | 25 | 14 |

The revised model made fewer unsupported offers but missed more correct answers. It tied the rules on full pairs. None of these deliberately balanced inputs can stand in for actual issue traffic. [All examples](../benchmarks/assistance/pairs/reports.json) · [Pairing and labels](../benchmarks/assistance/pairs/labels.json) · [Sealed responses](../benchmarks/assistance/transfer-records.json) · [Case-level results](../benchmarks/assistance/transfer-summary.json)

### Replaying known GitHub changes

The original planner identified six symptoms in [group G](repository-results.md) and predicted zero qualifying fail-to-pass tests. After seeing those results, I tried the experimental selector on the same 16 reports. It offered 12 possible expectations. A lab script accepted all of them. Six generated tests failed on the earlier revision and passed on the later one. All six receipts matched characterizations already known from the fixed revisions. These runs receive no prediction credit and involved no human approvals. [Development records](../benchmarks/assistance/editor-recheck.json)

## Audit locally

The audit commands need neither network nor inference.

~~~sh
python3.12 -EsBS -m benchmarks.assistance.score check
python3.12 -EsBS -m benchmarks.assistance.transfer check
python3.12 -EsBS -m benchmarks.assistance.field check
python3.12 -EsBS -m benchmarks.assistance.recheck check
python3.12 -EsBS -m unittest tests.test_assistance tests.test_report_pointer
~~~

To repeat the synthetic arms with the pinned local model on the [reference setup](repository-lab.md#optional-model-installation), use a new output directory. The checked-in summaries are read-only inputs.

~~~sh
mkdir -p .work
RUN="$(mktemp -d "$PWD/.work/reader.XXXXXX")"
cp -R benchmarks/assistance/synthetic "$RUN/assist-blind"
python3.12 -EsBS -m benchmarks.assistance.predict run --workspace "$RUN" --synthetic-only
python3.12 -EsBS -m benchmarks.assistance.score synthetic --workspace "$RUN"
python3.12 -EsBS -m benchmarks.assistance.transfer run --workspace "$RUN"
python3.12 -EsBS -m benchmarks.assistance.transfer score --workspace "$RUN"
~~~

The field audit recomputes scores from recorded identities and votes. The local source packet is separate. The distribution omits issue bodies, quotations, full target calls and original reviewer notes for the real reports. Fingerprints check consistency. They cannot certify timing or authorship. Some small answers can be guessed from their hashes. Never treat those hashes as a privacy boundary.
