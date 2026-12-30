# Private developer study

**Prepared for future use. No people have participated.** The repository contains synthetic tasks, an offline study application and a scorer. Automated rehearsals check the software. They provide no estimate of developer accuracy, time saved or demand.

The question is whether an editable local proposal helps someone verify a reported Python failure across two source snapshots. This study uses the repository workbench. The earlier [release reviewer pilot](pilot.md) measures a different workflow.

## Try the local application

On macOS, double-click **Run Developer Study.command**. Leave **Practice** selected for a rehearsal. Practice exposes the same tasks, so reserve it for facilitators. It cannot export answers. Alternatively, run the following commands from the project root.

```sh
PYTHON="$(sh './Launch Still Broken.command' --python)"
"$PYTHON" -EsBS -m workbench.study verify
"$PYTHON" -EsBS -m workbench.study serve --port 0 --open --schedule practice
```

`verify` requires a working [isolation backend](repository-isolation.md). It runs the eight existing example checks and the six predeclared reproducible calls. Each comparison repeats the call twice per version and runs a generated regression test on each version. It does not start a participant session or invoke a model.

The launcher selects an available on-device model if installed. Without one, the assistance condition uses local literal extraction and may offer fewer drafts. Use `--assistant model` to require an installed model or `--assistant rules` to select the rules-only condition. No runtime downloads occur. Use `--backend macos`, `--backend docker` or `--backend podman` on either command to require a particular execution environment.

## Run a future session

1. Before collecting anything, decide how many full blocks of eight to run and record the protocol fingerprint printed by `verify`. Keep the same source revision, model setting, isolation runtime, machine and browser throughout. Confirm the local checks pass.
2. Use one shuffled set of letters A through H per block. Assign the next letter to each new volunteer. Exclude anyone familiar with the tasks or answer key. Keep only counts of starts, withdrawals and unsaved sessions per letter.
3. Start a fresh process with the assigned letter and chosen mode. For example, with the local model already installed, run `"$PYTHON" -EsBS -m workbench.study serve --port 0 --open --schedule A --assistant model`.
4. Explain the purpose, time limit, optional file sharing, who will see a download and the deletion date. Participation is voluntary. The reviewer chooses whether to consent and can skip a task or stop at any time. Do not coach them, supply answers or use outside tools.
5. Let the reviewer decide whether to download the private JSON at the end. Keep only agreed files in a private local directory outside the project. **Discard session** clears the in-memory visit. It leaves downloaded copies intact. Close the tab and stop the launcher with Control-C. Delete saved copies on the agreed date.

## What the reviewer sees

Each person reviews eight original reports once. The two conditions have the same report, source views, existing check, function selector, JSON fields, time limit and runner. The reviewer can enter up to eight valid calls per task. Inputs are short strings and whole numbers. The only runnable targets are functions in the supplied synthetic snapshots.

**Manual** starts with empty fields. **Assisted** asks the production investigator for a proposal. Only a validated, editable function, arguments and optional expected value can populate the form. The assistant may abstain. The model's reasoning, the study key and the investigator's disposition stay out of the browser.

Both conditions use the production index, catalog, isolated experiment and regression replay. A concrete decision requires the latest verified run. Editing inputs clears the displayed evidence. The reviewer can ask for details without running a test. A completed answer is final.

Each report has 90 seconds of server-measured time, including proposal latency, test runs and time spent in a hidden tab. Breaks between reports are untimed. The server discards an inactive visit after ten minutes. An interrupted run receives no credit for a result that had not yet been verified.

## Assignment and evidence

The [case definitions](../workbench/study/cases.py) predeclare both snapshots, a control, the reported call and exact outcomes for the six sufficiently specified cases. The remaining two lack enough evidence. Keep the source file away from reviewers.

Schedules use the zero-based order `0 1 7 2 6 3 5 4`. Add the schedule index from 0 through 7 modulo eight to each entry. Arms alternate, starting with manual for A, C, E and G. In a complete block every task occupies every position once and appears four times in each arm. Every ordered pair of different tasks appears once as consecutive tasks. Each reviewer has two changed-to-expected cases, one persistent failure and one insufficient report per arm. Matched tasks are split between arms.

| Decision | Required evidence for credit |
| --- | --- |
| Reproduced and fixed | The exact reported call and expected result, stable typed outcomes on both snapshots, and a verified failing test followed by a pass |
| Failure persists | The exact call and expected result, the same predeclared failure on both snapshots, and two verified failing tests |
| Ask for more details | A report predeclared as insufficient |

A passing test on a nearby example earns no reproduction credit. An unstable worker, missing test replay or wrong input cannot establish a concrete decision.

## Import and compare private exports

```sh
"$PYTHON" -EsBS -m workbench.study aggregate "$HOME"/private-study/developer-study-*.json
```

The CLI reads only the files named on the command line. It prints a summary to the terminal and writes no database. The [scorer](../workbench/study/scoring.py) rejects duplicate session IDs, incompatible builds, mixed backends or assistant settings, missing tasks, wrong assignments, extra fields and contradictory timing or evidence. An unbalanced block is flagged. A fresh identifier cannot detect a repeat participant.

Each private export contains a random session ID, schedule, runtime labels, schema, protocol fingerprint and eight ordered records. Records include task ID, arm, choice, elapsed time, completed runs, evidence category, first confirmation time, draft route, delivery time and whether the supplied fields were used. Files omit names, absolute timestamps, source, reports, prompts, entered values, measured output and visit credentials. Review the summary locally. A small group can still be identifiable from timing patterns or order.

| Measure | Per-person calculation |
| --- | --- |
| Correct dispositions | Correct evidence-backed decisions divided by four in each arm. Skips and timeouts count as misses. |
| Time to correct disposition | Mean elapsed milliseconds across all four tasks, charging the full 90 seconds for every miss. Lower is better. |
| Confirmed changes | Share of the two eligible changes with an exact failing-to-passing replay. This remains recorded if the later decision is wrong. |
| Time to confirmation | Mean time to that first verified change, charging 90 seconds when absent. |
| Correct-only time | Median elapsed time for correct decisions. Pairs without a correct decision in both arms are excluded from this secondary measure and counted. |
| Decision risks | Concrete claims without matching evidence, clarification requests on sufficient reports, skips, timeouts and inconclusive final runs. |

The CLI reports both arms and assisted minus manual differences for each session. Overall differences are means of within-person differences, except correct-only time uses the median paired difference. Rate differences are percentage points. Treat accuracy and capped time together. Fast inaccurate decisions should never imply a speed benefit.

The assistance summary counts exact, partial, misleading, abstained, unavailable and undelivered drafts. A partial plan has the correct call and omits the expected value. Any concrete proposal on an insufficient report is classified as misleading. **Tried unchanged** means a completed run used all supplied fields. **Adopted** means those fields still matched the final run behind a concrete decision. A supplied wrong call or expectation adopted this way counts as misleading adoption. These counts describe which proposed values were retained. They cannot establish a person's intent.

## Privacy and limitations

Only a loopback HTTP server is started. A random capability in the launch link is removed from the browser address bar and required on every API call. The server checks the Host, Origin, JSON content type and request size. It serves only three static files, suppresses request logs and has no analytics or upload route. The browser uses no cookies or local storage. Closing the tab requests discard, with an idle expiry as a backup. Test inputs briefly enter private worker staging during execution. Use only the fictional data.

The study is short, unblinded and limited to simple pure-Python functions on one machine. Carryover, local model latency, practice effects and selective sharing can influence outcomes. A complete block balances assignment but does not establish statistical power. This design cannot show that a real GitHub issue was fixed or predict the productivity of a broader population.

## Check the study software

```sh
STILLBROKEN_TEST_BOX=macos "$PYTHON" -EsBS -m unittest discover \
  -s tests -p 'test_study_repository*.py' -v
```

The named backend is required for the live fixture check. Without an explicit selection, unsupported hosts can skip that integration test. The tests cover assignment, repeated evidence, incorrect proposals, stale answers, expiry, cancellation, consent, private import, paired scoring and loopback request validation. Browser rehearsals should also exercise both modes, narrow and wide layouts, the discard dialog and the opt-in download in a disposable profile. Delete any scripted QA files immediately and keep them out of participant directories.
