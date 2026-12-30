# Can the assistant find the reporter’s intended result?

This experiment evaluates an optional editor action. Given a report and a supplied operation, can a local model select the exact desired result or leave the expectation blank? There is no repository access, execution, fix or test prediction in this experiment. It cannot change the A–G comparison or measure how often the full product solves a bug.

## Inputs

Use two independently prepared sets, each in its entirety. Neither the model developer nor the scorer reads the inputs or labels before the prediction code is frozen.

* **60 invented situations** from an independent AI author. Thirty have an explicit typed value or exception and thirty require abstention. Their order and labels were locked separately.
* **14 real reports** from the previously screened pool. These are all the other report-eligible issues from the G screen. They lacked qualifying or accessible merge evidence. None is in the 197-issue comparison. A separate AI curator locked their identities and coordinates before retrieving the exact same issues and checking the original fingerprints. All matched. The curator then supplied one operation and target per report. One ambiguous input is an empty call and requires abstention. Include it in the denominator.

The real cases are deliberately selected for explicit expectations. This is a test of extraction given a known operation. It is unsuitable for estimating the prevalence of clear requirements. Treat the two samples separately. AI labels may be wrong.

## Decisions and controls

Submit only the title, body and curator-supplied call. Do not supply the label, previous proposal, measurement, later code, test result, issue ID or reviewer rationale. The same bounded reader identifies possible values for both methods. It retains the report line numbers and keeps explicitly rejected values out of the list.

1. The deterministic control proposes the sole distinct typed value, when there is one, and abstains otherwise.
2. The local selector uses one on-device model request with at most 64 generated tokens when eligible. It can only pick an existing choice by integer index or abstain. A missing call, empty list, overlong context, invalid response or inference error counts as no suggestion. Record errors separately.

Bind code, input hashes and model revision before running. Keep the first response. Resume only missing items. Seal all predictions for both sets before loading either label array. Keep private reports and quotations out of the distributable records.

## Outcomes

Count exact typed results, wrong suggestions, correctly blank responses and missed expectations. For each set report all four counts, the fraction of offered answers that are correct, exact coverage among positive cases and errors on required abstentions. Compare each case with the rules control, including ties. Distinguish a Python integer from a float or Boolean, preserve collection order, and require an exact exception class. Verify quotation coordinates and text against the supplied report. Report any unsupported labels as unresolved, never as matches.

The separate post-hoc experiment on previously inspected G examples can illustrate the workflow of adopting suggestions. It cannot be added to this study or used as evidence of generalization.
