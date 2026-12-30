# Group L sampling and verification

The [registered schedule](protocol.md) yielded **8 reports with matching fixes** from 5 projects. Each position in the [stratum file](strata.json) belongs to one of two fixed groups. The first contains names absent from earlier study rosters. The second uses previously listed projects, always with disjoint reports and older histories. No unused quota transferred between groups.

| Project group | Names | Omitted | No eligible merges | Ranked PRs | Screened PRs | Closing references | Reports eligible before patch review | Accepted | Projects represented | Shortfall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| new | 45 | 0 | 0 | 10,762 | 10,644 | 1,681 | 9 | 7 | 4 | 9 |
| returning | 41 | 2 | 32 | 1,985 | 1,985 | 333 | 1 | 1 | 1 | 15 |

The locked exclusion pool covered 204,684 issue and pull-request identities and 54,836 digests. The two locks cover the roster and earlier snapshots, then the verified K exclusions. The collector skipped 2 previously inaccessible projects. On 32 other returning projects no merge remained after applying the exclusion and chronology rules.

The collector checked 34,428 historical merge metadata rows. It reached the end of 82 projects and a strict time boundary in 2. All 18 histories with out-of-order update dates were read to the end. Of 12,629 ranked PRs screened, 2,857 were omitted by protective checks and 8,022 had no qualifying closing statement. The initial batch reads found 2,032 closing references. The registered per-project caps left 2,014 for the final screening tally. Of the 10 reports eligible before patch inspection, two lacked a complete set of changes that passed protective checks. The detailed counts are in [accounting.json](accounting.json).

Each admitted issue includes an exact literal example or requested observation. Five reports specified an expected value, two named an exception and one supplied an assertion. A separate pass checked original issue text, same-project closing intent, chronology and edit dates, the actual merge and first parent, Python changes, test lines and paths. The evidence is static. No upstream package was executed, imported or installed. A Python exception assertion decorator was initially mistaken for a social mention. The checker now treats the leading marker as syntax only on a standalone exception declaration immediately followed by a test definition. All report protection checks and frozen ranking code remained in force.

The current PyPI screen concerns the latest suitable wheel, without extras, for CPython 3.12 on macOS arm64. The separate pre-report release metadata check found 5 confirmed, 0 contradicted and 3 unknown. In all three unknown cases no compatible historical wheel was available. A distribution profile cannot guarantee that a historical checkout is directly importable. No case was changed on the basis of these results.

These are solved historical reports from a deliberately selected slice of popular packages. Older windows, missing links, small counts, project clustering and possible model exposure in training limit generalization. Some reports describe AI-assisted preparation. The sample cannot estimate general bug-queue coverage or the benefit to a developer.
