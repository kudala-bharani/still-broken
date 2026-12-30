# A separate check on recent applications

The five coverage trials sample much of the available upstream history. In particular, the [replication](coverage-replication-plan.md) uses older queues. This companion check asks whether the **same frozen fifth application** can extract a useful example from a recent public issue in a different project that mentions one of the libraries. It will use the fifth application unchanged, independently of its pending scores. This is an import-enriched sample, separate from the three primary replication results and their targets. It cannot estimate general GitHub coverage.

## Selection fixed before searching

Use the public GitHub issue connector. The interval runs from 2026-01-01 at 00:00:00 UTC through 2026-12-28 at 22:10:51 UTC. Both open and closed issues qualify. Exclude pull requests, the five library repositories, all 2,880 earlier identities and 3,173 title/body digests from all samples to date, plus duplicates within this collection. The SHA-256 of the serialized exclusions, computed from the locked replication inputs before scoring, is `c22c1d8b37a4bb73a043068e5d4406b30f543e6df0d73cfd80f32b4c3d3517ae`.

Search in the order below. For each marker use `is:public is:issue in:body` with the quoted marker and the date range, sorted by creation descending. Request up to 100 results at a time. Continue at the oldest creation time inclusively to handle ties. Stop at the quota after checking ties, exhaustion, or 300 distinct search results per query. Keep the newest 300 by the tie rules when the last search crosses that limit. Record the actual scope, including any result limits and shortfalls.

| Group | Literal search | Required line prefix after indentation or a REPL prompt |
| --- | --- | --- |
| Click | `"import click"` | `import click` |
| jsonpath-ng | `"from jsonpath_ng"` | `from jsonpath_ng` |
| pydash | `"import pydash"` | `import pydash` |
| Python-Markdown | `"import markdown"` | `import markdown` |
| python-dateutil | `"from dateutil"` | `from dateutil` |

Require the exact case and word boundary of the module name in the original body. Permit spaces or tabs between the keyword and name. The module name may be followed by a submodule, an alias or a list. No other code, symptom or topic filter applies. Retain up to 25 issues per marker and at most two per repository per marker. Sort eligible issues by descending UTC creation time, larger issue number first for a tie, then ascending lowercase repository name. Each report can appear only once, assigned to the first applicable marker in the order above. Use the [same intake and screening rules](coverage-plan.md). Preserve shortfalls, sensitive skips and unrelated reports in the accounting. Do not redistribute slots or change the queries. The reader will see only unedited title, body and actual source repository, with no hint from this selection.

## Outcomes

Freeze ordered inputs, implementation and scoring before measurement. Follow the [same review rubric](coverage-review.md). Score the original curated route and the first example on every report on all eligible wheels. Grade only new proposals and retain skipped and unsupported reports in the denominator. Require both independent fit reviewers to grade an exact match and two measured releases before symptom review. Use their intersection for reproduced symptoms. Record failed measurements, disagreements, upgrades, matches on named affected releases, and screening categories. Count a result on the issue’s reported behavior even when it concerns a different supported library from the search marker. Report each stratum separately, include every shortfall, and do not tune the app or select a different example after seeing these results. The sample deliberately requires only an import. A dependency may be incidental to an application complaint.
