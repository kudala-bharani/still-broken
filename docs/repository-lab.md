# Reproduce a Python bug in a local checkout

The repository lab takes one bug report and a local source tree. It suggests an operation that you can edit. After you approve it, independent Python workers measure that operation. Add a second checkout or a local Git revision to find out if the behavior changed.

Use the lab for a small Python example with observable inputs and outputs. If the report needs a running service, a native extension, a configuration file, hidden state or dependencies outside the indexed source and standard library, use the source explorer to find relevant tests. Keep your full development environment for the actual integration test.

## First run

Open **Launch Still Broken.command** on a Mac, or run it from the extracted package.

```sh
sh './Launch Still Broken.command'
```

The sample is a tiny, deliberately broken timesheet library called `shiftlog`. Both versions are ordinary local projects. Compare the [original source](../workbench/fixtures/before/src/shiftlog/clock.py) with the [updated source](../workbench/fixtures/after/src/shiftlog/clock.py). No application code recognizes their APIs by name.

1. Try **Break deduction** with the optional local model. Otherwise choose **Overnight shift**, which includes a complete Python assertion. Select **Analyze report**.
2. Check the proposed call against the highlighted report and the implementation. Select **Preview test**. You can change the arguments, expected value or exception. With **Observe only**, the experiment measures the result without generating an assertion.
3. Select **Run on both**. A 22:30 to 02:30 shift with a 15-minute break should pay for 225 minutes. The first implementation returns 0. The second returns 225. The explicit midnight example changes from −1,410 to 30 minutes.
4. Expand **Worker evidence** to inspect the attempts. Save a test or a JSON receipt. Use **New report → Replay receipt** to review it and rerun it against the same snapshots.
5. Try **Same result**. Both versions format 75 minutes as `1:15`. The requested value `2:15` looks incorrect. A failing test is a reason to examine the requirement.

**Missing input** is a useful failure case. When a report does not specify enough information, an appropriate next step is to ask for a concrete example. You can still search for source, select a test and enter a call manually.

### Spot a setup problem before running

When you review an editable call, **Check package setup before running** appears if the index suggests an unresolved import, unexpected package root, missing module or installed version lookup. Expand it to see the file and line when available. **Review project setup** opens the existing project dialog. If two revisions supply identical Python files for execution, the app flags that separately. Check the revision pair and excluded files before interpreting a result.

This optional check reads the existing source index. It cannot import the project, install a package, change the call or approve a run. The advice updates with the preview. A missing warning gives no guarantee that the package will load. See the [measured limits](test-drafting.md#can-the-app-warn-you-before-you-run-the-test).

## Replay a real report

### Start without a saved test

Choose **GitHub cases → Start from report** in the sample project. All 16 original examples are listed, including the blocked ones. Select **Start G02** to work through [num2words #346](https://github.com/savoirfairelinux/num2words/issues/346). The title and description come from the issue. Choose **Analyze report** to run the planner on that text and the earlier code. Check the selected operation, result and citation, then select **Preview test**. Only **Run on both** executes the call.

![The live editor pairs a call on line 13 with the Turkish translation on line 5.](images/report-citation.png)

To try the other GitHub samples, change **Report sample** or type a complete identifier in **Find a report**. An exact ID switches to the right group. Select **All reports** to search by repository or issue number across samples. Both successes and misses are listed. When the source exceeded the study limit, the app shows the reason and offers no run. On a new installation, expand **Get the report and both revisions** for the command to retrieve the public inputs.

For a model comparison, try **O16**. Analyze the JSONata issue with **Literal examples** first. The call appears but its answer is open. Restore the original report, enable the installed model and analyze it again. Confirm `False` against line 15 before running both revisions. The maintainers also tested `false = 0`. That is a separate case.

Two optional review actions help when the first proposal leaves the answer open.

- **Review count** is available for a literal example with a simple print loop and an explicit count. Check the cited sentence and loop. This measures the number of items yielded, leaving their contents unchecked. You can try it on L08.
- **Review changed line** is available after a stable text difference on a direct call. It copies the first changed line from the target into an editable test. The slice keeps the line ending and checks fixed character positions. Confirm the desired behavior independently. A measured result can itself be wrong.

Choosing either action opens a new preview. Execution still needs separate approval. Both are follow-ups outside the study scores.

The editor uses no previous test, expected result, comparison source or receipt to make a proposal. If the study generated a file, the interface receives its SHA-256 for comparison after the check. Even an identical test is a new investigation on a known report. It has no effect on the study. You can edit the text, switch off the model or use **Restore original report**.

~~~sh
PYTHON="$(sh './Launch Still Broken.command' --python)"
"$PYTHON" -IBS scripts/start_report.py --list
"$PYTHON" -IBS scripts/start_report.py G02 --fetch --open
~~~

The final command retrieves missing public inputs for one case. Omit `--fetch` on a machine that already has them. The issue must match the study’s text hash, including capitalization and internal whitespace. If it changed, the editor cannot load it as an exact study input. **Import issue** can still start a separate investigation with the current wording. The report cache at `.work/replays/issues` stays outside the distribution. Opening a report from the picker never downloads anything.

### Inspect a saved check

The sample project has a **GitHub cases** button. Each classic replay is tied to the measured source and operation. Select **E11** to inspect a short [Marshmallow issue](https://github.com/marshmallow-code/marshmallow/issues/2869) from an evaluation. A choice label without a choice used to create a phantom option. The test expected an empty list before either revision ran. F02, G02, C12 and B01 demonstrate how to write a characterization test **after** seeing the fix. A55 is an observation from one revision.

To open a case directly, use the offline bundle or [build the frontend](../README.md#run-locally) first. List the cases, then open E11 or substitute another ID such as G02.

```sh
sh './Replay GitHub Case.command' --list
sh './Replay GitHub Case.command' E11 --fetch --open
```

The bundle includes measurements and the Shiftlog sample. Only `--fetch` downloads missing project snapshots from GitHub. Omit it to use the local cache. Each `--open` starts a separate replay server. Press Ctrl+C to stop it.

Select **Try a simplified report** in E11, F02 or G02 to work through an editable paraphrase with the current planner. The workbench keeps the original result. For [TOMLKit #737](https://github.com/python-poetry/tomlkit/issues/737), check the space before the closing bracket and the trailing newline. The earlier agent detected a change without predicting the result. The current planner treats an explicit request for lossless conversion as a request to preserve the input exactly. This is an exercise on an inspected case.

For **G02** in **Classic cases**, zero in Turkish originally gave an empty string. There are two additional ways to investigate it.

1. **Try a paired example → Analyze report**. The report links the numeral `0` to the desired word under an expected-output heading. The planner should fill in `'sıfır'`. Check both dotless letters, open the cited line and examine the generated test. Select **Run on both**. The old version should fail and the newer one should pass. This draft has its own evidence. It leaves the original evaluation intact.
2. **Try a simplified report**. With the installed model, opt in to **Find expected-result evidence**, then select **Analyze report**. Check the cited line in the editable paraphrase and read its context. The optional reader can point to the wrong text, so it leaves the answer open. To test the stated spelling, choose **Returns** in **Expected behavior**, type `'sıfır'` with the quotes, preview the file and select **Run on both**. Check both dotless letters. This [editor decision](editor-evaluation.md) came from a failed experiment on real reports.

The original GitHub archive, the new predictions and the assisted follow-ups are separate entries. G02 in the original archive was completed after execution. In the [new evaluation](test-drafting.md), the agent proposed the same expected word before running either revision, on a report already known from development.

For the new predictions, run `python3.12 -IBS scripts/replay_prediction.py --list`. For the six assisted cases, run `python3.12 -IBS scripts/replay_assisted.py --list`. Select **G15** to see why changing the base revision affects attribution. **K08** shows how a dependency affects execution. The original run could not import `pyexcel`. With two pinned wheels in the isolated worker, the unchanged test reproduced the incorrect sheet order. Both the original and assisted receipts are available in **Benchmarks → Repository lab → K → v10 → K08**. The assisted source cache stays on the original Mac.

A matching receipt requires identical snapshots and the same backend. **Review saved call** restores the case after edits. If you opened the case from the sample’s **GitHub cases** dialog, **Back to sample** returns to your draft.

## Bring a project

Double-click **Open Python Project.command** on macOS, or pass paths at launch. Use the root of the Python project, including its `src` directory where applicable. The server chooses a fresh loopback port for a custom project.

```sh
# Compare one Git commit with local edits. The selected commit is the first side.
sh './Launch Still Broken.command' --project '/path/to/project' --base-ref HEAD

# Compare two already available trees.
sh './Launch Still Broken.command' --project '/path/to/before' --against '/path/to/after'

# Check one snapshot.
sh './Launch Still Broken.command' --project '/path/to/project'
```

Launching reads a bounded set of Python files. The [index](repository-index.md) includes definitions, source locations, aliases and nearby tests. Neither a Git checkout nor dependency installation is needed for the comparison. A Git comparison requires local objects in a standard repository. The browser cannot request a different root. Restart the process to pick up edits.

For a package that needs generated version metadata, review [version file support](checkout-support.md). For a pure-Python import outside the checkout, use one or more [local dependency wheels](dependency-wheels.md). A package looking up its own installed version can sometimes use [temporary distribution metadata](checkout-support.md#temporary-distribution-metadata). If the index skipped an oversized module that contains a dictionary, see [large Python dictionaries](checkout-support.md#large-python-dictionaries). These exploratory modes each record a distinct execution identity and are excluded from strict scores.

**Import issue** brings in the title and body only. It does not change the active source tree. Open the matching checkout first. Use it only for a public GitHub issue. It sends the repository name and issue number to GitHub for a read-only request. Paste the title and description to stay offline. Remove secrets first. The language model never needs an API key.

### What the planner actually does

The local parser first looks for calls whose arguments it can bind to the indexed API. One explicit, unambiguous assertion can bypass inference. Otherwise the model receives ranked candidates, bounded code excerpts, nearby tests and numbered report lines. It can look up a definition, read more source, select a candidate, propose one typed call or request clarification. All tool decisions go through [the same library](../workbench/tools.py). No shell or patch tool is present.

The current planner can follow literal assignments, nested calls, simple comparisons, slices, truth tests, reversed iteration, straight-line `unittest.TestCase` examples and matched console sessions with a labeled expected result. It can trace some [package exports](bound-exports.md) back to a default instance. The source view exposes the actual call. A new instance can behave differently from a shared one.

A direct assertion or an unambiguous `# fails` comment can settle the choice without an inference request. The parser separates console input from output. It drops examples with ambiguous bindings such as a mutated list or an overridden name. [Expectation rules](intent.md) prefer explicit evidence. If the reporter permits two strings, a membership check can represent both. The planner has no access to the later source, the result of running the call or the text of the eventual fix.

The [final observation check](intent.md#binding-the-request-to-the-last-operation) looks for exact output blocks, lossless round trips and a small set of explicitly printed or copied results. It can remove an expectation from an intermediate value. Each inference appears with the evidence. [Return type and deep copy](projections.md) inspect one narrow property of a result.

The [result reader](test-drafting.md) checks whether a proposed answer belongs to that input. It can match a line from an expected console session, a named variable or a row with separate expected and actual columns. It can ask the local model to select and confirm a complete candidate without letting it invent an answer. Where a display is the only evidence, a test may check `str(call)` or `str(call).splitlines()`. The first checks text. The second checks the displayed lines and ignores line-ending conventions and a final terminator. Neither proves a particular return type. A non-None check says even less about the resulting object. The preview identifies the scope. Editing the proposed check clears its link to the original evidence.

The planner must cite the input in the report. It can still choose the wrong function or misunderstand a requirement. The review screen exposes the call, editable expectation and evidence. **How the check was planned** shows actions, rejections, latency and token counts. The log contains no private reasoning.

| Guardrail | Default |
| --- | --- |
| Proposal budget | Up to four model turns, 384 generated tokens per turn, 12,288 input tokens per turn |
| Optional evidence search | Off by default. At most one additional local request with 64 output tokens and a 45-second request limit. The extra call appears in token accounting |
| Wall time | 90 seconds for planning, at most 45 seconds per model request, 6 seconds per isolated observation |
| Approval | Single-use preview tied to the validated call, expectation and receipt. Expires after 10 minutes or eviction from the most recent 24 previews |
| Background jobs | Two worker slots, at most eight active and queued jobs combined. Identical live jobs share work. A running cancellation continues to occupy a slot until reaped |
| Retention | Last 24 finished jobs, at most 15 minutes in memory. Activity can clear them. Current page state and exported files are separate |
| Local GPU | One serial model process with an idle release after five minutes. Cancellation or a protocol failure can restart it |
| Verdict | Two fresh attempts per snapshot must agree. If there is an expectation, an additional fresh worker must replay the exported unittest on each side |

Select another proposed example to see its own quotation and expected value. **Reset** returns to the initial proposal. A result adopted from an earlier observation needs independent review.

**Activity** shows queue occupancy, recent jobs, completed work, failed and cancelled jobs, token counts, rejected tools, discarded expectations and execution totals. Numerical counters reset on process restart. Durations summarize recent completed jobs. API fees exclude the Mac, power and human review. Jobs are in process and do not survive a crash. This is a single-user application. Use a trusted computer and browser.

## Make the result useful to another developer

The **Expectation source** panel distinguishes a result taken from the report, a manual edit and a value copied from a measured revision. Check any cited line in context. Copying the fixed output makes a useful characterization test, but it cannot demonstrate that the agent predicted the answer. The editor asks for a fresh approval. It preserves dictionary key types, tuples, byte strings and other supported literals during this step.

The source explanation belongs to the current tab. Editing an imported report removes its issue link. A restored or imported receipt can establish the check and result, but does not store how the expectation was chosen. The app reports that origin as unknown.

Use **Copy summary** for a Markdown note with the call, repeated observations, test status and a receipt identifier. Review its preview before sharing. Copying does not contact GitHub. Credentials and private paths can have unexpected formats, so even a screened note may need edits. Treat downloaded tests and receipt files as private. A receipt contains actual arguments and results. Replaying always compares with the original file until you edit the check.

### Run the downloaded test

Choose **Download test** on a verified result. Review the generated file before running it. In a trusted Python environment with the intended package installed, open the directory containing the file and use **Copy test command**. This invokes `python -m unittest -v` with the exact filename. A missing file should produce an error. Check that exactly one test ran and read its outcome. Zero tests is inconclusive. For the isolated two-revision check with the original snapshots, use **Replay receipt** instead.

### Read an assertion in context

A field check has a narrower meaning than a whole-object check. In **L06** the reader follows the result of a parser call to the first parameter’s name. The test can detect a wrong name there. It cannot tell you whether every other field is correct. With an exception check, confirm both the exact operation and the exception type. Setup errors cannot satisfy an expected exception.

If the app finds a result but leaves out a necessary assumption, edit the draft or ask the reporter for an example. In **L03**, a list of expected names looked plausible, and the generated test even failed and then passed. Both reviewers still rejected it because the report left the exact return type open. The test received no credit.

### Keep working after a blocked run

1. In **Preview test**, choose **Save unverified draft**. The file keeps the exact Python source. It starts with `unverified-` and ends in `.py.txt` to prevent automatic test discovery. After review, rename it to the exact `test_regression_….py` name shown in the preview. After a blocked run, the same draft is available with the result. If you only observed a call, choose **Set expectation** first. Only use a value or exception you can justify.
2. Save the original receipt before restarting with a missing dependency or different checkout. The receipt records the failed attempt. The draft alone cannot reproduce the environment.
3. Open **Replay receipt** on the report screen with the new setup. Strict replay checks the original setup and rejects a mismatch. Choose **Reuse as new draft** to bring over only the requested call and expected result. The app checks the saved file, validates the call against the open project, then requires your approval again. It discards old observations and verdicts. If the module name changed, enter the revised call manually. Check all downloaded files before running them in a trusted environment.

Four of the five blocked [original predictions](test-drafting.md#the-five-inconclusive-tests) retained their exact test source after a setup or revision change. G13 needed a different import path and check. The five original results stay inconclusive.

If a package import fails, the app uses static import statements to suggest modules worth inspecting. An import hint is a clue, never an instruction to install an unverified package. Check the project’s packaging information and see [version support](checkout-support.md) and [local wheels](dependency-wheels.md). If a returned object cannot be represented, review a narrower observation such as its length or type. This starts with the expected value cleared and requires your approval again. The earlier inconclusive run stays in Activity.

## Optional model installation

The packaged ZIP contains the interface, source, reviewed releases, fitted classifier, embedding index and local example projects. The generative model is an optional download. Use CPython 3.12 on an Apple silicon Mac with enough memory for local inference. The reference installation takes about 2.6 GiB on disk.

```sh
python3.12 -IBS scripts/install_local_model.py --install
python3.12 -IBS scripts/install_local_model.py
sh './Launch Still Broken.command'
```

The [installer](../scripts/install_local_model.py) creates `.work/agent`, installs pinned binary wheels and verifies each file against the [model manifest](../workbench/model.lock.json). The second command checks the weights without downloading anything. The worker uses [MLX LM](https://github.com/ml-explore/mlx-lm) and a [4-bit conversion](https://huggingface.co/mlx-community/Qwen3-4B-Instruct-2507-4bit) of [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507). It uses only local weights and disables Hub network use and remote model code.

Do not copy a Python virtual environment between machines. Reinstall on the destination. When the model is absent, the repository lab supports literal examples, source search and manual entry. To force this path, launch with `--literal-only`. The curated release classifier and the experimental repository planner have separate settings.

## Run without the browser

From the root of this project, choose a Python interpreter and confirm the worker is available. The following commands operate on the sample. Add the same `--project` and snapshot options to each command for your own checkout.

```sh
PYTHON="$(sh './Launch Still Broken.command' --python)"
"$PYTHON" -EsBS -m workbench doctor
"$PYTHON" -EsBS -m workbench analyze --example 1 --literal-only

# Analyze a report from stdin without executing the reported code.
printf '%s\n' "I expected 30 from shiftlog.elapsed_minutes('23:45', '00:15')." |
  "$PYTHON" -EsBS -m workbench analyze

# Provide a reviewed call. The two output files must be new.
"$PYTHON" -EsBS -m workbench check \
  --call "shiftlog.elapsed_minutes('23:45', '00:15')" --want 30 \
  --test test_overnight.py --receipt overnight.json

# Preview first. Only the second command executes it again.
"$PYTHON" -EsBS -m workbench verify overnight.json
"$PYTHON" -EsBS -m workbench verify overnight.json --run
```

For `analyze`, opt in to the same citation reader with `--find-evidence`. An entry in `suggestion.citation` contains report lines and nearby context. It never fills a missing expectation. The model is required for this extra step.

Use `--raises ValueError` for a specific exception. With neither `--raises` nor `--want` the CLI only observes. For string literals include the Python quotes, as in `--want "'1:15'"`. Only a verified test is written. A successful `check` exit means the experiment was conclusive. Inspect the verdict to see if an expectation passed. A successful `verify --run` requires the fresh receipt to match.

The exported test is a standalone Python file. It imports the target package and belongs in a trusted test environment. A receipt contains literal inputs, expected and actual values, test and snapshot digests, and the backend name. It omits the original report, source and timestamps. The checksum detects changes and does not identify an author. Review exports for private data before sharing.

## Execution and limits

See [the isolation guide](repository-isolation.md) for macOS, Docker and Podman, including the local image ID and worker canary. Server startup checks isolation with a tiny package. When that check fails, planning and search remain available. The runner never retries through an unrestricted Python process.

One stable input does not establish that a bug is fixed in general. A change across a merge can be unrelated to the complaint. An output adopted from the second snapshot is a characterization until a maintainer confirms the intended behavior. The repository lab gives no package upgrade advice.

[Sampling](repository-sample.md) · [Protocol](repository-trial-plan.md) · [Agent adapters](agent-adapters.md) · [Developer study](developer-study.md)
