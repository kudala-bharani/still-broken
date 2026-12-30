# Does a result suggestion hold up on real issues?

This is a final component check of the optional result editor. The [paired prediction code](../benchmarks/assistance/transfer.py) and both selector versions were fixed before anyone on the product side saw this sample. No more tuning or sampling is part of this check.

## Population

An independent AI curator registered an ordered list of 16 Python projects, search bounds and screening rules before reading new issues. Review at most the 80 newest issues per project created during 2022–2026 through December 28 UTC, with a maximum of four eligible cases per project and 40 in total. Record any shortfall. Require a substantive unexpected behavior and a self-contained target call actually written by the author. Do not select on the presence of a desired result. Exclude sensitive, unsuitable, duplicate and previously selected issues. Retain all selected reports including malformed model responses, abstentions and unrepresentable expectations. No fixes, previous studies’ answers, source trees or executable code are used.

## Procedure

Keep all reports and evidence on this machine. The normalized title and original body, with the curator's supplied call, are the only inputs. No prediction sees the target labels, case ID, author, later edits after collection, comments or rationale. This tests extraction conditional on a supplied operation. It cannot establish whether the workbench can find or run the operation, predict the effect of a patch, save time or recommend an upgrade.

Use all three [paired-test](result-transfer-plan.md) arms and the same one-turn 64-token limit. Original selector with the local model, revised rules without inference, revised selector with the same local model. Include failed model requests in the counts. Precommit hashes of the code, plan, selected inputs and labels. Seal every first decision before the scorer opens reference answers. Do not rerun unfavorable outputs.

One curator and a second, separate AI reviewer independently label the exact typed result or abstention in the normalized report for that same operation. Neither sees the editor output. If the labels differ after typed parsing, or the product cannot represent them, report the case as unresolved. Preserve these cases in the total and charge an unresolved offer as unverified. A missing answer means abstain. An explicit Python `None` is a typed value.

## Measures

The primary question is how many offers are supported. Count an offer as correct only with a verbatim, line-bound citation and the exact expected identity endorsed by both judges. Report exact / all offers, with zero offers shown as no estimate. Break down unsupported offers into overreach on agreed blanks, wrong typed results and unresolved offers. Also show correctly blank, missed positives, label agreement, inference calls, rejection and error counts. Count paired wins, ties and losses for the revised model against both alternatives where the two labels agree. A correct result or correct blank earns a win over an incorrect result. A tie includes two failures. Keep this sample distinct from the synthetic challenges, any earlier development rechecks and the end-to-end repository comparison. AI reviewers can share errors.
