# O sampling and verification

The [registered method](protocol.md) yielded **20 reports with matching upstream regression tests** across 13 previously unseen projects. The target was 20 with at most two reports from each project. The shortfall was 0. No slots were reassigned to earlier projects.

| Stage | Count |
| --- | ---: |
| Preregistered distribution names | 1,000 |
| Eligible current package profiles | 205 |
| Distinct new GitHub links before identity check | 178 |
| Eligible projects with at least one merged PR | 172 |
| Scheduled projects | 172 |
| Nominal merged PR positions | 14,875 |
| Project histories completed | 172 |
| Historical metadata rows read | 17,154 |
| Ranked PRs including read-ahead | 14,859 |
| Screened PRs inside the registered prefix | 12,532 |
| PRs omitted by protective screening | 4,438 |
| PRs without qualifying closing intent | 7,014 |
| PRs with at least one closing reference | 1,080 |
| References inside the prefix | 1,141 |
| Distinct issue or PR targets among those references | 1,128 |
| Reports eligible before patch review | 30 |
| Reports with statically verified fixes | 20 |
| Projects represented | 13 |
| Projects contributing two reports | 7 |

The package list was chosen by public name and general package knowledge. The source was a frozen December 2026 popularity snapshot. The [metadata funnel](funnel.json) records the package and identity decisions. Fresh GitHub metadata supplied only project identity, visibility and aggregate counts before the roster lock. The capacity is an upper bound. The exclusive date cutoff and eligibility rules can reduce it.

PR ranking exhausted 172 histories and reached a strict time boundary in 0. The sampler read 6 histories with observed update-order inversions to the end. Initial batches included 1,517 references. Prefix counts stop at each project cap or the total target. The read-ahead outside these limits comprised 2,327 ranked PRs and 376 references. The [detailed accounting](accounting.json) includes every disposition inside the prefix and any skipped projects. A reference can be repeated or lead to a PR. It need not identify an eligible report.

A separate pass confirmed each admission against the report by GraphQL and REST, the linked PR, the first parent of its actual merge, Python changes and assertion coordinates. The evidence is static. No upstream package was installed, imported or run during selection. Worker preparation and test outcomes played no role in admission.

Some reports express an exact result through prose, a table, a single field or a comparison with another operation. Some include author-suggested fixes, source references, static analysis or AI-assisted observations. The reports remain intact. Upstream tests can check the same behavior with another literal, related input, fixture or lower-level operation. A match therefore says little about whether the original report ran as written, whether a generated test isolates the cause, or whether the upstream assertion would fail on the older version.

After checking the fixes, the reviewer omitted 8 candidates where the screened evidence was insufficient and 2 more without a qualifying upstream assertion. During prefix reconciliation, the reviewer rechecked three earlier links whose dispositions were still pending. Two requested new behavior and one requested documentation. No additional eligible reports surfaced and no admissions changed.

A historical release check found 16 confirmed package profiles, 0 contradicted and 4 unknown. For the unknown profiles, 2 lacked a Python declaration confirming compatibility, 1 lacked a compatible wheel and 1 had a dynamic declaration. A published wheel does not guarantee a particular source tree can load. These checks cannot change the case list.

These public reports already have upstream fixes. Missing links, protective exclusions, limits on older package metadata, repeated projects and possible training exposure constrain interpretation. This purposive sample cannot estimate coverage across an unrestricted issue queue.
