# What the repository lab can reproduce

[Try the lab](repository-lab.md) · [Inspect an issue](repository-reproduction.md) · [Check the editor separately](editor-evaluation.md)

This page records the **original seven samples, through v4**. [From missing answers to runnable tests](test-drafting.md) traces the zero on the last 16, reruns the known reports and evaluates later readers on additional GitHub issues.

**The lab can find a useful input more often than it can tell you what the right answer should be.** Seven samples cover **197 distinct public issues in 58 Python projects**. The cases were new to their respective trials. Some reports are several years old.

Of 878 scored entries, 870 were first attempts, including abstentions. Two reports in group A (A31 and A57) were withheld before any of the four methods ran. Those eight entries count as misses.

On a mixed queue of 72 reports, the original planner produced **10 relevant, repeatable operations**. Five showed a reported symptom. In a separate set of 16 tightly specified transformations, v4 detected six relevant changes. **It predicted zero complete fail-to-pass tests in that group.** A developer still has to inspect the operation and may need to supply the intended result.

![A local comparison of the five planners, with the case browser and primary outcome](images/repository-evaluation.png)

## Three things you can verify yourself

| Case | What a first proposal established | What needed more information |
| --- | --- | --- |
| **E11** · [Marshmallow #2869](https://github.com/marshmallow-code/marshmallow/issues/2869) | With no choices and one label, `list(OneOf(choices=[], labels=['extra']).options())` should return `[]`. The old revision yields `[('', 'extra')]`. The test fails there and passes after the merge. | All five methods predicted this result and matched the upstream assertion. The model has no demonstrated advantage on this case. |
| **F02** · [TOMLKit #737](https://github.com/python-poetry/tomlkit/issues/737) | A round trip lost a space. Expand **Text difference** to inspect the character at the first differing index. | v3 did not predict a complete test. The saved assertion uses the later output. A subsequent editor exercise demonstrates the newer preservation rule. |
| **G02** · [num2words #346](https://github.com/savoirfairelinux/num2words/issues/346) | The Turkish word for zero changed from an empty string to `'sıfır'`. | The original v4 decision left the expected value open. The current paired exercise fills in the requested word from a labelled example. The separate simplified version lets you try supplying the answer. The original receipt remains a later characterization. |

Use **Repository lab → GitHub cases**. The stored case tests are bound to exact source and result digests. The three editable reports are short teaching examples written after scoring. They never change the archived answer. The [replay instructions](repository-reproduction.md) include the first-time source download and a command to check the evidence offline.

## What counts as success?

Each planner received the report and read-only access to a bounded source index. The model comparisons used the same pinned on-device Qwen3 4B weights and inference budget. Each group also included a deterministic control.

In [A–C](repository-trial-plan.md#four-arms), the agents shared retrieval and call validation. Only Still Broken? could select numbered examples with arguments already bound to function signatures. Starting in [group D](observation-trial-plan.md), the [restricted adapters](agent-adapters.md) for Aider 0.86.2 and mini-SWE-agent 3.1.0 also received the current planner’s examples. These comparisons do not evaluate autonomous repair or unrestricted coding agents.

For a linked fix, the starting source is the merge’s first parent. Predictions were saved before exposing later code or observations. Two blinded AI reviewers independently judged relevance and expectation support. A separate pass considered whether the reported symptom was actually visible. Equivalent proposals share a judgment and a measurement. These are AI judgments and may be wrong.

1. **Proposed** means an operation was selected. **Expected** means the planner also predicted a value or exception.
2. **Stable** requires matching observations in two isolated runs per revision. An import failure, unsupported output or inconsistent result earns no credit.
3. **Relevant change** requires a supported operation and a stable difference. **Symptom** also requires agreement that the reporter’s failure was visible.
4. **Predicted fail → pass** is the primary test in D–G. Both reviewers must support the operation and the specific expectation. The generated `unittest` must independently fail for the predicted reason before the fix and pass after it, matching the observations.
5. A test built **after observing the fixed revision** characterizes that behavior. It can be useful for regression prevention. It earns zero forecast credit.

All methods retain every assigned report in their denominators. These groups have different eligibility rules and different software versions. A single pooled success rate would be misleading.

## Predicting the assertion on unseen cases

| Group | Method | Proposed | Expected | Stable | Relevant change | Symptom | Predicted fail → pass |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| D · 22 | Still Broken? v2 | 12 | 0 | 3 | 3 | 3 | 0 |
| D · 22 | Still Broken? v1 | 11 | 0 | 3 | 3 | 3 | 0 |
| D · 22 | Rules | 3 | 0 | 0 | 0 | 0 | 0 |
| D · 22 | mini-SWE-agent | 12 | 0 | 3 | 3 | 3 | 0 |
| D · 22 | Aider | 11 | 0 | 3 | 3 | 3 | 0 |
| E · 20 | Still Broken? v2 | 9 | 1 | 4 | 2 | 2 | 1 |
| E · 20 | Still Broken? v1 | 8 | 1 | 3 | 2 | 2 | 1 |
| E · 20 | Rules | 6 | 1 | 3 | 1 | 1 | 1 |
| E · 20 | mini-SWE-agent | 9 | 1 | 4 | 2 | 2 | 1 |
| E · 20 | Aider | 10 | 1 | 4 | 2 | 2 | 1 |
| F · 32 | Still Broken? v3 | 19 | 3 | 2 | 2 | 2 | 0 |
| F · 32 | Still Broken? v2 | 19 | 3 | 2 | 2 | 2 | 0 |
| F · 32 | Rules | 13 | 2 | 1 | 1 | 1 | 0 |
| F · 32 | mini-SWE-agent | 18 | 3 | 2 | 2 | 2 | 0 |
| F · 32 | Aider | 18 | 3 | 1 | 1 | 1 | 0 |
| G · 16 | Still Broken? v4 | 15 | 1 | 6 | 6 | 6 | 0 |
| G · 16 | Still Broken? v3 | 15 | 1 | 6 | 6 | 6 | 0 |
| G · 16 | Rules | 7 | 1 | 3 | 3 | 3 | 0 |
| G · 16 | mini-SWE-agent | 15 | 1 | 6 | 6 | 6 | 0 |
| G · 16 | Aider | 15 | 1 | 6 | 6 | 6 | 0 |

Across these four follow-ups, **only E11** earned prediction credit, and every method found it. The other reliable differences can guide investigation. They cannot tell a developer which output is correct. The benchmark page exposes every miss, disagreement, tool budget, pairing and per-issue evidence.

| Draw | Selection and stopping rule | Evidence |
| --- | --- | --- |
| D | 22 of 36 targeted. Usage examples from 11 previously unseen projects. | [Plan](observation-trial-plan.md) · [Selection](../benchmarks/followup/sampling/protocol.md) · [Cases](../benchmarks/followup/D/public.json) |
| E | 20 of 48 targeted. An explicit desired result in nine projects. | [Plan](observation-trial-plan.md) · [Selection](../benchmarks/followup/oracle/method.md) · [Cases](../benchmarks/followup/E/public.json) |
| F | 32 of 32 targeted. Self-contained examples with explicit expectations from 20 fresh projects. | [Plan](fit-trial-plan.md) · [Selection](../benchmarks/followup/precise/method.md) · [Cases](../benchmarks/followup/F/public.json) |
| G | 16 of 24 targeted. Exact transformations from ten projects. Eight issues came from five projects represented earlier. | [Plan](transform-trial-plan.md) · [Selection](../benchmarks/followup/structured/method.md) · [Cases](../benchmarks/followup/G/public.json) |

The narrowest sample required screening 3,107 pull requests. No cases were added to close the shortfall. Selection favors small, solved reports with upstream tests. Even an issue’s current body can contain edits made after a fix. Training exposure is unknown. These results cannot estimate performance across all Python software.

### Where v4 stopped

Fifteen of 16 G reports got an operation. Six ran stably, five encountered imports, four returned unsupported objects and one received no operation. All six measured changes showed a symptom. None of the six had an explicit expectation in the initial proposal. The one prediction elsewhere in this group lacked support because the report disputed the old check.

v4 used 17 model requests for the group with a median planning time of 1.61 seconds on this Mac. Rules alone proposed seven checks, three of which showed the symptom. The other model arms each reproduced the same six symptoms. v4 did not outperform the previous planner or either restricted framework in this trial.

### What changed after scoring

- **Environment.** [Generated version files](checkout-experiment.md) made seven previously blocked calls repeatable in a single checkout. [Pure Python wheels](wheel-experiment.md) recovered one more repeatable result on F. Its test passed on both sides. Both features are opt-in.
- **Observations.** A later [development replay](../benchmarks/followup/development.json) on 13 selected D–F cases produced 11 fail-to-pass tests. The selection included known changes. This measures whether the implementation can repeat those examples.
- **Expected result.** In a [development simulation](editor-evaluation.md), a second pass offered 12 answers on G. Trying all of them reproduced six previously known fail-to-pass checks. On 28 fresh GitHub reports with calls supplied, only one of 14 suggested answers matched both reviewers. I removed one-click adoption. The optional reader now only quotes report text.
- **Human value.** The [local study](developer-study.md) can compare time, correctness and unsafe recommendations on eight tasks. It has no participants yet. There is no time-saving estimate.

## Original evaluation

[Design](repository-trial-plan.md) · [Selection audit](repository-sample.md) · [Case summaries](../benchmarks/repository/public.json) · [Scoring records](../benchmarks/repository/records.json)

We collected 107 distinct GitHub issues. A contains the latest 12 unseen issues in each of six Python projects including questions and enhancement requests. Two reports were withheld and remain in the denominator. B and C contain issues that a maintainer linked to a merge with a corresponding regression check. B drew from the same repositories as A. C drew from ten additional repositories.

**A asks about triage.** An operation counts if it runs consistently, addresses the issue and any predicted result is supported. The checkout can already include the fix. **B and C ask about detection.** A relevant operation also has to yield different stable results across a merge. Neither criterion requires the planner to state the desired behavior. “Symptom” requires two further positive votes about the failure visible in the initial observation. A predicted fail → pass requires the correct expectation before execution.

| Group | Tool | Proposed | Stable | Met criterion | Symptom | Predicted fail → pass |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A · 72 | Still Broken? v1 | 29 | 13 | 10 | 5 | — |
| A · 72 | Literal parser | 12 | 6 | 5 | 2 | — |
| A · 72 | mini-SWE-agent | 18 | 9 | 7 | 3 | — |
| A · 72 | Aider | 20 | 10 | 8 | 4 | — |
| B · 10 | Still Broken? v1 | 2 | 2 | 1 | 1 | 0 |
| B · 10 | Literal parser | 2 | 2 | 1 | 1 | 0 |
| B · 10 | mini-SWE-agent | 1 | 1 | 0 | 0 | 0 |
| B · 10 | Aider | 1 | 1 | 0 | 0 | 0 |
| C · 25 | Still Broken? v1 | 10 | 4 | 2 | 1 | 0 |
| C · 25 | Literal parser | 3 | 0 | 0 | 0 | 0 |
| C · 25 | mini-SWE-agent | 7 | 3 | 1 | 1 | 0 |
| C · 25 | Aider | 7 | 3 | 1 | 1 | 0 |

A pairwise comparison on A gives Still Broken? 6 wins, 65 ties and 1 loss against the literal parser, 3/69/0 against mini-SWE-agent and 2/70/0 against Aider. For B and C the largest difference was two reports. The differences are small and most ties are shared misses. There is no evidence of a general advantage over a coding agent running its full tool set.

### Read three actual traces

- **A55** · [boltons #896](https://github.com/mahmoud/boltons/issues/896). A first proposal using `Stats.get_zscore` produced the reported symptom on one snapshot. There was no second snapshot in this evaluation. No fix claim is possible.
- **B01** · [more-itertools #1358](https://github.com/more-itertools/more-itertools/issues/1358). The same call to `random_product` distinguished the two revisions. Only a second test using the observed later output as the expected behavior failed and then passed.
- **C12** · [PyYAML #1013](https://github.com/yaml/pyyaml/issues/1013). A `safe_load` example exposed a changed result. Its downloadable v1 assertion also uses the newer result. It demonstrates a particular behavior change. The original agent received zero credit for predicting it.

The third linked change, [pyflakes #906](https://github.com/PyCQA/pyflakes/issues/906), illustrates the gap between a difference and a reproduction. Reviewers accepted the input but did not both confirm the reported symptom in the initial output. Three later-output tests across B and C repeated as fail → pass. They remain separate from predictions.

### Why the design changed

1. **Wasted tool turns.** In 51 of 107 cases the v1 planner stopped at the turn limit. In 43 of those it had four rejected actions. The revised planner offers numbered, pre-validated examples, stops after two consecutive rejected actions and can fall back to a single eligible example.
2. **Incomplete observations.** Calling a constructor is often only the first step. The [revised grammar](../workbench/compose.py) supports a bounded set of factory calls, methods, comparisons, indexing, projections and slices. It parses the expression and builds an operation from allowed syntax. It does not run a pasted Python program.
3. **Mistaking symptoms for specifications.** The revised [expectation resolver](intent.md) checks the chosen expression against assertions, related examples and explicitly stated outcomes. Unclear intent should leave the result open for a developer to specify.
4. **Checkout gaps.** Ten v1 checks in A encountered imports in `humanize` and three in C in `natsort`. An [optional version-file mode](checkout-support.md) helps when only generated package metadata is missing. All benchmark arms used strict snapshots. Native extensions and services remain out of scope.

We used selected A–C failures for development after the first trial closed. They cannot count as fresh evidence for a design they helped shape. The next trial uses two separate sets of previously unseen reports and a harder primary outcome.

### What retrieval actually contributed

On B, both keyword BM25 and hybrid search found the changed source and test file first on all ten cases. On C, BM25 found the changed source first on 17 of 25 and the test file on 19. The hybrid ranker found them on 16 and 14. Inside the first five results, both found the source on 24 and their test-file counts were 22 and 18 respectively. Only one of C’s changed assertions mapped to an earlier line. Exact test or line localization is much harder than hitting a relevant file. The hybrid ranker did not establish an advantage here.

### Resource use

The v1 planner made 307 local inference calls across A–C with 659,156 input and 17,165 output tokens, 243 rejected actions and 25 discarded model expectations. The table shows planning time on group A for this Mac. Initial model load and subsequent worker runs are excluded. Adapter startup is included.

| Group A | Median | p95 | Model calls | Input tokens | Output tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Still Broken? v1 | 6.34 s | 11.58 s | 195 | 404,744 | 10,328 |
| Literal parser | 21 ms | 28 ms | 0 | 0 | 0 |
| mini-SWE-agent | 7.35 s | 13.10 s | 207 | 422,000 | 11,261 |
| Aider | 7.88 s | 13.82 s | 200 | 422,863 | 11,165 |

In the first study, the reviewers assessed 45 distinct relevance items and 19 symptom items. They agreed on the paired categorical votes. A later review examined 13 unique upstream comparisons. Review decisions are correlated because AI reviewers can share training and reasoning patterns. A unanimous vote cannot establish what a maintainer would accept.
