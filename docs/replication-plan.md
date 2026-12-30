# Checking a second revision

The first [editor comparison](repair-plan.md) and its [release-only sample](release-test-plan.md) are now development data. The first recording, SHA-256 `01456df5e59090b0cb298673d89657b3b66c0c232982e3f1a1e82014a57a4e70`, stays unchanged.

The 150 public reports contained no exact matches according to either reviewer. Neither policy produced release advice. A separate 40-case synthetic diagnostic had one remaining mismatched upgrade and two correct upgrades lost in the revision. On 68 of 72 public release cases where both labels agreed, the first change prevented three wrong attributions but the correct count went down by four.

## Hypothesis

Binding a version to the distribution that owns it should recover unambiguous environment declarations without treating two distinct unnamed builds as one. A source value, how that value is displayed, and other changes to the context are different observations. Test these changes on both the previous examples and two new controls.

1. Select older Click issues with multiple version numbers, from before the oldest Click case in the first attribution sample. Aim for 80 with up to 30 examples prioritized by multiple plausible Click versions. Exclude the prior samples and screened IDs. The scope here is release attribution only. Preserve both independent labels. Use their exact agreement as the primary denominator. Compare version choices against the original and the first revision. A desirable result preserves or improves the count of correct release selections and reduces errors. Report coverage losses and incorrect changes even if net performance improves.
2. A separate agent without planner or evaluation access prepares 24 synthetic pairs across the same four affected operations. Evaluate the whole editor with every confirmation accepted. Report exact and mismatched upgrades, withheld valid ones and new errors using [the original scoring rule](workflow-plan.md). This test does not represent GitHub prevalence.

Check all earlier GitHub and synthetic samples again as regression data, include disagreements separately, and keep the first evaluation visible. Do not count older observations twice as new examples. Unlabeled supplemental searches are not a denominator for model accuracy.
