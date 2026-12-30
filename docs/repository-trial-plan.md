# Does the workbench reproduce bugs in unfamiliar projects?

This is a prospective, paired test of selecting one Python operation for an issue. The unit is the issue. The application, a literal-only variant, mini-SWE-agent and Aider see the same issues. This comparison measures the first proposal through controlled, read-only tools. No participant can install dependencies, change a checkout, run arbitrary code or inspect a later fix. It does not measure patch generation or the full capabilities of autonomous coding agents.

## Sampling and separation

[Sample protocol](repository-sample.md) · [Source revisions](../benchmarks/repository/heads.json) · [Adapters](agent-adapters.md)

Three samples were selected independent of the product team's access to the cases. Inclusion is by quota and date. Analyze each separately.

| Group | Sampling frame | Count | Available to planners |
| --- | --- | ---: | --- |
| A | Most recent 12 unseen issues of any kind in each of six libraries | 72 | Issue title and body, repository's last default-branch snapshot before cutoff |
| B | Other reports explicitly linked to a merged Python behavior change with a regression assertion in those six libraries | 10 | Report and first parent of merge |
| C | Independent linked-fix replication in ten additional libraries | 25 | Report and first parent of merge |

The cutoff is 2026-12-29 01:36:27 UTC. All rows count, including withheld items, failures and abstentions. No substitution. A snapshot at that cutoff can already include a fix. A current checkout cannot establish that an older version had or lacked the bug. B and C deliberately select for documented fixes. Do not pool their yield with A or generalize to GitHub as a whole. Prior public exposure in model training is unknown.

The independent curator may see upstream judgments for screening. The product and baseline runners may see only title, body, the selected snapshot and common static metadata. No comments, labels, fixes, history, changed paths or answer keys. Read only the first-parent revision IDs for B/C before prediction. Hash code, models, prompts, inputs and budgets before opening the private runtime packets. Lock all first proposals, including abstentions, before reading patch labels or executing measurements. Keep prompted material, raw model output, downloaded repositories and reviewer packets out of the distribution.

## Four arms

1. **Literals** uses the workbench with generation disabled. It binds a single unambiguous call or assertion to the static index.
2. **Still Broken** uses that index, a bounded literal parser, source and test lookup, and local generation. It may skip generation for a single explicit assertion, choose among candidates or retain an unambiguous literal after a tool failure.
3. **mini-SWE-agent** uses DefaultAgent with a local model adapter and the common read-only tools.
4. **Aider** uses AskCoder's read-only prompt assembly, completion and history with a local transport adapter. The harness supplies tool observations in subsequent turns.

The model arms use the exact same offline 4-bit Qwen3-4B-Instruct-2507 snapshot on this Mac. Use greedy decoding, at most four completions, 384 generated tokens per turn, 12,288 input tokens per turn and a 90-second planning budget. The workbench also caps individual model calls at 45 seconds. Each request has fresh conversation state. Load and warm the model once. Rotate arm order by case and record wall time, calls, input and output tokens, tool errors and abstentions. Aider and mini process startup is included. Zero paid API fees excludes the cost of the computer and electricity.

The same ranked context, short source previews, general tool instructions, lookup and typed call validator are available to all model arms. The product alone gets extracted literal candidates and bindings, with a choice tool and stricter checks for changes to explicit arguments. Each arm can stop early. A malformed answer can be corrected within its budget. No post hoc selection among proposals. Assess at most one terminal operation per issue per arm. The model text itself is never run.

The 20 [invented development items](../benchmarks/repository/development.py) were used to tune prompting and choose the model. Neither their success rates nor demonstration fixtures count toward the three cohorts.

## Decision rules

**Primary A outcome** is a relevant first check, with stable results from the frozen checkout. For B and C the **primary outcome** is a relevant first check that distinguishes both sides of the merge, with stable results on both. Also report the stricter count with a supported expectation stated before measurement and an exported test that demonstrably fails on the first parent and passes after the merge. Report numerators, denominators, paired wins, ties and losses. A different result alone does not prove it is better. An independently post-selected output is only a characterization test.

- Have two independent AI reviewers assess the issue and candidate in private, randomized and stripped of arm identity, label, version outcomes and author information. Deduplicate equivalent submissions across arms. Each sees the operation, the report and any proposed assertion. Both must mark the check as directly testing the central complaint with adequate inputs, and both must endorse any claimed expectation. Uncertain counts as a miss. Neither reviewer represents a developer. Freeze relevance labels before showing any measured outputs.
- Run the identical structured operation twice in separate macOS workers on each snapshot. Record typed return values and exception class names. Require both observations to agree, including scalar types and dictionary order. A missing API, failed binding, failed import, unsupported return value, denied capability, timeout, infrastructure error or disagreement cannot count as reproduction.
- When there is an expectation, actually run the exported unittest method in another clean worker per snapshot. Its pass or failure must agree with the observed behavior. Count inconclusive test replays as misses. Also check whether the reported symptom is visible using both reviewers, without identifying the proposing arm. A relevance label, a symptom label and proof of a fix are different findings.
- For linked fixes, separately audit whether the changed upstream assertion covers the same input and expectation. Only count explicit matches. If the proposed input differentiates snapshots without a supported expectation, a secondary replay may use the later output as its expectation. Report that separately, never as a predicted oracle.
- Report total proposals, stable checks, misses including disagreements, yield per report, usable fraction of proposals and observed resource cost. Include a paired discordance table. Use descriptive counts for small groups. Where shown, Wilson intervals describe sampling variability under a binomial model. Repository clustering and selection bias remain.

## Localization checks

On B and C only, compare the production hybrid ranking with lexical BM25 and centered embedding cosine using the same frozen definitions. Order by descending score with deterministic file/line tie breaks. Compare top one and five symbols against the set of changed runtime files, and top one and five tests against the changed test file. File overlap is deliberately a weak measure. Report how many cases have only a single candidate file, and check exact changed-assertion line coverage where possible. A hit in the right file alone does not count toward either primary outcome.

## Failure policy

Use the first completed arm record, including any validation rejection or model error. If the process is interrupted, resume only missing arm records with identical inputs and code. Disclose any deviations and do not replace the locked result with later development runs. Withhold sensitive cases before inference. The study concerns software behavior in self-contained Python source trees. Compiled code, package data and unavailable dependencies are expected limitations. Never recommend installing a version from this experiment.
