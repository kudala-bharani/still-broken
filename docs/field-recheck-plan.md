# Recheck the shipping rules on ordinary reports

The [last diagnostic](final-replay-plan.md) exposed false matches to release announcements, kernel version banners, and numbers on working hosts when the failed environment was lost. In the last 24 synthetic pairs there were three mismatches in 18 recommendations, down from nine in 25. One previously correct offer disappeared. The [first run](../benchmarks/recommendation-results.json), SHA-256 `ae40686f95903af249448fddc1ba7f184436260216db2aad103937e74d7b1a42`, remains the independent reading on those inputs.

Correct those implementation gaps. Check whether a reused JSONPath expression, a version from an unrecoverable environment and a working rollback can each be distinguished. Treat every prior example as regression material, including earlier real issues. Preserve all original runs. Do not use another synthetic round to estimate field performance.

Take up to 50 more ordinary upstream reports from the remaining pool, newest first without a version requirement. Take up to 40 from new downstream symptom searches. Use the [same scoring](repair-plan.md) and two independent reviews. No change to the set after seeing the labels. Check release attribution separately on the **same** upstream reports using the [component criterion](release-test-plan.md). Count their IDs only once. Freeze code and inputs before reading outcomes. Include omitted and disputed results. No additional collection after this check.

The main question on natural reports remains whether either policy had opportunities to give a justified upgrade. Fewer false proposals without a change in upgrade actions is not a gain in recommendation precision.
