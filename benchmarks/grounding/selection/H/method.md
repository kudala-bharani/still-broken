# Group H sampling and verification

## Sample

The frozen plan yielded 28 solved reports across 19 public GitHub repositories. Nine contributed two reports and ten contributed one. The first 63 registered projects sufficed to reach the target. The final nine were left unscreened. The domains were chosen for small Python value transformations. The resulting sample cannot estimate prevalence in a general developer queue. Reuse of projects is substantial and matters for any uncertainty estimate.

The 72 projects include 27 from G. Forty-seven appear in a prior ranked window. For each returning project, the new window starts below the oldest prior merge, even when the earlier review stopped before its quota. The precommit binds 6,992 distinct prior PR identities, 1,382 old closing references and a combined exclusion pool of 4,828 issue identities and 6,075 fingerprints. The latter includes the historical archive, replication additions, A–G, both assistance samples, and available extra G screening hashes. A and the earlier archive are excluded by recorded identity and fingerprint. Unselected historical reports with no retained fingerprint can only be excluded by their known identities.

## Screening

All 72 repositories were public, distinct and canonical. The final rank evidence spans 182 metadata pages with 16,527 merges, including records needed only to establish boundaries. Thirty-four histories were exhausted, and 38 stopped at a strict update-time boundary. Of 12 windows with update-order inversions, ten had complete corroborating search evidence. The other two were fully enumerated. One first-pass search disagreed with the boundary. The curator retained the access record and exhausted that project's merge metadata before reviewing its reports.

The available windows contained 7,484 PRs after earlier-window exclusions. One repository had no older history left. The ordered screening prefix contained 5,686 PRs. Protective checks withheld 1,099 PRs before reference review, 3,526 had no matching closing reference and 1,061 had at least one. The review reached 1,197 references, some repeated or invalid. The manifest's withheld field counts withheld selected cases and is zero. Batch retrieval extended beyond some stop points. Counts and private decision records cover only the registered prefix.

Forty reports in the prefix met the report-only criteria. Twenty-eight had adequate matching evidence. Protective filtering prevented full inspection for six, three lacked a qualifying regression assertion, two changes addressed a different behavior and one lacked a qualifying implementation change. One provisional rejection was corrected after reading the complete report and before viewing its diff. The correction log preserves both times. Of the 28 selected expectations, 18 specify output text, six other values, three exceptions and one an unchanged round trip.

## Interpretation and limits

An ordinary constructor can take the literal data itself, including a number or collection, with a direct value operation such as item access. A separate configured environment or helper instance counts as setup. Reports may contain verbose explanations, example patches, version comparisons, or disclosures of AI assistance. The criterion is a concrete intended result in the reporter's own issue text. A complete comparison example can establish that result. Comments and linked content do not contribute. Retrieved issues are current snapshots. No independent evidence establishes their exact original wording.

Tests may use another literal that exercises the same failure. A changed fixture, parameter or calling test must connect to a meaningful Python assertion. The assertion itself may be in an unchanged helper. A separate retrieval pass checked each selected report through GraphQL and REST, the same-project closing reference, merge and first parent, PR and merge patches, relevant base and merged file hunks and evidence coordinates. This was a second API read by the same curator. No upstream code ran and no before-and-after test outcome is claimed.

## Local records

Run CPython 3.12 with isolated imports, disabled bytecode and no site initialization. From this directory, use `python3.12 -IBS audit.py --private` to verify every hash, reconstruct earlier exclusions, recompute historical and filtered ranks, and check the ordering, scope and matching evidence. The audit depends on the original local sampling archives. The neutral manifest and bases use the G schema. The private runtime and labels arrays share that order.

The three integers in a private key identify the registered project, the PR rank within its filtered window and the closing reference in textual order, all one-based. The private ranks file adds the insertion position and merge rank before earlier windows are removed. The eligible file stores one-based line coordinates in the normalized title and body. Assertion and context coordinates refer to merged files. The selection and confirmation arrays bind hashes of source hunks, lines, inputs and labels. No PR text, patches, source files or rejected report bodies were saved.
