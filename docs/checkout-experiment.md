# Can a generated version file unblock a source checkout?

**Seven calls produced repeatable observations after a small change to the execution environment.** All seven came from the same [humanize revision](https://github.com/python-humanize/humanize/tree/5455ef847853c62582bcb03092e85b042ab45ad8). This was a post-hoc setup diagnostic. The original benchmark scores are unchanged.

## Where the calls came from

Across groups A–E, Still Broken? made 62 first proposals for 149 reports. Of those proposals, 26 ran consistently, 20 hit package import failures, 13 produced unsupported outputs, two hit generic runtime errors and one yielded inconsistent results. These counts use the underlying worker attempts, including checks that reviewers rejected as irrelevant. They do not depend on the headline reason shown in the app.

I checked all **20 import failures** and both ambiguous runtime failures against the [version file policy](checkout-support.md). The two runtime failures are tracked separately because the worker suppresses tracebacks. Among 24 distinct revisions, only the humanize checkout qualified. None of the paired revisions qualified.

| Group | Import failures | Generic runtime failures | Eligible calls | Repeatable with support |
| --- | ---: | ---: | ---: | ---: |
| A | 10 | 0 | 10 | 7 |
| B | 0 | 0 | 0 | 0 |
| C | 3 | 0 | 0 | 0 |
| D | 5 | 1 | 0 | 0 |
| E | 2 | 1 | 0 | 0 |

## What changed

Each eligible call ran twice against the original archive, then twice with only the optional `--version-files` setting changed. All 40 attempts used fresh isolated macOS workers on CPython 3.12.14. The second setup supplies a synthetic `__version__ = "0+unknown"` in a temporary execution snapshot. Proposal identities, source hashes, arguments and expectations stayed fixed. No new model predictions, dependency installations or project edits were involved.

Every strict control matched the original import-failure receipt. With support, cases A13, A15, A16, A18, A20, A22 and A23 each returned the same typed value twice. A17, A21 and A24 reached generic runtime errors. Repeating the entire diagnostic reproduced the recorded statuses and digests.

Only five of the seven repeatable observations had positive input votes from both original AI reviewers. None had an expected result or a second revision. No new symptom votes were collected. This evidence supports a narrow setup improvement. It cannot establish issue reproduction, a verified fix, or how often the option helps other projects. To make a release or code decision, use authentic project metadata and rerun in strict mode.

## Verify the result

From the project root, check the [public record](../benchmarks/repository/checkout-study.json) against the three original ledgers. This verifies case membership, recorded attempt consistency and arithmetic. It requires neither a model nor a source checkout.

```sh
python3.12 -EsBS -m benchmarks.repository.checkout_study --check
python3.12 -EsBS -m unittest tests.test_checkout_study
```

A full replay requires the private first proposals, measurements and 24 pinned source trees from [the original trials](repository-reproduction.md). These files are omitted from the public bundle. The [audit script](../benchmarks/repository/checkout_study.py) checks the archived operation and receipt digests before execution. With the original local workspace restored, the command below explicitly authorizes repeating the eligible calls and compares the complete result to the saved diagnostic.

```sh
python3.12 -EsBS -m benchmarks.repository.checkout_study --run --workspace .work/flagship
```
