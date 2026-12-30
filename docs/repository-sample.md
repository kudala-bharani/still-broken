# How we selected 107 GitHub issues

Group A measures what the app can offer across an ordinary issue queue. Groups B and C ask a narrower question about issues with a later implementation change and a matching regression check. Report the three groups separately. The linked groups favor problems that maintainers resolved and documented in tests.

| Group | Sampling unit | Target | Selected | Withheld | Shortfall |
| --- | --- | ---: | ---: | ---: | ---: |
| A | Recent issues, all topics | 72 | 72 | 2 | 0 |
| B | Linked issues in A’s repositories | 18 | 10 | 0 | 8 |
| C | Linked issues in ten additional repositories | 30 | 25 | 0 | 5 |

The two withheld reports stay in A’s denominator. The other 105 issues supplied text. These are deterministic quotas. An eligible case inside the quota was included and everything else was omitted. There are no random sampling probabilities, population weights or estimates for GitHub as a whole.

## Reproduce the draw

The [manifest](../benchmarks/repository/sampling/manifest.json) records repository order, canonical names and numeric IDs, query templates, counts, issue URLs, UTC creation times and fingerprints. We validated each repository as public. The exclusive cutoff was **2026-12-29 01:36:27 UTC**. Search results were ordered by descending UTC creation time, breaking ties by higher number. Pull request order determines the issue order in B and C. No quota moved between repositories.

1. For A, search both states with `repo:OWNER/REPO is:issue created:<2026-12-29T01:36:27Z`. Take the newest 12 unseen distinct issues per repository. Keep feature requests, questions, documentation and hard cases. All six first pages covered the quota and the boundary ties.
2. For B and C, search `repo:OWNER/REPO is:pr is:merged merged:<2026-12-29T01:36:27Z` with a 100-result limit per repository. Check for boundary ties on a full page or earlier results after a short page. Stop at three qualifying pairs or exhaustion. We screened 443 of 589 returned PRs in B and 583 of 956 in C.
3. Read explicit same-repository closing references in the PR title then body, in textual order. Require an actual issue created before the PR. Take at most one pair per PR. Use the [exact reference grammar and screening predicates](../benchmarks/repository/sampling/screen.py).
4. Require a reported failure of existing Python behavior, a Python implementation change and a matching regression assertion. Check changed lines against both the PR and its merge. Use the merge commit’s first parent for the earlier source. A material new parameter also qualifies when its existing assertion can be traced. Reject ambiguous links, new support, questions, installation, build, documentation, typing, performance-only and test-only work.

An independent AI reviewer screened the links and test evidence before scoring. No report or upstream code ran during curation. A matching assertion indicates maintainer intent. It cannot establish that a historical test failed before the change or that the change fixed every reported symptom.

| Original repository, in order | A / 12 | B / 3 | Replication repository, in order | C / 3 |
| --- | ---: | ---: | --- | ---: |
| more-itertools/more-itertools | 12 | 3 | pyparsing/pyparsing | 3 |
| python-humanize/humanize | 12 | 3 | jmespath/jmespath.py | 2 |
| pypa/packaging | 12 | 0 | python-semver/python-semver | 3 |
| jquast/wcwidth | 12 | 0 | SethMMorton/natsort | 3 |
| mahmoud/boltons | 12 | 3 | yaml/pyyaml | 1 |
| tartley/colorama | 12 | 1 | pytest-dev/pluggy | 3 |
| | | | jd/tenacity | 3 |
| | | | python-attrs/attrs | 3 |
| | | | PyCQA/pyflakes | 3 |
| | | | PyCQA/pycodestyle | 1 |

## Exclusions and verification

Use lowercase repository plus issue number as the identity. For a null body use an empty string. Strip the title and raw Markdown body separately with Python `str.strip()`, join nonempty parts with two LF characters, encode as UTF-8 and take SHA-256. Keep case and internal line endings. Ignore comments, linked content, attachments and rendered HTML. Withhold sensitive, cybersecurity, cryptography and out-of-limit reports. Store only metadata for withheld cases.

The [prior index](../benchmarks/repository/sampling/prior.json) pins 353 archived files. Their union contains 3,431 identities and 5,828 digest tokens, including unrelated 64-hex tokens as a conservative exclusion. We rejected repeats by either identity or normalized digest across groups. C also excluded the 82 earlier selections and eight additional reviewed issue fingerprints. Its three additional benchmark files contributed no new IDs or digests. The ten C repositories were disjoint from the first six.

Run these offline from the project root with Python 3.11 or newer.

```sh
python3 benchmarks/repository/sampling/verify.py
python3 -m unittest discover -s benchmarks/repository/sampling
```

For a content check, pass `--groups A B --reports FILE` to the verifier. Supply a local JSON array of exactly the selected ordinary issues for those groups, with GitHub REST fields `html_url`, `number`, `created_at`, `title` and `body`. Omit withheld cases. A second read through GitHub’s REST endpoints matched A’s complete selection and every selected B and C issue. GitHub can later edit, transfer or delete reports. A mismatch stops verification. Never silently replace a missing case. The cutoff limits creation or merge dates and cannot restore earlier versions of the text.

The [freeze record](../benchmarks/repository/sampling/freeze.json) records local timestamps and digests of the original protocols and checksums for the public audit files. These are local integrity checks. The public sample contains no report text, solution links or outcome labels. Rechecking the matching judgments requires reviewing the upstream PRs and tests again.

## Collection notes

The first issue-search call for B returned no PRs. We switched to GitHub’s dedicated PR search with the same query and ordering. One search timestamp differed by a second from the canonical PR record. Its position was unchanged. One merge in B and four in C could not be retrieved after retries and were excluded. In C, four fixture cases required tracing the changed input to a shared assertion. The syntax check was adjusted to recognize the optional diagnostic argument of a standard unittest assertion. C was planned after B was sealed and before any C search.
