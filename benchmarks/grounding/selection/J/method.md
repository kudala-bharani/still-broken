# Group J sampling and verification

## What the sample covers

Twenty reports from 14 repositories met the registered requirements. Six repositories contributed two cases apiece and eight contributed one. The target was 32, leaving a shortfall of 12. The curator exhausted every available window or reached the project cap. There were no substitutions. All 20 passed a separate static verification pass. The sample covers solved Python transformations with literal inputs, exact intended behavior and a matching regression assertion. The selection method cannot estimate their frequency in an ordinary queue.

The fixed order interleaved 89 projects with full I windows and 111 additional names. Of the 200 entries, 182 resolved to distinct public repositories, including four verified transfers. Eighteen unavailable names kept their original positions in the private records and were omitted from the neutral repository list.

Earlier windows existed for 89 projects, which provided 11 selected cases. The sampler excluded all earlier ranks and required strictly older merges in those projects. It excluded 27,729 previous ranked pull requests and 5,199 recorded closing references. The union of prior exclusions contained 8,460 issue identities and 9,620 hashes, including 1,854 distinct hashes of nonempty stripped bodies. This covers prior studies and replication additions, A through I, both assistance samples and all available protective hashes from I. Earlier reports with no stored text or digest can be checked only by known identity. A combined title and body digest cannot rule out copies carrying a different title.

## How the counts were obtained

The rank evidence contains 97,754 metadata entries from 1,041 pages. These include more recent records needed to locate older windows. For 19 fully enumerated I histories, the sampler verified the public numeric identity and reused 57 frozen metadata pages. These contributed 871 previously unranked pull requests. New reads supplied the remaining histories and all current closing references.

Of 182 histories, 126 were fully enumerated and 56 reached a strict update-time boundary. Forty-two histories showed update ordering inversions. Bounded search corroborated 22 of those. The other 20 were fully enumerated, including five where search and the initial rank evidence disagreed. Sixty-nine repositories had the full 400 new ranks. All public histories had at least one new rank.

| Stage | Count |
| --- | ---: |
| Ranked pull requests | 41,919 |
| Pull requests in the ordered screening prefix | 40,561 |
| Omitted before reference extraction in the prefix | 11,215 |
| Without an explicit closing reference in the prefix | 22,444 |
| With one or more closing references in the prefix | 6,902 |
| References considered in order, including repeats | 7,794 |
| References reaching manual review | 4,899 |
| Reports qualifying before checking changes | 36 |
| Accepted after checking changes | 20 |

Across all windows 7,167 pull requests had closing references, yielding 8,080 references. The registered prefix stopped after the second selection in each full project. The 286 remaining references were outside that prefix. Batch reads could run ahead. Their dispositions are excluded from the prefix counts. The private reviewed-hashes file retains 5,147 pairs of protective fingerprints, including 248 reads outside the prefix. Repeated reports account for some shared fingerprints. The file contains 5,080 distinct normalized hashes and 5,017 distinct nonempty body hashes. No unselected report text, PR descriptions, code or patches were stored.

Of the 36 issue-only candidates, five lacked a corresponding Python implementation change, four had incomplete inspectable evidence after protective checks, three historical merge objects could not be retrieved, two lacked a matching assertion and two addressed a different behavior or proposed result. GitHub returned an unprocessable response for each unavailable merge. The curator kept the access records and stopped inspecting those cases. The selected set has 11 value expectations and nine text outputs. The neutral withheld count is zero because all selected reports can be passed to the blinded local reader.

## Interpretation and limits

A literal collection can contain smaller literal containers with primitive leaves. A constructor can receive the actual data for direct conversion or access. A configured helper, a custom input object or an external fixture counts as setup. An exact answer can be expressed in prose, in a comparison or in a conventional assertion. A precise expected field or header qualifies when it can be read directly from the result. Independent examples can appear alongside feature requests in the same report. Regression checks can use another literal showing the same failure. For an assertion in a shared helper, the coordinates include the invoking test and the checked example.

The curator reviewed condensed displays and read longer excerpts as needed. This judgment may have missed applicable reports. Additional conservative screening during review suppressed potentially unsafe memory, process-failure and identifying content. Some reviewed descriptions may mention AI assistance or user-proposed solutions. GitHub snapshots do not establish that the wording was identical at filing. Comments, linked pages, attachments and downstream results did not supply intended answers.

In a second pass, the same curator independently fetched every selected report through GraphQL and REST, checked the closing reference, compared the pull request and merge against its actual first parent and checked changed hunks and assertion lines against the corresponding files. No upstream code was imported or run. These are checks of historical evidence. They do not establish that a test fails on the base or passes on the merge.

## Local verification

Run `python3.12 -IBS audit.py --private` from this directory with the original local sampling archives available. The audit checks every frozen file, the plan and prior exclusions, project identities, cached metadata, rank boundaries, insertion order, report digests, disposition counts, chronology and confirmation records. The neutral manifest and base pins use the same schema as H and I. Private runtime and labels arrays follow the manifest order. An internal key records the original project position, the filtered pull request rank and the closing reference position. All ranks and coordinates start at one. Report lines refer to normalized title and body text. Test and context coordinates refer to the merged file.
