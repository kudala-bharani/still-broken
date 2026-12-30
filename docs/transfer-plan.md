# Does test search transfer to another project?

This plan is fixed before examining the selected pytest reports, target paths or predictions. The previous [Click study](retrieval-plan.md) and [follow-up audit](location-audit.md) are development evidence here. Their results prompted a product change. A maintainer can now opt in to search their own Python checkout. The question is whether the same rankers help on a larger project that was absent from the original three-package index.

## Inputs and separation

Use only the `testing/` files matching `testing/(?:\w+/)*(?:test_\w+|\w+_test)\.py` from [pytest 8.3.4](https://github.com/pytest-dev/pytest/tree/53f8b4e634c5066c4f797a87b20060edbb086240/testing). [PyPI dates it to December 1, 2024](https://pypi.org/project/pytest/8.3.4/). Verify the archive and index digests in [the scorer](../benchmarks/transfer_score.py). The unmodified generic project reader extracted 2,209 test definitions in 105 files. It takes no target package hint. Require identical identifier metadata for scoring. Never execute any of this code.

A separate agent collects later reports with no access to the rankers or predictions. Use UTC dates. Include at most the first 80 unique, public, non-PR issues opened from January 1, 2025 and explicitly closed by a landing commit through December 27, 2026. Require an explicit closing reference in a Git message and at least one added or modified test file in that landing’s first-parent diff. Attribute an incoming side commit to its first landing on the main line. Use the earliest closing reference, filtering for test changes afterwards. Break date ties by issue number. If there are fewer than 30, document collection limits before attempting a separate sample. No selection by outcome, old-file availability, issue quality or planner fit.

Only a trimmed title and body enter the rankers. Preserve hashes, issue and commit links, paths, counts and file rankings. Do not distribute copied report text. Count inputs beyond the workbench size limit as an abstention for report-based methods. The largest-files baseline ignores text. All issues count in the denominator.

## Comparisons

1. Always propose the largest files by test count.
2. Count distinct shared tokens in the filename, using the same query cleanup and stemming. Break ties in largest-file order.
3. Use the keyword ranker with only test and file names, excluding calls and other identifiers.
4. Use the existing keyword ranker with all fields.
5. Use the existing semantic ranker.
6. Use the existing hybrid ranker.

The product default is already keyword search. With no fitting or retries, compare that choice against both simple baselines. The **primary outcome** is the count of issues where a later changed test file appears among the first three. Call the comparison positive only if keyword search strictly beats both largest-first and filename overlap. Retain all reported results regardless. No default changes from this comparison. Report the incremental effect of richer identifiers separately against names alone.

Also count top-one hits, mean reciprocal rank through ten, abstentions, paired changes versus keyword and results among reachable targets, single-file changes and the first report per distinct landing. A merge touching multiple files can earn only one hit per issue. File changes remain a proxy for where to look. They cannot identify the faulty function, establish a reproduction or measure time saved. Text at collection can include edits made after the original report, and issue threads, topics or merges can overlap. This is a retrospective comparison, with no guarantee that further repositories will behave similarly.
