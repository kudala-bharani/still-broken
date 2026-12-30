# Does a passing test measure the right behavior?

A report says a dictionary works in memory but fails when saved as JSON. Testing whether its keys can be inserted into a dictionary misses the entire failure. In [case b044](../benchmarks/claim-challenge.json), that test even produced an upgrade recommendation.

**Claim check** is an experimental second opinion. Open **Benchmarks → Claim check → Inspect b044 → Try this report**. Analyze once with Claim check, then with Local classifier. The local model recognizes the operation. A learned comparison flags the mismatch. It asks for clarification, while the reference labels the request outside scope. Both decisions withhold the misleading plan. The reference and prediction still differ on the reason.

## The decision I made

Keep the local classifier as the default. Show a disagreement in the plan editor when either planner is ready and they differ. Let a reviewer adopt the alternative, edit the report or run a measurement. Never silently change an input. Withhold release advice if scope remains disputed.

The [decision rule](prospective.md) required at least 24 correct operations among the 30 actionable challenges and at most three false proposals on the other 60. Claim check scored **23 and five**. More stringent input checks improve precision at the cost of missing some actionable reports. Even a perfect score here would leave the human review step in place.

## What runs locally

1. [Evidence check](guard.md) starts with the supervised [local ranker](planner.md), then reconciles the proposal with signatures and source text.
2. [Claim check](../stillbroken/claim/__init__.py) compares the complaint with a [measurement contract](../stillbroken/claim/_contracts.py). The contract names the observable behavior, what the test leaves out and a question the maintainer can ask. When a supported call is explicit, the route can recover a missing operation. It checks contradictory conditions, range bounds, simple assignments, uncertainty and the origin of extracted inputs.
3. A [small learned model](../stillbroken/claim/_contrast.py) compares plausible complaints about each API. It fits one linear model per operation on differences between the positive and negative descriptions in [164 authored pairs](../stillbroken/claim/_pairs.py). Features are normalized words and adjacent pairs. Training uses 48 deterministic gradient steps on regularized pairwise logistic loss. A negative cue in a short clause can trigger a question. The learned score cannot approve a plan, pick an upgrade or run code. Its margin is not a probability.
4. A [product preflight](../stillbroken/preflight.py) now checks direct list and string literals on JSONPath update and filter calls for **every** planner. The recipe builds a string equal to the field or a list containing just that string. If the report shows `parse('x').update(['y'], 2)`, silently substituting `['x']` would change field membership. The product asks for clarification. It also checks for competing inputs and releases, plus ordering complaints that cannot be tested by checking a single captured line. The checks are intentionally narrow. They do not evaluate expressions or resolve arbitrary variables.
5. [Presentation policy](../web/src/api.ts) separates a useful measurement from advice about the report. A planner disagreement, a negative cross-check or overriding a withheld plan suppresses the recommendation. Altering the Python target or reported package version does not resolve a scope disagreement. A [shared policy](../stillbroken/scope-policy.json) keeps the warning in evidence and replay. The browser treats a replay without its source as measurements only. A custom report also requires a match confirmation before showing a suggested upgrade. [The paired workflow audit](workflow.md) explains why.

The live preflight and presentation rules came **after** scoring. The frozen study uses the earlier planning functions. One visible difference is b035. The original local proposal defaulted the field. The editor now pauses and offers the value recovered by Claim check as a separate choice. These changes have regression tests and no new generalization claim.

## Paired results on 90 synthetic reports

Each of ten families contributed three supported reports, two missing a critical detail and four outside the contract. There was no package hint. “Exact” requires the right operation, all inputs and the reported package release. Precision divides exact matches by all proposed plans. The last column assumes every proposal ran and counts upgrades based on a non-exact plan.

| Frozen planner | Right operation / 30 | Exact / proposed | Precision | False / 60 | Mismatched upgrades / all upgrades |
| --- | ---: | ---: | ---: | ---: | ---: |
| Keyword rules | 25 | 22 / 50 | 44.0% | 25 | 22 / 34 |
| Local classifier | 25 | 22 / 51 | 43.1% | 26 | 23 / 35 |
| Evidence check | 24 | 21 / 43 | 48.8% | 19 | 16 / 28 |
| Claim check without the pair model | 23 | 23 / 29 | 79.3% | 6 | 6 / 20 |
| Claim check | 23 | 23 / 28 | 82.1% | 5 | 5 / 19 |

Compared with Evidence check, Claim check gained two exact plans, lost none and avoided 14 false proposals. **The learned comparison accounts for one of those 14**. The added deterministic checks account for 13. Both versions still use the underlying local classifier. In b006, every method assumed an explicit flag type even though the reporter said they could not tell which declaration was used.

The [replay](../benchmarks/claim-results.json) deduplicated the proposals into 52 plans and ran 266 release rows, with three executions per check and a Python 3.12 metadata target. These are simulated downstream consequences of accepting each proposal, not actions taken by maintainers.

## What happened on public issues

Another agent sampled 30 public reports per repository across Click, jsonpath-ng and pydash. Both open and closed issues were eligible, with earlier issue IDs excluded. AI reviewers judged **zero of 90** actionable with the existing catalog. The local classifier proposed one test, the others none. This sample cannot measure recall or the precision of a system that never proposed anything. It led to [a different way to help](test-search.md).

Separate AI agents wrote and labelled the synthetic cases and collected the public set. They share a model family. No independent human adjudication has taken place. The [local freeze](../benchmarks/claim-freeze.json) fixes the methods and inputs for this comparison. The hashes have no external timestamp. These cases are now development material.

## Runtime cost on the reference Mac

After a warmup, I timed 450 in-process Python calls for each path on CPython 3.12.14. Five shuffled rounds of all 90 reports rotated the order of the calls. The second opinion flagged 24 reports and never changed the primary proposal silently.

| Warm call | Median | 95th percentile |
| --- | ---: | ---: |
| Local proposal | 0.408 ms | 0.607 ms |
| Local proposal with Claim check | 0.857 ms | 1.445 ms |
| Search using all three methods | 1.170 ms | 1.704 ms |

The [record](../benchmarks/workbench-timings.json) includes the initial calls in order. The first local proposal took 50.025 ms, and the first Click search took 47.263 ms, with shared caches after application setup. Both planners received only the body. Only search received the package, derived from the case family. This measures local computation. Browser rendering, HTTP, release workers, optional generative inference and human review are outside the measurement.

Use `python3 -EsBS -m benchmarks.workbench_timings --rounds 5 --output .work/local-timings.json` to collect [your own measurements](../benchmarks/workbench_timings.py). Results vary by runtime and hardware.

## Reproduce the measurements

From the project root, using a [supported interpreter](reproducing.md), run the first two commands offline. The replay needs the verified wheels. The third command is an optional read-only contact with GitHub. It checks the original public inputs for drift. The archive omits public issue titles and bodies.

```sh
python3 -B -m benchmarks.prospective --check
python3 -B -m benchmarks.prospective --replay
python3 -B -m benchmarks.prospective --refresh
```

The [case definitions](../benchmarks/claim-challenge.json), [prediction and scoring code](../benchmarks/claim_study.py) and [verification entry point](../benchmarks/prospective.py) make the comparison inspectable. The [earlier validation](selection.md) used a different set of 60 reports. Its scores are not a time series with these results.
