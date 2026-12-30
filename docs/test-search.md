# Where should the maintainer look?

Paste “Tab completion suggests hidden commands in the shell” into **Test library → Find upstream tests**, or choose **Shell completion**. The first keyword suggestion is a hidden-command test in `tests/test_basic.py`. The second is in `tests/test_shell_completion.py`. Switch to Hybrid and the latter comes first. Follow a line link, expand another matching test in the file, or copy a test ID and paste it back for exact lookup.

**Search is a reading aid.** No test runs, no code is generated, and the search results cannot authorize a release recommendation. A useful file can contain the wrong test. An entire new test may be needed.

## Use a local checkout

Choose a Python repository or a smaller test directory. The launcher starts a fresh loopback instance with the index in memory. Run this from the project root to search Still Broken itself.

```sh
sh './Launch Still Broken.command' --project .
```

The CLI also accepts a project path or one of the bundled packages.

```sh
PYTHON="$(sh './Launch Still Broken.command' --python)"
printf '%s\n' 'How do we handle a withdrawn release?' |
  "$PYTHON" -EsBS -m stillbroken related --project . --method keyword
printf '%s\n' 'Hidden commands in tab completion' |
  "$PYTHON" -EsBS -m stillbroken related --package click --method hybrid
```

Omit `--method` to compare all rankings. Supply `--title` to give a short issue title extra weight. The [reader](../stillbroken/project.py) selects test modules, parses Python syntax in a restricted child process and extracts identifiers. It neither imports the checkout nor reads its Git configuration. Hidden and build directories are skipped. Symlinks below the selected root are skipped. The parser caps traversal, file sizes, source volume, time and memory. The principal limits are 2,000 candidate files, 512 KiB per file, 12 MiB total source and 8,000 definitions. Ambiguous or unparseable files can be skipped. This is a static index, so dynamic tests and generated cases can be missing.

Only the person launching the app chooses a project path. HTTP requests can select the prepared index but cannot supply paths to open. Results contain relative paths, line ranges, names and matched identifiers. Other local processes can query this index while the server runs. The app keeps search state in memory and generates no external links for private files. Stop the server to discard the index. Restart after editing tests. Avoid copying private names into public reports.

## How the results are ranked

The [index builder](../scripts/index_tests.py) stores names, identifiers, call references, paths and line numbers. It includes neither test bodies nor string literals. The three current snapshots cover 1,302 definitions in 88 files. A fourth historical snapshot is reserved for evaluation.

| Snapshot | Tests | Role |
| --- | ---: | --- |
| Click 8.5.1 | 566 | Live search |
| jsonpath-ng 1.18.0 | 326 | Live search |
| pydash 8.1.0 | 410 | Live search |
| Click 8.1.8 | 321 | Earlier index used to predict later edits |

1. **Keyword** uses BM25 with extra weight on the test name, then call names, file and other identifiers. It removes explicit file references, URLs, test IDs and issue numbers from report queries. It shows shared terms. A full test name or ID entered by itself takes a separate direct lookup path in the product.
2. **Semantic** compares centered cosine similarity using [Minish Lab’s Potion model](https://huggingface.co/minishlab/potion-base-2M/tree/389b9f64be5aa4ae7a6bc6fe95ef20ce485ae5da). The [local encoder](../stillbroken/embeddings.py) tokenizes into WordPieces and pools 64-dimensional embeddings. The [converter](../scripts/pack_embeddings.py) stores one float scale and 64 signed bytes per vocabulary row. The pack is about 2.1 MiB. The method can confuse similar language with similar behavior.
3. **Hybrid** combines keyword and semantic ranks using weighted reciprocal rank fusion. It withholds results unless some identifier matches anywhere in the suite. A missing rank contributes nothing.
4. The strongest three matching tests per file contribute with weights 1, 0.16 and 0.06. The first three distinct files appear, each with one lead test. Expand a file to read the other contributors. Tie order is deterministic. The [display implementation](../stillbroken/related.py) uses the [frozen scorer’s](../stillbroken/retrieval.py) features and rank rules. Tests compare its leading results with the frozen implementation.

The [standalone search](../web/tour/search.js) uses an exported index and the same packed model. It runs locally in the browser, with no repository access until you follow a public source link. It cannot index a private checkout. The [parity test](../web/tests/search-parity.test.mjs) compares Python and JavaScript on 78 prompts across all three methods, including ranks, line links, direct test IDs and extra matches.

## Choosing a Click test to read

On a new investigation or in Example replay, when there is no supported Click example, select **Find related tests**. The workbench can highlight a starting point above the usual results. This is a reading suggestion. Opening the highlighted test reads code on GitHub. The search itself runs locally. Direct test lookups, local checkouts and other packages get no learned highlight.

**Training.** The [retrospective search audit](coverage-search-plan.md) covered all 188 eligible Click reports from the fifth trial. The first Keyword result was useful on 58 of 187 offers, including 14 direct hits. Semantic had 35 useful leads out of 187 and Hybrid 53. Two AI reviewers independently graded 418 distinct report and function pairs, inspecting the actual source lines. A positive example required both to rate the definition direct or near. This is training material.

I fit an [L2-regularized logistic regression](../benchmarks/coverage_relevance.py) with 19 numeric inputs derived from report terms, function names, rank agreement and alternative results. Candidates from one issue stay together in five-fold validation. Among thresholds offering at least 30 highlights with at least 55% useful, I chose the one offering the most. At 0.35 the held-out folds produced 42 useful results out of 75. [Training data](../benchmarks/coverage-ranking-train.json) contain numeric features. [Weights and threshold](../benchmarks/coverage-ranking-model.json) are fixed before testing. Scores are internal ranking values. The UI displays no probability of a fix.

**Fresh check.** Of [181 unseen Click issues](coverage-routing-plan.md), 168 required search after excluding two screened reports and 11 proposals. The browser and scoring script agreed on every decision. Two reviewers read each of 378 unique pairs. Of 76 highlights, 47 were useful (61.8%), including 13 direct matches. Keyword had 59 useful leads among 166 offers (35.5%). Model highlighting improved useful share by 26.3 percentage points and returned more than half as many useful results. All three predefined gates passed. Across all 168 eligible reports, 47 versus 59 matters too. A higher fraction useful among highlights means fewer total useful results here. Keyword remains the default.

[See all five comparisons](coverage-results.md#when-click-cannot-run-the-report), including unanimous first choices, gains, losses and false leads. Click 8.5.1 postdates this sample. Inspect [a direct match](https://github.com/pallets/click/issues/1064) and [a miss](https://github.com/pallets/click/issues/1823) from **Benchmarks → Example coverage**. The [file-location study](#did-search-locate-a-file-touched-by-the-fix) below asks a different question using older test snapshots.

## Did search locate a file touched by the fix?

For each report, rank files from a snapshot older than the report. A hit means one of the suggested files changed in a later linked merge. Count an issue at most once. MRR@10 averages reciprocal ranks through position ten with a zero for misses. Both samples are retrospective. The columns count issues, not files.

| Method | Click first / 49 | Click top three / 49 | Click MRR@10 | pytest first / 80 | pytest top three / 80 | pytest MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Largest files first | 15 | 28 | .459 | 11 | 20 | .237 |
| Filename overlap | — | — | — | 18 | 35 | .365 |
| Test names and paths | — | — | — | 37 | 51 | .576 |
| Keyword | **28** | **40** | **.702** | **48** | 56 | **.668** |
| Semantic | 18 | 30 | .494 | 29 | 46 | .495 |
| Hybrid | 23 | **40** | .652 | 41 | **58** | .627 |

**Click.** The [plan](retrieval-plan.md) specified when hybrid would replace keyword. It tied at three and lost at one. The two methods disagreed on eight issues, winning four each. Among 36 issue IDs unseen in the earlier studies, keyword found 29 files compared with 22 for the largest-files baseline. See [49 issues across 48 merges](../benchmarks/location-results.json) and the [source freeze](../benchmarks/location-freeze.json).

**Transfer.** Without tuning, the same methods searched 2,209 tests in 105 files from pytest 8.3.4. Keyword beat the two simple baselines. Adding calls and other identifiers to names gained seven hits and lost two. Hybrid found two more cases in the top three overall but returned the right file first seven fewer times. Keyword remains the default. Two overlength reports count as misses. Two issues lack a reachable target in the index. The [plan](transfer-plan.md), [freeze](../benchmarks/transfer-freeze.json) and [80 issues from 79 landings](../benchmarks/transfer-results.json) include source links and the one-issue-per-merge check. Use **Benchmarks → Test search** to change the denominator or inspect misses.

**Reading cost.** In a [separate diagnostic](location-audit.md), keyword search pointed to a changed Click function by name and path for only 7 of 49 issues. Opening every group raised that to 10, while increasing the number of visible names across the sample from 147 to 433. The extra matches are optional. Neither study establishes a bug, time saved or adoption. Cases require a linked fix that touched tests. Issue bodies may contain edits made after the original report. Multiple issues can share topics or merges. The pretrained model’s training data could overlap public material.

## Reproduce the results

The default checks below use no network. Each study recomputes counts from per-issue rankings. Public issue bodies are deliberately absent. Optional `--refresh` in place of `--check` on the location, context audit and transfer commands contacts the original public sources, checks input hashes and reranks unchanged text. See [reproduction notes](reproducing.md) for the full application suite and [the function audit](location-audit.md) for Git verification.

```sh
python3 -B scripts/index_tests.py --check
python3 -B -m benchmarks.location --check
python3 -B -m benchmarks.location_audit --check
python3 -B -m benchmarks.context_audit --check
python3 -B -m benchmarks.transfer --check
python3 -EsBS -m benchmarks.coverage_search --check
python3 -EsBS -m benchmarks.coverage_relevance --check
python3 -EsBS -m benchmarks.coverage_routing --report
```

For model conversion, put the pinned `tokenizer.json` and `model.safetensors` from [the source notice](embedding-notices.txt) in a local directory, then run `python3 -B scripts/pack_embeddings.py /path/to/directory --check`. For upstream archive hashes and license texts, see the [test notices](test-notices.txt) and [index builder](../scripts/index_tests.py).
