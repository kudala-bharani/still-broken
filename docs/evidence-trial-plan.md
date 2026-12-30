# Evidence selection on a second unseen group

## Why another group

The first revision solved 11 of the 16 reports used to develop it. On group H it solved three of 28, tied with its non-generative variant and one ahead of its predecessor. That comparison stands. H is development material from this point forward. The original sampling plan, ledger, fixed implementation and results for H remain unchanged.

## Group I

The independent curator preregistered a new 150-project schedule under SHA-256 `b22795ea5b592ceab33dfc9c8c04a682e0f31352fa97ebf2b76474f8063f28f5`. The exclusions include 14,476 ranked pull requests, 6,165 earlier issue identities and 6,338 hashes. Use the same benign literal-transformation eligibility standard as H, two reports at most per repository and a target of 32 distinct issues. Confirm that a merged fix and an upstream regression assertion address the reported behavior. Keep shortfalls and all selected reports, including setup failures and unsupported inputs. No selection by importability, planner behavior, model availability or likely pass rate.

Freeze the executable planners and scoring policy before revealing new issue identities or content to the developer. Repeat [the H protocol](grounding-plan.md) with the following changes.

* Rotate four arms. They are v4, v5, v6 with on-device inference, and v6 without inference. The two earlier implementations are frozen. Every arm sees only the title, body and indexed first parent. The same four-call ceiling, 384 generated tokens per call, 12,288 input-token limit, 90-second planning budget and one first plan apply to all arms. Selection or verification with a model consumes this same budget. The optional editor lookup is off.
* Compare v6 with v4 as the primary pair. Show the paired differences from v5 and v6 without inference as secondary comparisons. Report all four totals, whether or not a difference favors v6. Estimate neither general issue coverage nor human time savings from this selected, retrospective group.
* First decisions and then two independent blind AI judgments are sealed before either revision runs. Identical operations and assertions use the same reviews and observations. Count one strict success only if both reviewers accept relevance and intent, both observations per side agree, and independent replays of the exported test fail before and pass afterward in agreement with observations. Budget violations, errors, invalid proposals and absent predictions cannot count. Inspect correspondence with the linked upstream tests separately. Report full typed assertions separately from partial properties and display-only comparisons.
* Use unmodified indexed Python source with the existing limits. No dependency supplements, synthetic package metadata, alternate import roots, manual answers, or results discovered by execution may enter the primary measure. If a local diagnostic with different setup is helpful, label it separately. Use the same two-sided exact sign test on discordant reports, descriptive because repositories can repeat.
