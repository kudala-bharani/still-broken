# Can a second pass distinguish nearly identical reports?

This is a separate component test after development on the 60 and 14 cases in [the first test](result-review-plan.md) and inspection of the A–G studies. It does not measure end-to-end bug reproduction or human behavior.

An independent AI author, without the implementation or prior cases, supplied a locked set of 40 synthetic pairs. Each pair contains one supported result and one reason to leave the field blank. There are 31 positive values, nine positive exception types and 40 negative inputs. These counts, the file identities and the schema are known before inference. The contents, pair membership and labels remain hidden from the implementer until decisions are sealed.

## What goes in

Run all 80 in ID order. Present only the normalized issue title and body and a supplied operation. Never send pair IDs, labels, repository outcomes or a prior expectation. Compare the original selector with local inference, the revised selector using only deterministic checks, and the revised selector with local inference. Both model arms share the same pinned Qwen3 model, a maximum of one turn per case and a 64-token output limit. Candidate filtering and deterministic assertions may avoid calls. Keep errors, timeouts and invalid picks. Do not optimize or retry from outputs.

## What counts

Seal all 240 decisions before opening labels. The primary measure is complete pairs out of 40. Both the result on the positive example and the abstention on its negative partner must be right. Parse expected and suggested literals through the same typed product contract. A positive is exact only when its full typed identity matches the reference. A negative is correct only with no suggestion. An offer must have a verbatim citation in the given text. Structural errors in evidence or packet identity invalidate the run. Preserve no-offer model errors in the denominator and report them separately.

Also report exact positives, incorrect values, missed positives, overreach on negative examples, correct blanks, the fraction of offers that are right, inference usage and paired wins, ties and losses against each comparator. Show all pairs including failures. Keep the two development sets and any replays after outcomes became known separate. This artificial, intentionally balanced sample cannot establish prevalence, field accuracy or usefulness to maintainers.
