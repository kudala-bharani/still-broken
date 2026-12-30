# How the reports entered the evaluation

Each folder holds the selection plan, the roster counts, the ordered list of admitted issues and the revision chosen before each fix. A project's screening count measures how much history the curator inspected. It is **not** the number of issues on which the agent tried to write a test. Only reports admitted under that sample's rules enter the test denominator.

| Sample | Selection method | Target | Selected | Evidence |
| --- | --- | ---: | ---: | --- |
| G | Original transformations | 24 | 16 | [Plan](G/protocol.md) · [Selection](G/method.md) · [Issues](G/manifest.json) |
| H | Linked fixes | 28 | 28 | [Plan](H/protocol.md) · [Selection](H/method.md) · [Issues](H/manifest.json) |
| I | More repositories | 32 | 14 | [Plan](I/protocol.md) · [Selection](I/method.md) · [Issues](I/manifest.json) |
| J | Replication | 32 | 20 | [Plan](J/protocol.md) · [Selection](J/method.md) · [Issues](J/manifest.json) |
| K | Issue search | 32 | 24 | [Plan](K/protocol.md) · [Selection](K/method.md) · [Issues](K/manifest.json) |
| L | Package profiles | 32 | 8 | [Plan](L/protocol.md) · [Selection](L/method.md) · [Issues](L/manifest.json) |
| M | Broad search, interrupted | 32 | 1 | [Plan](M/protocol.md) · [Counts](M/counts.json) · [Issues](M/manifest.json) |
| N | Continuation on a disjoint set | 32 | 25 | [Plan](N/protocol.md) · [Counts](N/counts.json) · [Issues](N/manifest.json) |
| O | Previously unseen projects | 20 | 20 | [Plan](O/protocol.md) · [Selection](O/method.md) · [Issues](O/manifest.json) |

K through M informed v10. N was a secondary comparison added during collection. For O the model, reader, roster and sampling rules were fixed before retrieving candidate fixes. Its 20 issues came from 13 projects. The [screening counts](O/accounting.json) include rejected candidates.

## What you can verify offline

From the [project root](../../../README.md), run the commands below. They require the packaged source and a supported CPython. They read local records without contacting GitHub or running any of the evaluated projects.

~~~sh
PYTHON="$(sh './Launch Still Broken.command' --python)"
"$PYTHON" -EsBS -m benchmarks.grounding.sample_proof
"$PYTHON" -IBS scripts/verified_drafts.py --json
~~~

1. `precommit.json` fingerprints the sampling protocol before selection. `freeze.json` fingerprints that commitment, the final manifest, the base revisions and the curator's evidence. The corresponding `seals.json` in each measured study identifies its selection archive.
2. The [selection checker](../sample_proof.py) follows those references for the primary trial and the latest displayed reader. It compares every issue number, text digest, repository and base commit in order. A report dropped after a failed import would change the manifest comparison. It checks recorded stage order and whether the prospective application was locked before selection finished.
3. The [scorecard](../../../scripts/verified_drafts.py) checks reviewed decisions against the standalone tests and receipts. It shows every sample separately. Each row retains missing sources, unsupported calls, disputed predictions and failed runs. A verified test is still evidence about one chosen input.

## What cannot be inferred

G through J helped develop the later reader. Their first results remain in the original ledgers. A high score on the familiar examples does not estimate performance in a new issue queue. See [the development history](../../../docs/test-drafting.md#how-well-did-the-changes-transfer).

The commitments and timestamps are local records. A reader can check consistency across artifacts. There is no independent timestamp service or public registration. The private report bodies, raw GitHub responses, screening judgments and checkouts remain outside the distribution. Reproducing the entire sampling process would require those private inputs. An issue can change or disappear after collection. The two proposal reviewers were AI systems.
