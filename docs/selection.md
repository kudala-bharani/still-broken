# Selecting the default planner

A proposal is only useful when a maintainer can run the intended operation with the right inputs. A false positive can produce a convincing, irrelevant release matrix. These are the criteria recorded before scoring the separate 60-case validation set. The release is a local portfolio project. These gates express a design choice for this demo, not service guarantees.

## What counts

- A correct plan selects the intended operation, every labeled parameter and the reported package version. A wrong version, even on the right test, is an error.
- Plan precision is the number of correct plans divided by all ready proposals.
- Supported coverage is the share of supported reports routed to the correct operation.
- False ready counts proposals on reports that should have been declined or clarified.

## Decision rule

Use Evidence check as the default if it selects at least 16 of the 20 supported operations, produces at least 14 exactly correct plans and makes at most 2 false proposals on the other 40 reports. Its plan precision must also meet or exceed both the standalone local classifier and the keyword baseline. A tie favors the extra input checks.

If Evidence check misses either requirement, compare only the standalone local classifier and keyword rules. Among those that meet the three count thresholds, use the one with the highest plan precision. If neither qualifies, keep the original local classifier as an explicitly review-only suggestion tool and disclose the shortfall. Ties between the standalone options favor fewer false proposals and then the simpler rules.

No route authorizes execution of a custom report. The maintainer always reviews the selection and controls before choosing Run checks. The four built-in examples are predefined demonstrations and can run immediately.

## Evaluation boundary

The original and second study informed development of Evidence check. The final study uses separately written cases across the same known operations. It evaluates planning in this catalog, without a package hint. It cannot establish performance on other projects or natural traffic. Once used for this selection decision it becomes a regression set for future work.

## Observed outcome

All three planners missed the limit of two false proposals. Still Broken therefore kept the existing classifier as the default proposal generator. A human decides whether the proposed operation matches the complaint. The alternative Evidence check route is available in the planner menu and settings.

| Planner | Correct operation | Fully correct plans | Exact plans per proposal | Proposals outside scope |
|---|---:|---:|---:|---:|
| Evidence check | 20/20 | 20/20 | 20/24 (83.3%) | 4/40 |
| Local classifier | 20/20 | 19/20 | 19/27 (70.4%) | 7/40 |
| Keyword rules | 19/20 | 18/20 | 18/22 (81.8%) | 3/40 |

Three false proposals were common to every planner. A command prompt rendering problem could be mistaken for a flag-value bug. A dotted literal key could be mistaken for a simple path. A sampling bias complaint could be mistaken for a result-length bug. Agreement between models did not make these proposals safe. The fourth Evidence check mistake concerned a field operation whose name was missing.

See [the full recorded decisions](../benchmarks/validation-results.json) and [how to regenerate the scores](evaluation.md). The small differences between approaches are descriptive. The sample does not establish statistical superiority.
