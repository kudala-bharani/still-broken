# Can a report state a testable transformation?

This is the prospective plan for cohort G. Freeze it with the planner, model configuration and input snapshots before predicting anything. An AI curator chose the cases independently of the planner. Its [sampling protocol](../benchmarks/followup/structured/protocol.md) and the hash of its original selection plan were fixed before screening.

## Population

The fixed list contained 36 candidate projects. Select at most two linked reports per project and stop at 24 or at list exhaustion. The curator checked the report for an explicit example of a transformation and its exact expected outcome before inspecting the proposed regression. Require evidence of the linked merge and a Python regression upstream. Exclude repeated issue identities and normalized report hashes from earlier work. Allow familiar projects. Of 3,107 screened pull requests, the curator selected 16 reports across ten projects. Eight reports are from five projects represented in earlier evaluation sets. Retain the eight-case shortfall.

This deliberately narrow sample estimates neither incoming coverage nor performance on unseen projects. A current issue body may contain later edits, and model pretraining is unknown. None of these 16 issues is a development example. Keep v4 development rechecks on inspected D, E and F cases separate from every prospective result.

## One prediction per arm

Give the planners the same title, body, bounded index of the pre-merge parent, code tools and execution conditions used in [F](fit-trial-plan.md). Provide neither the linked merge, later tests, acceptance labels, run results nor a second attempt. Rotate the order per case. No hosted inference or uncontrolled shell access.

* **Still Broken? v4** uses the v3 selection policy with a report-only check of which operation the expected outcome describes. It can select an explicitly demonstrated observation, infer exact preservation from an unambiguous lossless round trip, recover a labeled output block or remove a final expectation attached to an intermediate step.
* **Still Broken? v3** is the previous product planner, with its original observation vocabulary.
* **Rules** runs v4 with the model disabled.
* **mini-SWE-agent** and **Aider** use the same restricted adapters as F. Both get the same validated examples, tools and v4 report-only processing. These are constrained library comparisons, not standalone runs with repository write access.

Use the pinned local quantized model and the same generation budget for all model arms. Record planner errors and stop conditions. Use the strict snapshot with no compatibility files or dependency wheels. Keep abstentions, partial indexes and import failures in all denominators. Freeze proposals before unblinding later code and before running the checks. Rerun only interrupted steps without a saved prediction. Do not tune or expand the sample after seeing predictions.

## Outcomes

Retain the [D and E primary outcome](observation-trial-plan.md). Two independent, blinded AI reviewers must both endorse the operation and the specific expectation from the report. Seal their labels before executing. Identical proposals share the same judgement and measurement. Require two matching observations on each revision, then run the generated unittest independently on each. Require the predicted failure on the earlier revision and a pass after the merge, in agreement with the observations. Import, setup or execution failures cannot earn a result. A projected check verifies only the property asserted. A matching type name alone cannot establish equality of nested values.

Report proposals, stability, relevant changes, independently reviewed symptom visibility and exact correspondence with upstream regression inputs and expectations separately. Never count a characterization inferred from a fixed revision as a forecast. Show per-arm counts and paired wins, ties and losses. With a small, filtered sample, shared dependencies and AI reviewers, avoid significance, general superiority or developer time-saving claims.
