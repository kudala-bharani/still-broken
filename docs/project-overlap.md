# Does success depend on seeing the same project again?

This is a secondary breakdown of the application comparison. The question arose while group K was being collected, after we knew its aggregate progress and before the developer received the selected issues. We know the development outcomes. The original selection, scoring rules and denominators stay fixed.

## Comparison

Use the numeric GitHub repository IDs of the 43 projects that contributed at least one of the 78 development issues in G through J. A rename or a move between owners should not create a new project. Projects on a search schedule without a selected issue do not enter this reference set.

For **each** of K, L and M, partition all selected reports into two sets.

- **In G–J** includes a new report from a repository in the reference set.
- **Outside G–J** includes a report from any other repository.

Count distinct projects, reports, verified tests, complete results and narrower properties. Show the same comparison with the model disabled. Retain every unavailable or inconclusive case. For projects with two reports, count the project once and the reports separately. Show empty sets explicitly. Keep the cohorts separate.

## Interpretation

This answers whether the agent worked in projects absent from **those four development samples**. It cannot rule out familiarity from training data, earlier work, related packages or forks. It also cannot separate project familiarity from differences in packaging or report quality. The stricter, preplanned [L comparison](profile-trial-plan.md) groups projects by their presence in prior sampling **schedules**. A project can be outside G–J and still be a returning project there.

Inspect the `project_history` field of `scripts/verified_drafts.py --json`. The [checker](../benchmarks/grounding/sample_proof.py) uses the ordered selection manifests and the verified case IDs. This comparison uses no issue text, post-fix code or additional model inference.
