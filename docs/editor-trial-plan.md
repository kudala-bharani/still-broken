# Does a final reading remove unsupported assertions?

The local editor uses `repo-v9-review`. It runs the locked v9 reader and checks
the selected call against its example and the reporter's qualifications. It
can decline the call or remove its proposed answer. It cannot substitute a new
call, promote another option, read observed behavior or add an answer. Citation
lookup is off. The eligibility, decisions and scores of previous trials stand.

## Before inspecting the new reports

1. Pin the source of this analysis, the editor checks, v9's complete policy and
   the six stored v9 diagnostic outputs. Use the same local model, no hosted
   requests, four turns at most. A separate run disables the model.
2. A separate AI author writes 30 pairs of short fictional issues. One member
   has a supported answer and one lacks one. A second AI reader checks the
   answer key before prediction. Store any agreed corrections separately with
   the original key. Seal the inputs and labels before inference. Use all 60.
3. Run the unchanged planner and then the final checks on the same first
   decision. Save both, including blanks, before scoring. Match the exact
   expression tree and the typed literal or exception in the reference list.
   No manual credit. A different valid spelling may still miss. Report correct,
   missing and wrong among positives, declined and unsupported among negatives,
   and the number of pairs getting both right.
4. Rerun the same procedure on all 230 earlier synthetic diagnostics as a
   development check. Compare the inputs to the final check with all six
   archived v9 records, including the number of calls. Report any drift.
   These examples informed the implementation.

## GitHub

Apply the final checks only to the private report and the saved primary draft
from each v9 and model-off decision. No new generation or execution. Seal the
filter decisions for K and L before measuring the fixes. Count the original
reviewed, replayed successes retained, calls dropped and answers left blank.
A rejected draft earns no credit. Keep the raw reports and traces private, and
publish an audit table binding each decision to the corresponding source
record. G through J are development. K and L use their original sampling plans.

The synthetic test probes interpretation on a tiny API with no installation
problems. It cannot measure real-world coverage. The GitHub comparison measures
whether the extra checks sacrifice successful tests. It cannot recover an
earlier miss. Both the control authors and the issue reviewers are AI agents.
Human validation remains open.
