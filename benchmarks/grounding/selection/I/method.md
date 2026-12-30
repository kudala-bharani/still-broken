# Group I sampling and verification

## Sample

The fixed plan selected 14 reports from 11 public repositories, 18 short of the target of 32. Three projects contributed two reports and eight contributed one. The curator exhausted the roster without replacing projects or reports. All 14 passed a separate round of static checks. This purposive sample represents solved literal transformations with exact reported expectations and linked regression evidence. It cannot estimate frequency in a general queue.

The plan interleaved 51 repositories with full H windows and 99 additional entries. Of the 150 positions, 148 resolved to distinct public repositories. Two names had transferred. Positions 98 and 132 were unavailable and remained empty, with no substitutions. The neutral repository list contains the 148 verified projects in registered order. The private ranks use the original positions, including the two gaps.

Seventy-one public projects had prior ranked history. Eight of the selected cases come from those projects. Earlier windows were excluded back to their oldest entry, even for ranks past the earlier stopping point. The frozen exclusion pool covers 14,476 prior PR identities, 2,823 prior closing references and a union of 6,165 report identities and 6,338 fingerprints. This includes the archived studies, the replication additions, A through H and the two assistance samples. It includes 223 distinct stripped body hashes from available sampling reports in addition to normalized joint title and body hashes. For old reports with no retained text or digest, only a known identity can be checked. When only a joint digest exists, a cross-project copy with a changed title may evade detection.

## Ranking and screening

The 381 metadata pages contain 34,348 records. They include earlier ranks used only to establish window boundaries. Of 148 histories, 78 were exhausted and 70 stopped at a strict update-time boundary. Of 23 windows with update ordering inversions, 17 had a corroborating bounded search and six were fully enumerated. There were 89 full windows and 11 empty public windows.

The 13,253 available PR ranks yielded an ordered screening prefix of 13,075. Protective or prior checks removed 3,358 before reference inspection. Another 7,592 had no matching closing references. The remaining 2,125 contained 2,374 references. Screening reached 2,372, including repeats, ineligible identities and invalid references. Two remaining references on an accepted PR were outside the stopping rule. The neutral withheld count refers only to selected cases whose text had to be withheld. That count is zero.

Of the 28 reports meeting the issue-only requirements in the screening prefix, 14 met all criteria. Six changes addressed a different behavior, five lacked complete inspectable evidence after protective filtering, two lacked a qualifying implementation change and one lacked a matching regression assertion. The accepted cases have 11 exact text expectations and three other values. No exceptions or unchanged round trips were selected. This outcome reflects the frozen criteria and available history.

## Interpretation and limits

A small literal collection may have nested literal containers with primitive leaves. An ordinary constructor can carry the literal data itself, with direct access or conversion to the result. A configured helper instance counts as setup. A before-and-after comparison or a table in the issue can specify an exact answer. Independent examples within a larger report qualify when one case is self-contained. A test can use a different literal for the same failure or a parameterized assertion in another test file. In one multi-dialect report, the table fixes the intended text for several targets. The regression covers one of those targets using another supported input dialect. The report and regression share the same transformed expression.

The curator used condensed report displays for triage, with fuller reads when needed. Eligibility involved judgment and may have missed relevant cases. A GitHub snapshot cannot show whether the author's wording at filing matched the retrieved text. No comments, linked pages, attachments or model predictions supplied expectations. Issue text can contain suggested fixes and descriptions of AI assistance.

An independent retrieval pass by the same curator checked every accepted issue through both GraphQL and REST. It rechecked the closing reference, merge and first parent, PR and merge changes, relevant base and merged file hunks, and assertion coordinates. No upstream files were imported or executed. No before-and-after test outcome is claimed.

## Local audit

Run `python3.12 -IBS audit.py --private` here with access to the original local sampling archives. It recomputes the exclusion evidence, roster, window boundaries, filtered and unfiltered ranks, insertion order, chronology, decisions and selected report hashes. It verifies the frozen evidence and coordinate records. The neutral manifest and bases follow the same schema as H. Private runtime and labels arrays share their order.

A private key identifies the original project position, the filtered PR rank and the closing reference in textual order. Ranks and normalized report coordinates start at one. Assertion and context coordinates are one-based lines in the merge. The disposition and eligibility records cover only the registered prefix. Batch reads extended past some stopping points. The private reviewed-hashes file contains 1,665 screened report fingerprints, including these look-ahead reads, so a future sampler can exclude them. It contains no original text. No rejected report bodies, PR text, code or patches were saved.
