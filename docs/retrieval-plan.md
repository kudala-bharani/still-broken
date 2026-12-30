# Can the report locate the right test module?

**Plan before reading the retrieval labels.** The public issue study found a large gap between the reports maintainers receive and the checks the app is prepared to run. For the remaining reports, a specific upstream test to inspect may be more helpful than another guess about a release.

## Proxy for usefulness

Index the definitions available in Click 8.1.8, released on 2024-12-21. Given only a later issue title and body, return up to three distinct test modules. A hit requires that one of those modules was changed in the first qualifying merge explicitly fixing or closing that issue. The past checkout has 321 test definitions in 20 files. The live feature uses later pinned snapshots for all three packages. The experiment uses only the earlier Click snapshot.

Another AI agent collected the sample without seeing the search implementation or predictions. It reported 49 issues from 48 merges, including one issue with no target in the old tree. The original file digest was `77b11222385898001ebc5a27c8a2e81d84e8fc8f365ef988b56c5a23dfee6f71`. The developer agent knows these counts, has worked on earlier Click examples and has seen a set of recent issue categories. It has not opened the retrieval sample or seen the changed file labels. Expose any overlap in IDs with prior planning examples and audits. This is a local protocol with file hashes, not a public registration.

## Comparison

Use the same input and old snapshot for every method. Suppress URLs, issue numbers and explicit test file and test function references in query text. Do not provide comments, PR messages, fix descriptions, changed files or future test names to the ranking functions. Never use live results to tune these methods.

- **Largest files** ranks by the number of test definitions in the old checkout. This ignores the report and makes class imbalance visible.
- **Keyword** is BM25 over identifiers, with different weights for names, module terms, calls and other identifiers.
- **Embeddings** ranks by cosine similarity to the title and report with a quantized local Potion model. It uses the same metadata.
- **Hybrid** combines the two document rankings and retains the strongest tests per module. The weights are fixed before inspection.

The primary metric is **Hit@3** among all 49 reports, including unanswerable targets and abstentions. Also show Hit@1, mean reciprocal rank through 10 with misses scoring zero, paired gains and losses, results for the subset with previously unseen issue IDs and results among issues with a reachable target. Do not count multiple targets for one issue as additional wins.

Use the hybrid as the initial search view only if it beats keyword search on Hit@3, matches or exceeds its Hit@1 and beats the largest-files baseline on Hit@3. Otherwise use keyword search, retain the hybrid as a visible alternative, and show the results of every method. If the chosen method fails to beat the largest-files baseline, label the search exploratory. Keep direct source links and explicit human inspection for all results.

## Limits

File changes are a proxy. They can include incidental edits or miss relevant tests, and a hit cannot certify the returned function. Issue bodies may have been edited after resolution. Multiple reports can share a merge or topic. The model may have been pretrained on public material. Performance on this retrospective sample says nothing about time saved, release correctness, unmerged reports or the other two repositories. A search result is never evidence of a reproduction.
