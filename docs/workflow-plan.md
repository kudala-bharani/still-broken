# Diagnostic plan for the whole editor

This is a local regression audit. The earlier [selection rule](prospective.md) and results stand. I used the 90 challenge errors to change the editor. Rechecking those 90 cases measures regressions, with no claim about future issues.

A separate AI agent had only the release catalog, recipes and an instruction to stress competing release versions, inputs and out-of-scope symptoms. It wrote [30 synthetic pairs](../benchmarks/workflow-pairs.json), then specified [the exact clear-side plan](../benchmarks/workflow-expected.json) before seeing any predictions. Each pair has a report intended to be actionable and a related one where a single plan would be questionable. Three pairs per family cover these three types of change. These are targeted examples. Their author flagged p20 as borderline because both alternatives may fit the same test. Retain it and show the sensitivity to removing it. There is no independent human adjudication.

For each report, use the entire text as the body. No package hint, linked report, optional model, manual override or optional cross-check. Keep the selected Python target when explicit. Otherwise use 3.12. Compare three scenarios on identical inputs.

1. Run each ready [local classifier](planner.md) plan from the frozen scorer.
2. Use those plans, but withhold advice unless the frozen Claim check agrees on status, operation, inputs and release.
3. Use the current [service](../stillbroken/service.py) with automatic second opinion, the real [browser selection and display policy](../web/src/api.ts), and no changes to the proposal. A disagreement can leave a runnable test with measurements only.

Each scenario assumes the maintainer runs every ready proposal. Count exact plans allowed to inform advice out of supported reports, proposals shown on reports that should be withheld, those allowed through the advice policy, and mismatched upgrades among all suggested upgrades after release checks. A mismatch means the plan was non-exact, including a recommendation where no test was warranted. A recorded candidate alone cannot prove the user's issue was fixed. For a pair to pass, the clear plan must be exact and allowed, and the other side must be withheld or restricted to measurements. Report the stricter count where the other side received no proposal at all.

The first run used these local SHA-256 values. They have no external timestamp.

| File | SHA-256 |
| --- | --- |
| Pairs | `560e572f71948f263080d4da5d071fca6d7d54492b6943b67f970f3d5e49da4e` |
| Clear-side labels | `67b30647c43951f1fbd4afdd92930674a1a3f5758e50e1d8c8c0821a15f7f63b` |
| `stillbroken/preflight.py` | `5477e26f2e5a82397f23c66ff9b0abab7694e86fee686b90ac7d481717ed7c48` |
| `stillbroken/service.py` | `0257da1d6084c35468e5c6b921d7f1db71a70693baa94b8b4d1a20fa6ab66af0` |
| `web/src/api.ts` | `027196493ca00eb43e89b74d00a771e677bf1c6d7ae9588685625015022daea5` |
