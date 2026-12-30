# When should the app leave the expected result blank?

A report can contain a number without claiming that number is correct. It might be the current bug, a now-withdrawn answer, or an example for a different input. A successful replay of the wrong assertion is especially misleading.

This experiment isolates that reading problem. A small fictional library named `loom` gives every planner exactly the same signatures. We score the proposed Python expression and expected value or exception **before any project code runs**. An answer must match the reference expression tree and typed result. Missing, wrong and unsupported answers count separately. A declined answer can still leave a proposed call to explore.

These are synthetic diagnostics. They cannot measure GitHub success, execution reliability or how many developers would keep a test. All four sets informed the current app.

## What happened before tuning

On [80 new examples](../benchmarks/grounding/controls/claims/reports.json), v9 got 22 of 40 supported answers right, missed 15 and chose three wrong answers. It also asserted results on five of 40 examples labeled unsupported. A [review step](../workbench/answer_review.py) added after looking at these errors removed the three wrong answers and four unsupported assertions. Correct answers stayed at 22.

We then froze that version. A separate AI author wrote [30 pairs](../benchmarks/grounding/editor/confirmation/pairs.json), each containing one supported and one unsupported report. A second AI reader [checked the labels](../benchmarks/grounding/editor/confirmation/validation.json) before predictions. The [frozen design](editor-trial-plan.md) gave both v9 and its first review step 21 correct, nine missed, no wrong answers and one unsupported answer. They got both members right on **20 of 30 pairs**. This check exposed a remaining failure.

For example, in [cx-003](../benchmarks/grounding/editor/confirmation/reports.json) a reporter originally expected `14` and observed `17`. The next sentence withdraws `14` because it came from last year's sheet. The first review step kept `14`. The app now leaves the answer open. It also recognizes more explicit results in tables, named values, exceptions and console output.

## Rerunning all known examples

We ran the reviewed v9 planner, first without the local model and then with it. We then ran the revised v10 reader on every example, with the model off and on. It matched the saved results in both modes. All versions saw the same inputs. Each got one attempt with a limit of four calls to the model. Full generation reproduced all eight [archived output files](../benchmarks/grounding/controls/application/), including the abstentions and call counts, byte for byte against a separate pass that reused model responses.

| Diagnostic | Supported | Correct with model | Correct without model | Declined by both on unsupported reports |
| --- | ---: | ---: | ---: | ---: |
| Initial examples | 40 | 34 | 8 | 50 / 50 |
| Additional examples | 30 | 26 | 13 | 30 / 30 |
| First independent set | 40 | 22 | 7 | 39 / 40 |
| Paired examples | 30 | 26 | 17 | 30 / 30 |
| **All known examples** | **140** | **108** | **45** | **149 / 150** |

Neither option asserted a wrong answer on the 140 supported cases. The model recovered 63 results beyond the 45 the rules found, and missed 32. On the last set, it got both members of 26 pairs right after tuning. The four remaining misses involve two conditional assignments, a copy followed by mutation and a nested set. The reader does not guess how those programs evaluated.

Both options failed the same negative reference, `hc-014`. The reporter accepts either `None` or `'?'` and explicitly checks that the return value is not `False`. The generated test checks that narrow predicate, while the reference requires no answer. We kept the original label and the penalty. A full value would have been unjustified.

## Audit locally

From the project root, score the stored predictions. The first two commands need no inference.

```sh
python3.12 -EsBS -m benchmarks.grounding.app_controls
python3.12 -EsBS -m unittest tests.test_app_controls tests.test_editor_trial
python3.12 -EsBS -m benchmarks.grounding.app_controls --current --mode literal --run
python3.12 -EsBS -m benchmarks.grounding.app_controls --current --mode model --run
```

The final command needs the [on-device model](repository-lab.md). Both rerun commands compare the revised v10 reader against the reviewed v9 results and stop on drift. Omit `--current` to run the archived reader. The [scorer](../benchmarks/grounding/app_controls.py) rejects missing or repeated rows, out-of-order examples, excess calls and errors. The separate [GitHub study](test-drafting.md) also requires two independent AI judgments and an executed fail-to-pass test.
