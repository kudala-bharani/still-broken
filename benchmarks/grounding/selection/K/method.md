# Group K sampling and verification

## Coverage

The registered issue-first search retained 24 reports across 21 repositories. The target was 32, leaving a shortfall of 8. Of these repositories, 3 supplied two cases apiece and 18 supplied one. No case was replaced. All 24 selected reports passed a separate static reread. The study concerns solved, literal Python transformations that already have an explicit intended result and a matching historical test. It cannot estimate the share of an ordinary issue queue.

The roster contains 194 additional names and all 69 projects with a full earlier J window. It was frozen together with the chronology, eligibility, quota, ordering and exclusion rules before retrieval. The repository check identified 235 distinct public projects among 263 names. Of these, 224 yielded complete metadata windows, including 10 verified transfers or renames. There were 28 unavailable or duplicate roster positions and 11 recorded access gaps. The original private positions were preserved. The neutral repository list covers the completed windows.

The sampler applied an older merge boundary in 62 completed histories, accounting for 10 selections. It excluded 69,648 previously ranked pull requests and 12,571 recorded closing references. Earlier sampling, replications, A through J, both assistance samples and all available fingerprints from prior screened reports contributed a union of 15,698 issue identities and 19,717 digests. These included 6,871 distinct nonempty stripped body hashes. Earlier reports whose text and digest were unavailable can be compared only by known identity. Combined title and body digests alone will miss duplicate bodies under changed titles.

## Fixed search and screening

The search used the GitHub closed issues connection with no title, body, label, template, or bug keyword filter. The sampler recorded 97,337 entries from 1,065 pages. This includes records needed to reach the earlier date windows. Histories ended by exhaustion in 180 cases and at a strict creation-time boundary in 44. The audit found 0 creation-time ordering inversions. Of the completed windows, 44 contained all 800 qualifying ranks and 6 were empty.

The sampler recorded up to 20 closing references and 20 relevant timeline events per qualifying issue. GitHub indicated truncation for 94 issues. This includes 8 truncated closing reference lists and 94 truncated timelines. These can overlap. The evidence excludes unmerged and cross-project PRs. Some links carried a creation date after the recorded merge. The sampler kept both timestamps and the registered chronology excluded all 3 occurrences. There were 26,260 nominations in the complete windows. The sampler preferred a direct closure and nominated at most one historical PR per report. If that link failed verification, no other PR was tried.

| Stage | Count |
| --- | ---: |
| Ranked issues | 71,107 |
| Ranks inside the ordered screening prefix | 70,281 |
| Without an eligible historical nomination in that prefix | 44,480 |
| Nominated issue and PR pairs in that prefix | 25,801 |
| Reports reaching manual review in that prefix | 17,370 |
| Reports qualified before any PR text or changes were inspected | 75 |
| Matched Python implementation and regression assertion | 24 |
| Confirmed by a second independent retrieval | 24 |

The ordered prefix stops at two acceptances per repository, 32 overall or exhaustion. There are 459 nominated ranks outside that prefix. Batch retrieval could run ahead. Protective fingerprints cover 17,681 safe reads including 311 outside the prefix. The archive contains 17,679 distinct normalized report hashes and 17,440 nonempty body hashes. Earlier screening records and this sample keep private exclusions separate from neutral output. The local archive contains no unselected report text, pull request descriptions, source files or patches from upstream.

## Review decisions

The curator saw condensed displays of screened reports and read longer passages for plausible cases. Manual review can miss applicable reports. The dispositions record a principal reason for each rejected rank. Several reasons can apply. Protective checks on the report, PR and diff omitted potentially sensitive, unsafe, identifying or incomplete evidence. Supplementary protections were applied during the review, including a check for identifying machine labels in environment dumps. This can omit benign reports. No selected report matched the added machine-label check. The report had to predate PR creation. Any last recorded edit had to predate merge. The current issue, edit timestamp and linkage cannot establish that every word was present when the report was filed. Reports may contain proposed solutions or mention AI assistance.

The literal can include small nested containers with primitive leaves. A default receiver can expose an ordinary method. A constructor can receive the actual literal data for direct conversion or inspection. A configured helper, a custom input, environment, file or external fixture counts as setup. An exported string constant can specify the language for a literal string. A built-in type can specify the requested output type when the input data and replacement value are literals. These selectors require no custom object or callback. A direct list of returned fields is an allowed result conversion. A precise field, comparison, named exception or unchanged round trip can establish the intended result. Approximate results, a failure alone, and alternative equally plausible answers are insufficient. When a report describes several problems, one self-contained example may qualify independently. Only the issue title and body supplied the expectation. Neither comments nor linked content supplied any missing values.

| Result of checking report-only candidates | Count |
| --- | ---: |
| Accepted | 24 |
| Incomplete evidence after protective checks | 24 |
| Missing closure or unrelated behavior | 18 |
| Missing matching Python implementation | 3 |
| Missing regression assertion | 5 |
| Historical evidence inaccessible | 1 |
| Other ambiguity or chronology problems | 0 |

The selected set includes 13 value, 5 text output, 3 named exception, 1 round trip and 2 explicit assertion expectations. A direct final closer or its exact commit accounted for 18 accepted links. The other 6 required an explicit same-project closing reference. All selected reports passed the protective checks. Consequently the neutral withheld count is zero.

## Access limitations

The private window access records preserve timestamps, positions and local API error classes for 16 failed attempts. The preregistered API reader conservatively classifies certain failures as denials from the command's error text. This can include a numeric match inside a service error identifier. Earlier records cannot distinguish that case from an explicit HTTP authorization error. Every such project was retained as a gap and no denied slot was retried. Backoff, lower request rates and smaller batches retained the same ranks and project order. No external content was retained for a failed window.

After a cooldown, a diagnostic observer recorded HTTP status when explicit, fixed error categories and bounded GraphQL error types. Of 454 later failed calls logged across retrieval and review, 1 included an explicit HTTP status and 453 did not. The observer recorded 453 service-error signals, 0 authorization signals and 0 rate-limit signals. These counts include transient errors during retries. They can overlap and do not count projects. The private counts file gives the individual HTTP and GraphQL classes. Earlier errors are excluded from this diagnostic breakdown.

The 4 documented window denials after the observer was enabled coincided with service-error signals, without a recorded HTTP status or explicit authorization or rate signal. Their causes are uncertain. The sampler paused after each and used smaller batches during later retrieval. Subsequent linkage requests began with 8 or 12 issues per batch, with automatic reductions after service errors. An additional rule paused later metadata workers for 60 to 180 seconds after eight new service-error signals. Across workers the scheduled pauses totalled 3,960 seconds. This sum does not include separate cooldowns after a denial. Pauses can overlap when a worker retries an earlier transient failure alongside another worker. The workers share a lock to limit GitHub requests to one at a time. The same registered fields, per-issue link caps and rank order applied throughout.

Some metadata calls classified as unavailable or unprocessable had only a service signal in the diagnostic record. The sampler retried these windows with smaller requests. A recovery read that returned either of these classes again could be split only for a service-only signal without an explicit HTTP code, rate notice, authorization indication or GraphQL error type. The original error classes were preserved. The rule never allowed a denial to be retried.

The private correction log records 1 report reopened for a fuller read before checking changes. It also records 1 preliminary rejection reopened to trace a changed data fixture through its existing test harness. Both decisions preceded any subsequent acceptance. The original report-only eligibility coordinates and timestamps were preserved. The public API also returned an inconsistent PR chronology during an early window read. The sampler preserved both timestamps on reread and applied the registered exclusions without changing eligibility.

## Historical verification and limits

The curator recorded input and expectation line numbers before inspecting changes. The linked PR and actual merge needed a matching Python implementation change and a meaningful Python regression assertion. A related example showing the same behavior can qualify. If the changed example is checked by an existing assertion, the context includes the invoking test or supplied data. In 1 case, a test checks the reported behavior through an unchanged accessor. A separate record verifies that accessor in both revisions and preserves its line coordinates and hashes. A shared JSON test specification was traced through a language-specific Python loader, test parameter, assertion helper and expected fields. The fixture check also revisited four earlier missing-assertion decisions for shared files in directories named for specifications, fixtures or cases. No additional fixtures were found for those four. A second shared example was traced through a Python test collector, the code loading the expected values and an equality assertion. The first parent of the historical merge is the base pin.

In a second pass the same curator retrieved every accepted report again via GraphQL and REST, repeated nomination and closure checks, compared PR and merge changes, verified changed hunks against the actual parent and merged files and rechecked assertion coordinates. No upstream code was imported or run. These checks establish historical evidence only. They cannot establish a test failure on the parent or a pass on the merge.

## Local reproduction

Run `python3.12 -IBS audit.py --private` from this directory with the original local archives available. The audit checks every sealed file, registration, prior exclusions, project identities, ranking, chronology, issue hashes, prefix counts, insertion order, static coordinates and second retrieval records. A separate `python3.12 -IBS independent.py` check reconstructs the ranks and nominations without invoking the collector’s ordering functions. It also checks the K-only exclusion export against the source records. The neutral manifest and base pins use the previous schema. For this issue-first sample the inherited maximum pull requests field is an upper bound, with at most one nomination per ranked issue. Both the returned and screened counts refer to issue ranks.

The private runtime and labels arrays follow manifest order. The internal key contains the original project position, filtered issue rank and a single reference position. All ranks and coordinates start at one. The normalized title and body define report lines. Test and context coordinates refer to the merged file. The K-only exclusion export contains metadata seen in completed issue histories, all stored same-project merged links and all available safe screened hashes. It carries no selection labels. Positions marked as access gaps must be kept separate from completed histories.
