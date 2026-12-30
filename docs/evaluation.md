# How Still Broken? is evaluated

A maintainer needs two answers. Did the [planner](planner.md) choose the right check and inputs? Did the [runner](runner.md) distinguish affected releases from usable ones? This project measures them separately.

This page documents the first three studies. “Final validation” is the name of the last set in that series. The later [Claim check challenge](claim-check.md) and [test search experiments](test-search.md) have separate selection rules, data and denominators. A post-study preflight can also withhold a proposal that was counted as ready here. The scripts below reproduce the original scores.

The three studies contain 190 distinct reports, including 82 unique GitHub issue summaries and 108 synthetic examples. Development cases, repeated operations and matched controls have different roles. There is no combined accuracy score. Start with the [final study design and commands](#final-study-design), [the two earlier trials](#second-study-of-40-new-reports) or [the metric definitions](#read-the-measures).

## Release decision

**The local classifier (`pa-tfidf-2`) remains the default in review-only mode.** [The criteria recorded before the final trial](selection.md) allow at most two ready proposals on 40 reports that need clarification or are outside the catalog. None of the three planners cleared that limit. [Evidence check](guard.md) produced the most correct plans and had the highest measured plan precision, but still offered four checks that should have been withheld.

| Final validation | Exact plans on supported reports | All proposals | Plan precision | False ready | Routing | Strict |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Evidence check | 20/20 | 24/60 | 83.3% | 4/40 | 56/60 | 49/60 |
| Local classifier | 19/20 | 27/60 | 70.4% | 7/40 | 53/60 | 43/60 |
| Rules | 18/20 | 22/60 | 81.8% | 3/40 | 56/60 | 44/60 |

[Every decision and disagreement](../benchmarks/validation-results.json) is available for inspection. The denominator matters. Evidence check got all 20 supported requests exactly right, yet four of its 24 ready proposals would have tested something the reporter did not ask for. The rules withheld one legitimate check. Both standalone planners also chose the wrong collection length on a negative-index example.

Three false proposals occurred in **all three modes**.

- [A Click confirmation prompt](https://github.com/pallets/click/issues/1992) lost its yes/no hint. Reading the flag value alone cannot verify how a prompt appears.
- One synthetic report needed a literal dotted field name. A simple field check could silently select a different key.
- Another requested a test for sampling bias. Checking the number of returned items says nothing about the probability of choosing each item.

Evidence check also offered a test on an incomplete field report without knowing which method failed. On each of the three shared mistakes, the planners agreed on the same operation, inputs and version. The product shows those details and the controls for review before running a custom report.

Evidence check routed 21/22 public summaries and 35/38 synthetic inputs correctly. Only two public summaries were supported. Eighteen of the 20 supported examples were synthetic, so the exact-plan result is especially sensitive to how those cases were written. All three offline modes returned a valid decision on every report.

### Local latency

[Measured on macOS 27.3, arm64 and CPython 3.12.14](../benchmarks/validation-timings.json), five shuffled rounds over the same 60 reports produced 300 timings per mode. Evidence check ran first and took 53.2 ms after imports, including initialization of the shared local classifier. The following figures describe warm calls.

| Operation | Median | p95 |
| --- | ---: | ---: |
| Evidence check | 0.438 ms | 0.684 ms |
| Local classifier | 0.322 ms | 0.495 ms |
| Rules | 0.060 ms | 0.116 ms |
| Release matrix, 100 timed observations | 140.0 ms | 158.7 ms |

The matrix timing includes worker startup and internal repetitions with the wheels already present. Browser rendering, fetching issues and downloading dependencies are excluded.

### Final study design

[The final set](../benchmarks/validation.json) contains 60 new inputs. Its prompts and gold labels stayed outside the project’s regular source tree until the developer froze Evidence check. The author of this set knew how the earlier planners had failed. The developer of Evidence check could use both earlier studies as development data. Their figures therefore describe historical performance of the standalone planners. They cannot serve as independent tests of the new mode.

Of the 60 inputs, 22 are original summaries of previously unused public issues, and 38 are synthetic. Two public summaries and 18 synthetic inputs are supported. The other 40 consist of 26 out-of-scope requests and 14 incomplete or competing requests. Code fragments and log excerpts are text. Every planner receives the same text and catalog, with no package hint. No source URL, issue number, evaluation label or expected parameters reach a planner.

One public example isolates [a single array lookup from a larger JSONPath comparison](https://github.com/jsonpath-ng/jsonpath-ng/issues/88). Another [Click report concerns a release outside the tested matrix](https://github.com/pallets/click/issues/2140). A correct planner preserves that version. The right decision is inconclusive because the requested release was never run. Nearby unsupported tasks include [a flag controlled by an environment variable](https://github.com/pallets/click/issues/2961) and [updating through a null branch](https://github.com/jsonpath-ng/jsonpath-ng/issues/47).

Each known operation occurs twice among supported cases. The two descriptions share a family. The evaluation counts decisions, with 50 family IDs across 60 rows. Those rows are correlated. A single change moves supported recall by five percentage points. The initial and second studies used the same catalog, and the new prompts were selected to span difficult cases. These results describe this fixed collection of reports. They do not estimate error rates on incoming issues.

**Plan precision** divides exactly correct supported plans by all ready proposals. **Coverage** divides proposals by all reports. **Supported coverage** divides correct operation selections by all supported reports. **Exact recall** counts supported reports with the correct operation, approved parameters and reported version. An always-decline planner scores 40/60 on routing and has zero coverage. Its plan precision is undefined.

The [release reference](../benchmarks/validation-references.json) was prepared before evaluating the guard. Public functions were invoked twice on each pinned version in separate Python processes with two sets of inputs. Each set covers all ten operations. All 100 release rows, 140 symptom checks and 151 controls matched the references. The 20 resulting decisions comprise 12 verified candidates, five reproductions still present, two passing examples and one inconclusive report. This verifies the reference plans. The [end-to-end replay](../benchmarks/validation-replay-results.json) grants each planner credit only when its own approved plan matches exactly.

```sh
python3 -m benchmarks.validation --check
python3 -m benchmarks.validation --output .work/validation-candidate.json
python3 -m benchmarks.replay --dataset validation --output .work/validation-replay.json
python3 -m benchmarks.timings --dataset validation --rounds 5 --replay
```

The first two commands need only the standard library. The replay and optional timing of release matrices require the local wheels described below. To reproduce training and decisions from before the guard was developed, follow the separate original-planner instructions. Once this final set informs a change, treat it as regression data and collect fresh cases for the next independent comparison.

## Second study of 40 new reports

**Rules had the highest routing score in this trial.** Both revised standalone planners selected the correct operation in all ten supported cases. Both returned the exact plan, including inputs and reported release, six times. The [independent replay](../benchmarks/holdout-replay-results.json) matched all ten reference matrices. A maintainer still needs to review what will be tested.

| Same 40 inputs | Routing | Strict | Offered an unrelated check | Correctly asked for details | Both sides of a control pair routed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original local | 33/40 | 20/40 | 7/30 | 9/10 | 5/10 |
| Revised local | 36/40 | 24/40 | 4/30 | 4/10 | 10/10 |
| Original rules | 35/40 | 17/40 | 5/30 | 9/10 | 6/10 |
| Revised rules | 38/40 | 25/40 | 2/30 | 2/10 | 10/10 |
| Apple system model with revised planner | 32/40 | 21/40 | 2/30 | 4/10 | 6/10 |

The final column uses 20 separate matched controls. Both revised offline planners were fully correct on eight of those ten pairs. On the 40 primary inputs, the revised local model fixed four previous routing errors and introduced one. It improved nine strict decisions and lost five. Both offline planners share changes to extraction and scope checks, so a change between versions cannot be attributed solely to the classifier.

The [recorded Apple run](../benchmarks/holdout-device.json) selected five of ten supported operations and supplied two exact plans. One request, `search-unknown`, returned no usable plan. It remains in the denominator and receives zero credit. The structured archive does not establish a cause for the error. The Apple figures describe one run on macOS 27.3. Repeated model calls could give different decisions.

On the 22 public summaries, the revised local model routed 18 correctly and the rules routed 20 correctly. On the 18 synthetic primary inputs both routed all 18 correctly. The strict scores reveal different tradeoffs. The local model recognized four of ten requests needing clarification, twice as many as the rules. The rules correctly identified 17 of 20 unsupported requests, compared with 14 for the local model. The remaining misses involve the reported release and inputs.

| Supported case | Required detail | Both offline planners returned |
| --- | --- | --- |
| [Optional name in Click](https://github.com/pallets/click/issues/3163) | 8.3.0 fails after 8.2.0 worked | No reported release |
| Zero-length sample | Five input values | The default length of three |
| Index before the start | The first invalid position, `-4` | A valid control, `-1` |
| Update on a list | Check the list only | Check both list and string |

Agreement is a weak safeguard here. Both revised offline planners offered the wrong operation for [a recursive filter with a misplaced path](https://github.com/jsonpath-ng/jsonpath-ng/issues/188) and [several flags sharing one default](https://github.com/pallets/click/issues/3071). They also shared the four detail errors above. The practical response is to inspect the approvable operation, selected inputs, release and controls, even when two planners agree.

## What the first trial exposed

The first model trained on 212 synthetic examples. On the initial 36 primary reports, it selected the right operation for all six supported requests. Only five of those selections included the correct inputs. On [one negative indexing report](https://github.com/jsonpath-ng/jsonpath-ng/issues/203), it picked the valid index `-1` instead of the failing index `-2`. Running the chosen plan could have missed a real issue.

| First trial | Right operation | Correct abstention | Offered wrong check | Routing | Strict |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local model | 6/6 | 27/30 | 3 | 33/36 | 13/36 |
| Rules | 6/6 | 25/30 | 5 | 31/36 | 14/36 |
| Apple system model | 2/6 | 27/30 | 3 | 29/36 | 19/36 |

The strict count reveals a second problem. Of 24 unsupported requests, the local planner asked 17 unnecessary follow-up questions, recognized four as out of scope and offered three unrelated operations. It also dismissed two incomplete reports that needed a question. The device planner made fewer exact disposition errors, yet missed four of the six supported operations. Either count in isolation would give a misleading impression.

The [first archive](../benchmarks/archive/v1.json) preserves every structured decision, model metadata, source-file hashes, timing measurements and counts. The planner developer received aggregate feedback before the next iteration. Subsequent scores on the same 70 prompts are regression checks. A second set was written separately and frozen before evaluating the revised model. Its author knew which mistakes occurred in the first trial. The second trial deliberately stresses those problems.

The revised local model uses 300 training examples. On the original 36 primary cases its strict score rose from 13 to 23, while routing fell from 33 to 31. It now withheld two checks that had previously been selected correctly. This regression remains visible alongside the new results. [Archived decisions on the new prompts](../benchmarks/archive/v1-holdout.json) make direct version comparisons possible without folding the original prompts into the new study.

## Reproduce the two earlier studies

Run from the project root with Python 3.11 or newer. The first group uses only the Python standard library and the shipped local classifier. It does not install packages or call a provider.

```sh
python3 -m benchmarks.run --dataset holdout --check
python3 -m benchmarks.run --dataset holdout --split eval --output .work/candidate.json
python3 -m benchmarks.run --check
python3 -m benchmarks.history --check
python3 -m benchmarks.history --dataset holdout --compare --output .work/changes.json
python3 -m unittest discover -s tests -p 'test_benchmarks*.py'
```

The default console report displays raw counts. The [new cases](../benchmarks/holdout-results.json) and [original cases](../benchmarks/results.json) each record inputs, labels, decisions and disagreements. The CLI keeps the original dataset as its default. Pass `--dataset holdout` for the second trial. To refresh a snapshot after inspecting a new candidate, replace `--check` with `--write`. An inference error blocks the refresh.

Use `benchmarks.history --check` to rebuild scores from archived decisions without model inference. Add `--output .work/initial.json` to inspect every row. The `--compare` option lists gained and lost cases separately. It requires the same catalog, case IDs, prompts and labels for each side. The new study includes the archived local planner and rules for a direct comparison. There is no first-version Apple measurement on those new inputs.

The second group needs [the pinned public wheels](runner.md). If the checksums already verify, skip the download. Each test runs on local package files.

```sh
python3 scripts/fetch_wheels.py
python3 scripts/fetch_wheels.py --verify-only
python3 -m benchmarks.replay --dataset holdout --output .work/replay-holdout.json
python3 -m benchmarks.replay --output .work/replay.json
```

Use `--runner-only` to check release behavior without scoring the planner. Use `--archived-device` to include recorded Apple choices against newly measured releases without invoking a provider. A changed release result, missing control or wrong decision makes the replay command fail. Planner misses appear separately in the output. They do not turn a successfully measured release into a failed environment.

### Rerun the original planner

To retrain the original local classifier and compare its predictions with both archives, use the [v1 source patch](../benchmarks/archive/planner-v1.patch) on a temporary copy of the shipped source. These commands use a POSIX shell and `patch`. Leave the working project unchanged.

```sh
mkdir -p .work
copy_dir="$(mktemp -d .work/v1.XXXXXX)"
cp -R stillbroken benchmarks "$copy_dir/"
(
    cd "$copy_dir" &&
    patch -E -p1 < benchmarks/archive/planner-v1.patch &&
    python3 -m benchmarks.history --reproduce &&
    python3 -m benchmarks.history --dataset holdout --reproduce
)
```

The commands verify the original planner file hashes and catalog before checking 140 original and 120 new offline decisions. Apple figures displayed by the history command come from the measured archive. This process does not invoke the Apple model. The temporary copy can be discarded afterwards.

## New reports and paired controls

The [second dataset](../benchmarks/holdout.json) has 40 primary reports. Each is new text. Its 22 public issues opened between May 2024 and November 2026. None of their URLs appear in the first study. The dataset records how each label was chosen.

| Expected action | Public summaries | Synthetic | What justifies the action |
| --- | ---: | ---: | --- |
| Ready | 2 | 8 | A single approved operation can represent the reported behavior and inputs. |
| Clarify | 0 | 10 | Missing context or two concurrent issues prevent a single justified plan. |
| Unsupported | 20 | 0 | The requested operation is known and outside the catalog. More detail about the same operation would not make the check appropriate. |

The two public supported reports concern [a supplied boolean switch](https://github.com/pallets/click/issues/2914) and [a bare option taking a text value](https://github.com/pallets/click/issues/3163). The eight synthetic positives deliberately vary parameters, code fragments, version references and the order of failing and passing examples. One difficult near miss asks about [Click losing an option's source in a delegated command](https://github.com/pallets/click/issues/2753). Only source lookup during type conversion has a corresponding check. Another [negative value](https://github.com/pallets/click/issues/2871) is parsed as a new option even though the bare option works. A test of the bare invocation cannot answer that report.

All ten supported operations are familiar to the product. The `overlap` field links reports to a related initial family where applicable. The terminology in a new unsupported report may still overlap with supported operations. Family counts describe the cases selected for a given study. Adding the family counts across studies would count familiar operations again.

An additional 20 synthetic requests form **ten pairs**, one for each operation. Each pair keeps much of the language constant while changing a condition that determines whether the test applies. For instance, a single negative array index becomes a slice endpoint, or a nonzero exit becomes a successful exit. The `pair` IDs are reciprocal. The paired routing score requires both decisions to be correct. A planner that always abstains gets half the individual routes and zero pairs. The stricter score also requires the exact disposition, inputs and version. These rows stay outside the 40 primary reports.

## Original reports and development examples

[The case file](../benchmarks/cases.json) records the source of each report, an original summary, its disposition and a reason. Only the text and public catalog reach the planner. It receives no issue number, source URL, expected status, expected parameters, ground-truth release behavior or hidden package hint. The text itself can mention the package and release. Neither benchmark calls GitHub at scoring time.

| Group | Rows | Included | How to use it |
| --- | ---: | --- | --- |
| Primary (`eval`) | 36 | 30 GitHub issue summaries plus 6 incomplete synthetic requests | Compare planners on one report per family. |
| Development (`dev`) | 4 | 3 GitHub issue summaries and 1 synthetic example based on an existing contribution | Check known examples while building. |
| Variants (`variants`) | 30 | 10 paraphrases, 10 changes of inputs, 5 related issue summaries and 5 difficult controls | Check stability and the handling of unusual requests. |

The 30 public issues in the primary group come from [Click](https://github.com/pallets/click/issues), [jsonpath-ng](https://github.com/jsonpath-ng/jsonpath-ng/issues) and [pydash](https://github.com/dgilland/pydash/issues). They opened between August 2024 and December 2026. Their summaries were written from titles and issue descriptions available in December 2026. Those descriptions may have been edited since filing. Later discussion, PRs and resolution labels were excluded from the input. A report can describe a testable symptom without establishing the intended library behavior. The labels concern the check that fits the complaint.

The primary set deliberately includes 14 similar but incompatible reports and 10 other unsupported requests. For example, a [Click command that unexpectedly exits while reading stdin](https://github.com/pallets/click/issues/2939) is materially different from a [deliberate exit that loses stderr](https://github.com/pallets/click/issues/2926). A text match on `CliRunner`, `exit` and `stderr` alone cannot resolve that distinction. The six incomplete synthetic cases need a follow-up question. This leaves six primary cases with a supported check.

The four known development tasks cover [field operations](https://github.com/jsonpath-ng/jsonpath-ng/issues/104), [typed switches](https://github.com/pallets/click/issues/2897), [optional values](https://github.com/pallets/click/issues/3130) and [zero-length samples](https://github.com/dgilland/pydash/pull/278). The last originated from a pull request, so its report is marked synthetic. Repeated reports about the same operation stay together. For instance [#3084](https://github.com/pallets/click/issues/3084), [#3130](https://github.com/pallets/click/issues/3130), [#3185](https://github.com/pallets/click/issues/3185) and [#3336](https://github.com/pallets/click/issues/3336) share a family. The variation based on #3185 deliberately omits linked details to test whether the planner asks for them.

The planner and the benchmark were authored separately. The planner knows the available families and learns from examples of those operations. The initial evaluation wording and labels were kept separate during planner development. This is a test of generalization to descriptions of **known operations**. It cannot establish performance on unseen libraries, future traffic or arbitrary source code. After publication, treat any case used to improve the model as a regression test and collect fresh cases for new claims.

## Read the measures

- **Supported recall** counts how often the expected operation is selected across all supported requests.
- **Correct abstention** counts `clarify` or `unsupported` when execution should be withheld. A false ready response offers an operation on a request that should have stopped. An error counts as a miss, never a successful abstention.
- **Routing** credits a correctly chosen operation or correct abstention. The stricter measure additionally distinguishes a clarification request from an unsupported feature, verifies the normalized parameters and checks the reported package version on supported cases. Missing parameters take the same approved defaults the runner would apply. Unsupported outcomes do not get parameter or version credit.
- **Balanced accuracy** gives equal weight to supported recall and correct abstention. It is undefined when a group has no positive or no negative cases. Always abstaining would earn 30/36 routing matches in the initial trial and 30/40 in the new trial. Its balanced accuracy is 50% in both.
- **Ready precision** divides correctly chosen operations by all ready responses. This describes operation selection. A correctly selected test can still have the wrong inputs.
- **Parameter and version counts** each use all supported cases as denominator. A missed operation fails both checks. A release number is expected only when the report identifies a stable package version with three numeric components. A Python version, development build or branch does not qualify.

The rules and local classifier share extraction and safety checks. The optional device planner also uses shared extraction after it selects a task. Each receives the same public input. A single extra correct selection changes primary supported recall by about 17 percentage points in the initial set and 10 points in the second. The public examples were selected for coverage, so the resulting fractions do not estimate production error rates.

## What the earlier replays verify

[The original reference](../benchmarks/references.json) and [second reference](../benchmarks/holdout-references.json) specify expected assertions, failed symptom IDs, yanked status and the first eligible candidate among the tested releases. These expectations were checked by invoking the public APIs directly in separate Python 3.12.14 interpreters on macOS. Each of the 23 pinned package versions was checked twice for each set of inputs. The independent scripts used the same pinned artifacts without importing the runner. They provided a second implementation of each example, with inputs such as a boolean command with two switches and a direct `sys.stderr.write` before raising `SystemExit`. This validates the behavior of specified checks. It does not independently certify that the product covers every aspect of a report.

Each replay compares 50 rows across 10 supported reports. Each row is one operation against one release. Some releases appear in several rows. The original examples need 85 symptom checks and 83 controls. Different parameters in the new reports call for 70 symptoms and 78 controls. Repeating a check three times detects inconsistent results without adding cases to the denominator. A missing check, changed assertion, failed control or unexpected setup error is a mismatch. Known failures must also produce the expected wrong value or Python exception class. For example, a new `TypeError` where an older release raised `IndexError` would invalidate the result even though the check still failed.

For end-to-end scoring, the planner must return the exact approved probe, normalized inputs and version before a matching matrix and decision earn credit. All models with that exact plan share the measured result. A missed or altered plan gets zero credit even though the reference plan runs separately to isolate runner failures. No unrestricted or model-generated code is executed.

The original replay has seven additional policy checks using the same jsonpath-ng observations. They restrict the tested history to a partial fix, leave only a withdrawn passing release, apply a Python 3.10 compatibility constraint, withhold all failing observations, name an untested release, name a release that passed and deliberately corrupt a control. None should produce an upgrade suggestion. These counterfactuals do not count as additional issue reports.

## Earlier timing measurements

Run this in a fresh interpreter to separate the first call from warm planning.

```sh
python3 -m benchmarks.timings --dataset holdout --rounds 5 --replay --output .work/timings.json
```

The tool reports the first call on a development example after imports, including any lazy model initialization. It then shuffles the primary reports with a fixed seed and alternates which planner runs first. Each round contributes one call per mode per report. The median and nearest-rank p95 measure elapsed time inside `plan`, excluding the browser, GitHub fetches and HTTP handling. The optional release measurement times a whole matrix for each supported primary case, including worker startup and all internal repeats, with local wheels already present. A failed reference comparison invalidates the measurement.

Both offline planners make zero paid inference calls. The timings still depend on CPU, runtime, caches and concurrent load. Compare runs on the same machine. Repeated observations improve latency estimates without increasing evaluation coverage.

The first trial ran on macOS 27.3, arm64, CPython 3.12.14. The local planner took 40.7 ms for its first call after imports. Across 180 warm calls per mode, the local median and p95 were 0.302 and 0.515 ms. The rules took 0.036 and 0.118 ms. Across 30 measured matrices, the median was 152.7 ms and p95 was 166.5 ms.

The [second timing run](../benchmarks/holdout-timings.json) used the same environment. The first local plan took 54.2 ms. Across 200 warm calls per mode, the local median and p95 were 0.346 and 0.545 ms. The rules took 0.065 and 0.122 ms. Across 50 matrices, the median was 157.3 ms and p95 was 172.9 ms. The prompt mix differs from the first run.

## Optional model comparisons

The default report uses the offline classifier and keyword rules. Additional modes write separate reports. The device option requires a configured local Apple reviewer. The LLM option sends one selected report per call to the configured endpoint and can incur provider charges.

```sh
python3 -m benchmarks.run --include-device --split eval --output .work/device.json
python3 -m benchmarks.run --include-llm --split eval --output .work/provider.json
```

A missing provider, malformed response or execution exception never earns credit for safely declining a task. If a run has errors, keep the partial output and report the count. Before comparing runs, confirm matching dataset and catalog hashes, record the model and runtime versions, and keep the split fixed. Repeat variable model runs, then describe the range of results per case. Repeated calls on a single prompt are correlated observations.

To archive a complete device run for the app, omit `--split`. Review any errors in the first command before replacing the existing snapshot.

```sh
python3 -m benchmarks.run --include-device --dataset holdout --output .work/device-eval.json
python3 -m benchmarks.device --dataset holdout .work/device-eval.json
python3 -m benchmarks.device --dataset holdout --check
```

Omit `--dataset holdout` on all three lines to use the original reports. The archive keeps structured decisions, a UTC timestamp, system version, architecture, Python version, engine name, planner version and dataset and catalog hashes. The app verifies the identities of the cases and recomputes the device metrics from the decisions. Missing or incompatible device results leave the offline comparison available. The final verification command runs without model access on any supported platform. It confirms compatibility with the offline benchmark, without rerunning device inference.

## Limits and the next experiment

These measurements do not show that maintainers work faster, that a reply is useful, or that an upgrade is safe in an untested application. A pilot could alternate manual and assisted review across new reports, time each decision, then ask an independent maintainer to judge whether the test preserved the failure. Track incorrect dismissals of live bugs, follow-up requests, accepted recommendations and review time. Stop treating faster responses as an improvement if reviewers miss more active bugs.
