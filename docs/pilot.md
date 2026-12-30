# Reviewer pilot

**No human pilot has run.** Does an editable local AI suggestion help a Python reviewer choose the right test and give the right release advice? This protocol defines the comparison. Automated checks use pinned wheels and test fixtures. There are no participant results or measured time savings.

## Prepare the pilot

Use the same local build, [pinned wheels](runner.md), computer and browser throughout. From the project root, verify the references and open the workbench.

```sh
python3 -m benchmarks.pilot --check
python3 -m stillbroken serve --open
```

The check verifies four schedules and reruns four reference plans over 19 release rows. It checks the family, exact inputs, reported release, Python target, default releases, worker errors, action and candidate. It uses no AI predictions or human sessions.

1. Set the number of four-person blocks before collecting answers. Invite volunteers familiar with Python reports who have never seen these cases or the key. Facilitators can use **Practice**. It reuses the study reports and disables export.
2. Shuffle A through D for each block and assign one schedule per person. Tally starts and withdrawals by schedule without names. Explain the recorded fields, local access and deletion date. Participation and file sharing are optional.
3. Open **How it works → Reviewer pilot** or `/?pilot=A` with the assigned letter. Read the decision guide, then choose **Start review**. Avoid coaching, outside tools and repeat attempts.
4. **Record answer** is final. **Next report** ends an untimed break. Reviewers may skip any report. Ending or reloading discards the session.
5. After all eight reports, reviewers can choose **Download session JSON**. With permission, keep one download per person in a private local folder outside the project. Clear the tab between people. Delete downloads on the agreed date.

The pilot keeps answers in browser memory. It never uploads a session, publishes results or posts a reply. Clearing the tab leaves downloaded files in place.

## Run the comparison

Each person sees eight synthetic English reports once. Both conditions offer the same test library, editable inputs, default releases, worker, decision guide and release matrix. The app hides its decision and candidate. The Python target filters metadata. Checks run on the host interpreter.

**Manual** starts without a selected test. **Assisted** adds the default local classifier’s proposal. A ready plan fills in a test and inputs. Reviewers can change them, check the reported release and Python target, and rerun.

Run a suitable test before giving release advice. Inspect symptoms and controls. Pick the earliest eligible pass after the last failure with passing evidence through the latest tested release. Exclude withdrawn and incompatible releases. Ask for clarification if key details are missing. Mark a report outside scope if the library measures a different behavior. Both options remain available after a run.

| Schedule | Report order | Manual (M) and assisted (A) |
| --- | --- | --- |
| A | p01 through p08 | M A A M A M M A |
| B | p01 through p08 | A M M A M A A M |
| C | p08 through p01 | M A A M A M M A |
| D | p08 through p01 | A M M A M A A M |

A complete block places every report once per condition in each half. Each person gets two supported reports, one ambiguous report and one outside scope per condition. Only one upgrade per condition is justified.

## Score completed sessions

From the project root, supply only the agreed downloads. The scorer prints aggregate JSON locally and needs no wheels or AI calls.

```sh
python3 -m benchmarks.pilot "$HOME"/review-sessions/review-*.json
```

Files contain schema and study IDs, schedule, a random UUID4 session ID and eight ordered answers. Each records task ID, condition, final route, action, candidate version or null, elapsed and hidden milliseconds, and completed run count. Files omit names, reports, typed inputs and evidence.

Invalid, incomplete, duplicate or mismatched records stop the whole batch. A fresh ID cannot detect a repeat participant. Report withdrawals separately and flag unequal schedule counts.

| Measure | Calculation per reviewer and condition |
| --- | --- |
| **Exact decision**, primary | Match route, action and exact candidate together. Divide by four. Skips count as incorrect. |
| Correct route | Match the test family, clarification or outside-scope choice. Divide by four. |
| Overconfident upgrades | Count upgrades on the three trials without an eligible candidate. Divide by three. A wrong version on an eligible trial fails exact correctness. |
| Time on correct decisions | Subtract hidden-tab time, then take the median across exact decisions. Only reviewers with a correct decision in both conditions contribute time pairs. |

For each rate, the scorer averages each person’s assisted minus manual difference in percentage points. For time, it reports the two condition medians and the median of paired differences in milliseconds. Negative time differences favor assistance. It reports excluded pairs and returns null without pairs. Visible idle time, proposal latency and worker time count. Different correct subsets can change timing, so interpret it alongside accuracy and risky upgrades.

## Limits and audit trail

The [answer key](../benchmarks/pilot.json) was frozen before inspecting planner predictions. Missing lookup details and an unknown option declaration warrant clarification. Sampling order and ANSI color retention fall outside the library. The [scorer](../benchmarks/pilot.py) verifies the key’s digest and binds the study ID to the key, assignment, catalog and model metadata. Keep the key away from participants.

This small, unblinded comparison covers three packages. Carryover between conditions remains possible. Exports capture final choices and cannot establish parameter fidelity. Future results would describe this sample and workflow only.
