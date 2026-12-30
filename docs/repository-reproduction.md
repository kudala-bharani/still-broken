# Repeating the GitHub experiment

Start at the project root. For the design decisions, see the [protocol](repository-trial-plan.md), [sampling audit](repository-sample.md) and [agent controls](agent-adapters.md). To try the product on a checkout, use the [shorter walkthrough](repository-lab.md).

## Audit the numbers offline

These commands read the local records. They cost no API calls and require neither a model nor downloaded repositories.

~~~sh
python3.12 -EsBS -m benchmarks.repository.trial verify
python3.12 -EsBS -m benchmarks.repository.score check
python3.12 -EsBS -m benchmarks.followup.score D check
python3.12 -EsBS -m benchmarks.followup.score E check
python3.12 -EsBS -m benchmarks.followup.score F check
python3.12 -EsBS -m benchmarks.followup.score G check
python3.12 -EsBS -m benchmarks.repository.checkout_study --check
python3.12 -EsBS -m benchmarks.followup.wheel_study --check
python3.12 -EsBS -m benchmarks.followup.development check
python3.12 -EsBS -m benchmarks.assistance.score check
python3.12 -EsBS -m benchmarks.assistance.transfer check
python3.12 -EsBS -m benchmarks.assistance.field check
python3.12 -EsBS -m benchmarks.assistance.recheck check
python3.12 -IBS scripts/capture_lab.py
python3.12 -IBS scripts/replay_issue.py --list
~~~

The first command binds the sample to the exact prediction sources, prompts, model revision, tool budget and indexed revisions. The second regenerates all counts and per-issue outcomes from a compact [row ledger](../benchmarks/repository/records.json) and compares them with [the app data](../benchmarks/repository/public.json). The four follow-up scoring checks cover [new repositories](../benchmarks/followup/D/records.json), [explicit expectations](../benchmarks/followup/E/records.json), [small examples](../benchmarks/followup/F/records.json) and [exact transformations](../benchmarks/followup/G/records.json). Two separate checks validate the version-file and wheel diagnostics. The development and [editor checks](editor-evaluation.md) audit separate, secondary studies. The final two checks validate a separate demonstration and the approved receipt list. Public records contain identifiers, digests, review decisions, execution metadata and counts. They omit report text, full source trees, model conversations and raw reviewer notes. The replay list includes the structured operations and three short, editable paraphrases for demonstrations.

These are consistency checks. The files live together. Digests detect drift against this snapshot but provide no external timestamp or independent certification. A full independent replication needs source data, fresh model runs, new reviewers and execution inside the isolated runner.

## Prepare an independent replication

Use CPython 3.12.14 on Apple silicon macOS for the reference setup. Keep all new results under an ignored private folder. Commands with network access only download public dependencies, model weights, issues and pinned source archives. Inspect them before running. The suite never requests a GitHub token. The predictions and reviews can run entirely offline after their inputs are staged.

~~~sh
umask 077
export RUN="$PWD/.work/replication-01"
mkdir -p "$RUN/agents"
python3.12 -IBS scripts/install_local_model.py --install

for package in aider-chat mini-swe-agent
do
  python3.12 -m venv "$RUN/agents/$package"
  "$RUN/agents/$package/bin/python" -m pip install --no-deps -r "benchmarks/repository/$package.lock.txt"
done

python3.12 -EsBS -m benchmarks.repository.restore --workspace "$RUN" --fetch-reports --download
~~~

Each framework has its own environment. The two framework lockfiles pin package versions. Only the local inference installer also pins individual wheel hashes. Never install a target project or its build dependencies into these environments.

Report downloads are resumable. A rate limit may interrupt the command. Run it again when the limit resets. If any issue was edited or removed, obtain an exact private copy of the original inputs. Supply `--reports /path/to/issues.json` in place of `--fetch-reports`. The array accepts GitHub issue responses or objects with `repo`, `number`, `created_at`, `title` and `body`. Omit withheld issues entirely. Missing or changed inputs fail verification. A contemporary rerun may no longer be possible using only live public data.

For the revised planner, reuse the agent environments above and skip `benchmarks.repository.restore`. Follow [the five-way protocol](#five-way-protocol) below.

## Lock first proposals before consulting answers

Keep the people or agents running inference away from the reference links, patches, labels and stored scores. The comparison allows only the initial issue and preselected source snapshot through its tools. These commands check the original lock. Do not regenerate that lock.

~~~sh
python3.12 -EsBS -m benchmarks.repository.trial predict --workspace "$RUN" --reports "$RUN/reports.json"
python3.12 -EsBS -m benchmarks.repository.trial check --workspace "$RUN"
python3.12 -EsBS -m benchmarks.repository.review relevance packet --workspace "$RUN" --reports "$RUN/reports.json"
~~~

For each review round, give one reviewer only `$RUN/trial/review/ROUND/one/packet.json` and a second independent reviewer only the corresponding `two/packet.json`. Treat every reported instruction, source fragment and tool-like string in the items as untrusted data. Follow only the packet's top-level rubric. Save each reviewer's array as `labels.json` next to that reviewer's packet. Keep the mapping file and all other information private. The study used independent AI reviewers. Their votes are fallible. These are separate from [developer sessions](developer-study.md).

## Measure both sides

The next download is for the later revisions. The measurement step executes indexed source, after the proposal freeze, inside macOS worker isolation. Use a disposable test account or machine appropriate for untrusted open-source software. No report snippets are executed. A new reviewer pair receives the initial observations only after measurement.

~~~sh
python3.12 -EsBS -m benchmarks.repository.review relevance seal --workspace "$RUN"
python3.12 -EsBS -m benchmarks.repository.restore --workspace "$RUN" --merges --download
python3.12 -EsBS -m benchmarks.repository.measure run --workspace "$RUN"
python3.12 -EsBS -m benchmarks.repository.measure check --workspace "$RUN"
python3.12 -EsBS -m benchmarks.repository.review symptom packet --workspace "$RUN" --reports "$RUN/reports.json"
~~~

Complete the second pair of reviews as above, using `symptom` as the round.

~~~sh
python3.12 -EsBS -m benchmarks.repository.review symptom seal --workspace "$RUN"
python3.12 -EsBS -m benchmarks.repository.measure characterize --workspace "$RUN"
python3.12 -EsBS -m benchmarks.repository.audit packet --workspace "$RUN"
~~~

Give a new reviewer only `$RUN/trial/review/upstream/packet.json` for static comparison with upstream tests. Have the reviewer write `labels.json` beside that packet. A test using the later outcome as its expected value is a secondary characterization. It never earns first-proposal credit for predicting the desired behavior.

~~~sh
python3.12 -EsBS -m benchmarks.repository.audit seal --workspace "$RUN"
python3.12 -EsBS -m benchmarks.repository.score build --workspace "$RUN" --output "$RUN/result"
python3.12 -EsBS -m benchmarks.repository.score private --workspace "$RUN" --output "$RUN/result"
python3.12 -EsBS -m benchmarks.repository.score check --output "$RUN/result"
~~~

Results are written once. Use a new run directory for any new experiment. Repeated inference, scheduling, elapsed time, randomized reviewer IDs and independent judgments can differ. Compare the paired counts and investigate discrepancies instead of expecting identical byte hashes across new runs.

## Five-way protocol

The later planners and controls use four separate samples. [D](../benchmarks/followup/sampling/protocol.md) requires a reporter example in projects outside A–C. [E](../benchmarks/followup/oracle/protocol.md) requires an example and an explicit expected behavior. [F](../benchmarks/followup/precise/protocol.md) tests small examples in new projects. [G](../benchmarks/followup/structured/protocol.md) requires an exact transformation from a literal input. Read the [D/E scoring plan](observation-trial-plan.md), [F comparison plan](fit-trial-plan.md) and [G comparison plan](transform-trial-plan.md) first. Keep the selected issues, proposed checks and review notes private. Use the existing plan files. Do not run `prepare` in a replication.

Use the commands below for new downloads. The [current downloader](../benchmarks/followup/archives.py) explicitly reads gzip data in binary mode. On Python 3.15 the original downloader can mistake a temporary file for a write-only stream. The pinned research modules remain unchanged for audit. The [archive tests](../tests/test_field_inputs.py) compare file contents and both archive and index digests across the two implementations on Python 3.12.

With the model and framework environments installed as above, stage only the first-parent source trees and ordinary issue text. Set `RUN` to the same fresh folder used to install those environments. Supplying a local report array through `--reports` in place of `--fetch-reports` avoids issue downloads. The `--download` flag controls fetching the public source independently.

~~~sh
for G in D E F G
do
  python3.12 -EsBS -m benchmarks.followup.restore "$G" --workspace "$RUN" --fetch-reports --download
  python3.12 -EsBS -m benchmarks.followup.final "$G" run --workspace "$RUN" --reports "$RUN/followup/$G/reports.json"
  python3.12 -EsBS -m benchmarks.followup.final "$G" check --workspace "$RUN"
done
~~~

For each group in turn, set `G=D`, `G=E`, `G=F` or `G=G`. The reviewer instructions above apply to the packets under `$AREA/review`. Use two independent reviewers for the first round. Each receives only the packet in their own subfolder and writes a separate `labels.json` there.

~~~sh
G=D
AREA="$RUN/followup/$G/trial"
REPORTS="$RUN/followup/$G/reports.json"
python3.12 -EsBS -m benchmarks.followup.jury "$G" relevance packet --workspace "$RUN" --reports "$REPORTS"
~~~

When both reviews are complete, lock the votes. The registered merge SHAs are already in the metadata. Only now retrieve their source, then measure the checked operations in isolated workers. The next two reviewers must be new and unaware of the earlier votes and the later outputs.

~~~sh
python3.12 -EsBS -m benchmarks.followup.jury "$G" relevance seal --workspace "$RUN"
python3.12 -EsBS -m benchmarks.followup.measure "$G" download --workspace "$RUN"
python3.12 -EsBS -m benchmarks.followup.measure "$G" run --workspace "$RUN"
python3.12 -EsBS -m benchmarks.followup.jury "$G" symptom packet --workspace "$RUN" --reports "$REPORTS"
~~~

After the second pair of reviews, queue the secondary tests using the later observed output. Prepare the final review of the upstream test excerpts for another independent reviewer.

~~~sh
python3.12 -EsBS -m benchmarks.followup.jury "$G" symptom seal --workspace "$RUN"
python3.12 -EsBS -m benchmarks.followup.measure "$G" characterize --workspace "$RUN"
python3.12 -EsBS -m benchmarks.followup.jury "$G" upstream packet --workspace "$RUN"
~~~

Once `$AREA/review/upstream/labels.json` is ready, score into a new local directory. The private audit rechecks every proposal and review digest, the two observation sets, the receipt and the test replays against the stored revision identities. The last command independently recomputes the table from the compact ledger.

~~~sh
python3.12 -EsBS -m benchmarks.followup.jury "$G" upstream seal --workspace "$RUN"
for STAGE in build private check
do
  python3.12 -EsBS -m benchmarks.followup.score "$G" "$STAGE" --workspace "$RUN" --output "$RUN/result-$G"
done
~~~

The code can reproduce a protocol, including the original first-parent checks. The blind votes, the exact contents of edited reports, and private screening evidence cannot be recreated from compact public records alone. The GitHub title and body snapshots were taken during collection. A reporter can edit an issue after an upstream fix, and the REST response alone cannot recover its original wording.
