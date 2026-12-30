# How often does a public report fit a test?

**Eight of 50 Click issues had enough information to select a supported check.** Five of those eight described the same behavior. The local classifier and keyword rules each found seven of the eight. Evidence check found six and made one fewer false proposal.

This is a descriptive audit of one issue queue. The scope labels are judgments by an AI coding agent familiar with the project. No independent human reviewed them. Twenty-one issue IDs appeared in [earlier studies](evaluation.md), including seven of the eight eligible reports. These results cannot establish performance on unseen bugs.

## Decisions on the 50 reports

| Route | Proposed | Matched | False positives | Asked for context | Marked unsupported | Coverage | Precision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Evidence check | 7 | 6 | 1 | 5 | 38 | 6/50 · 12% | 6/7 · 85.7% |
| Local classifier | 9 | 7 | 2 | 4 | 37 | 7/50 · 14% | 7/9 · 77.8% |
| Keyword rules | 9 | 7 | 2 | 5 | 36 | 7/50 · 14% | 7/9 · 77.8% |

Coverage counts reports that received the intended operation. Precision uses only proposals as the denominator. A false positive means a proposed check for a report judged outside scope or in need of context. A different check proposed for an eligible report would count separately. There were no such cases. Both clarification and unsupported decisions are abstentions.

Evidence check abstained on 43 reports and matched 6/8 eligible operations. Each other route abstained on 41 and matched 7/8. Across all 50, including the distinction between the two abstention types, the decisions agreed with the labels 43 times for Evidence check, 45 for local and 44 for keywords. This audit scores **operation selection only**. It does not verify parameters, affected versions, test outcomes or whether maintainers agreed with a report.

## Where the routes failed

- All three selected a boolean flag test for [#2963](https://github.com/pallets/click/issues/2963). The issue concerns callback order. The option happens to be a flag, and its value alone cannot demonstrate that another parameter is available in time.
- All three declined [#3547](https://github.com/pallets/click/issues/3547). The report gives integer bounds for a float conversion, then contrasts a separate integer converter. The [shared scope check](../stillbroken/planner/_policy.py) treats that comparison as an incompatible operation.
- Evidence check asked about multiple options in [#3084](https://github.com/pallets/click/issues/3084). The narrative and the complete example use different option names. The declaration and example supply enough information to run the test.
- Local also proposed a flag test for [#3050](https://github.com/pallets/click/issues/3050). Keywords proposed an optional-value test for [#3054](https://github.com/pallets/click/issues/3054). Both complaints concern the type of an omitted flag’s value.

The trade-off is visible here. Adding the evidence review removed one false proposal relative to local, and it also lost one useful proposal. A worthwhile next test would distinguish incidental comparison APIs from the failing call before changing how many proposals the tool makes.

## What the sample contains

The issue numbers come from the project’s December 2026 research notes. The [public search](https://github.com/pallets/click/issues?q=is%3Aissue%20is%3Aclosed%20label%3Aparsing%20created%3A2025-01-01..2026-12-27%20sort%3Acreated-desc) selects closed issues with the parsing label created from January 1, 2025 through December 27, 2026, newest first. The first 50 include requests for enhancements and downstream integration problems. Open issues and other labels fall outside the sample.

One anonymous GitHub API search returned all 50 original IDs on December 28, 2026 UTC. For each issue the agent reviewed only its title and body. The review excluded comments, linked reports, screenshots and the resolution. Internal links in the body remained plain text. No example code ran.

| Scope judgment | Reports | Criterion |
| --- | ---: | --- |
| Ready | 8 | One supported operation tests the stated symptom without inventing a material condition. |
| Needs context | 2 | The text leaves the relevant failing call unclear. |
| Outside scope | 40 | The described behavior requires another check, even where the report is detailed. |

The eligible reports cover optional values ([#3084](https://github.com/pallets/click/issues/3084), [#3085](https://github.com/pallets/click/issues/3085), [#3130](https://github.com/pallets/click/issues/3130), [#3163](https://github.com/pallets/click/issues/3163), [#3336](https://github.com/pallets/click/issues/3336)), captured error output ([#2926](https://github.com/pallets/click/issues/2926)), parameter source during conversion ([#3458](https://github.com/pallets/click/issues/3458)) and float clamping ([#3547](https://github.com/pallets/click/issues/3547)). No report qualified for the supplied boolean flag test. [#3185](https://github.com/pallets/click/issues/3185) needs the linked example used in the product demo. [#2984](https://github.com/pallets/click/issues/2984) needs a failing Click operation from a downstream project.

The original study used 14 of these IDs across its primary, development and variant splits. The second study used four more and final validation used another three. The [archive](../benchmarks/field-results.json) lists those intersections. Of the **29 remaining IDs**, only #3085 qualified and its symptom repeats an earlier one. All three routes found it. Evidence check and keywords each made one other proposal, and local made two. All those extra proposals were false positives.

## Reproduce the audit

The agent froze the labels and short reasons at 04:56:15 UTC, before the first field predictions at 04:57:11 UTC. The project had already used several source reports during development. The models and policy stayed frozen throughout. Each route received the same normalized input with the package set to Click, using [the public import format](../stillbroken/intake.py). Input hashes use SHA-256 over the UTF-8 bytes of the trimmed title and body joined by a blank line. The record contains issue numbers, hashes, labels, reasons, route decisions and request metadata. It excludes reporter profiles and raw report text.

Run the [offline verifier](../benchmarks/field.py) and [tests](../tests/test_field.py) from the checkout.

```sh
python3 -m benchmarks.field --check
python3 -m unittest discover -s tests -p 'test_field.py'
```

The verifier checks the label digest, source fingerprints, issue list, prediction archive and arithmetic. Raw inputs are absent, so an offline run cannot repeat inference on the public reports. During the audit a second pass over the original temporary inputs reproduced all 150 decisions. Those temporary inputs were then removed.

To opt into a public read-only comparison, run the following command.

```sh
python3 -m benchmarks.field --refresh
```

This makes one search request and can fetch up to six missing original IDs individually if rate limits allow. It uses no credentials, follows no issue links and keeps inputs in memory. Only matching hashes go through the frozen planners. Changed text, missing issues and different route decisions are reported separately. The command leaves the archive untouched. Exit code 0 means the comparison matched, 1 flags a difference or unavailable input, and 2 signals a verification or request failure.
