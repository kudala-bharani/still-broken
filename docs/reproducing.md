# Reproduce the workbench

The default application needs a supported CPython and a browser. It imports pinned, pure-Python wheels from temporary directories. It never installs them into the host Python environment.

## What passed on the reference Mac

On December 28–29, 2026, the following checks ran on macOS with Apple silicon. These are local test results. They provide no compatibility guarantee for untested systems.

| Check | Observed result |
| --- | --- |
| Python verification and historical replay | Passed on CPython 3.11.18, 3.12.14, 3.13.18, 3.14.11 and 3.15.3. The exact-runtime comparison used 3.12.14. |
| Unit and integration tests | The JavaScript suite passed 62 tests. The Python suite runs with `scripts/verify.py`. The exhaustive release test covers 91 test and version combinations. |
| Local ranking in the interactive file | All 2,436 class scores agreed with the Python reference across 203 inputs on Node 24.22.3. |
| Local search in the interactive file | 78 prompts across three methods. All 541 lead pointers and 750 additional pointers matched the Python reference. |
| Editor audit | 150 reports, including 30 new pairs. All three policy simulations reproduced with 79 distinct plans and 401 release rows. |
| Recommendation recheck | 350 synthetic reports, 240 new GitHub reports through the whole editor, 342 more for release attribution and eight historical controls. Replayed the five earlier versions on their original subsets. |
| GitHub coverage | Verified the five trials, the separate 2026 import study, a new Click search sample and two Markdown release sets. The first-pass view checks 2,034 distinct public issue identities and text fingerprints. |
| Local suggestion model | Refit 19 weights and a bias on 418 pairs. Recomputed the 168 fresh Click choices, including all 76 highlights. |
| Browser QA | The app, boundary tests, scripted pilot and offline case study passed in Chrome, Playwright WebKit and Playwright Firefox. The latest Chromium runs included 110 automated accessibility scans of the benchmark flow and 26 of the interactive file at 12 widths. Earlier cross-browser checks covered the core flows. |
| Optional connections | A separate Chrome run checked live public issue import and native Apple inference. The external chat adapter used mock responses. |
| Offline bundle | Extracted into a separate directory, ran the launcher and checked both release decisions. A locked offline frontend install and rebuild reproduced the same files. |

The pilot used scripted answers in a temporary profile. It collected no participant outcomes. See [the protocol](pilot.md) before running a human session.

## Choose a starting point

**An extracted offline bundle** has `web/dist` and `.work/wheels` ready. Use the project root as the working directory. On a Mac, `./Launch\ Still\ Broken.command --check` verifies the release files and selects a supported interpreter. Run `./Launch\ Still\ Broken.command --verify` for the full offline checks with that interpreter. Run the launcher without arguments to open the browser. `--no-open` starts a fresh instance on an available port.

To [open a local project](repository-lab.md#bring-a-project), run `sh './Launch Still Broken.command' --project .` or give it a project directory. Indexing reads source and test definitions without importing the package. Explicitly approved calls import staged source in isolated workers. The separate [test search](test-search.md) helps locate existing tests. A standalone [exported release test](runner.md#try-an-exported-test-on-a-patch) with `--checkout` imports the specified code in the selected development environment. Use it with a project you trust.

**A source checkout** contains neither generated folder. Use CPython 3.11–3.15, Node 24 and pnpm 11.25.0. The reference environment used Python 3.12.14, Node 24.22.3, macOS on Apple silicon and a local Chrome installation. Run from the root of the project. If `python3` is too old, run `sh './Launch Still Broken.command' --python` to find a supported installation even before the web build exists. Use that quoted path in place of `python3` below and set `PYTHON` to the same path for frontend tests.

```sh
python3 --version
python3 -IBS scripts/fetch_wheels.py
python3 -IBS scripts/fetch_examples.py
python3 -IBS scripts/fetch_wheels.py --verify-only
python3 -IBS scripts/fetch_examples.py --verify-only
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
python3 -EsBS -m stillbroken serve --open
```

The two fetch scripts contact the package file host once for any missing files. Together they verify 77 standard package releases, ten optional historical Markdown releases and five dependency wheels. Installation of frontend dependencies contacts the package registry. Thereafter, regular workbench checks, the bundled examples and the evaluation scripts run offline. Public issue import and optional model endpoints require their own connections.

### Editing Python sources

The study manifests and historical replays depend on exact file contents. The [Ruff configuration](../ruff.toml) lists those Python files as formatting exclusions, including archived versions. Two historical sampling tools keep their original import and statement formatting. Their file-specific lint exceptions are listed there as well. A distribution test compares the exclusions with the recorded source lists. When changing a pinned model or scorer, preserve the original version for replay and document the new experiment separately.

Optional style checks, tested with Ruff 0.17.8, run from the project root.

```sh
ruff check .
ruff format --check .
```

### Troubleshooting

| Symptom | How to resolve it |
| --- | --- |
| The system Python is 3.9 or 3.10 | Select the supported executable explicitly. The Mac launcher looks for several local installations and checks the version first. |
| The workbench shows a setup error | Run `python3 -IBS scripts/fetch_wheels.py --verify-only`. For Example replay also run `python3 -IBS scripts/fetch_examples.py --verify-only`. Inspect any mismatched file before moving it aside. Run the fetcher without the flag to restore missing files. The fetcher will not silently overwrite an invalid copy. |
| A source checkout has no UI | Install the locked web dependencies, then build. The Python server serves the output directory. Opening `web/dist/index.html` directly bypasses the API. |
| Another service uses the default port | Start `python3 -EsBS -m stillbroken serve --port 0`, then use the printed URL. Browser history is scoped to the origin, including the port. |
| A GitHub import fails | Use the editable built-in summary or paste the relevant example. The reader has no token, so anonymous API rate limits apply. |
| A release is missing from an investigation | Review the pinned list in **Edit plan**. Unsupported releases need a new, reviewed pin. A metadata target cannot change the interpreter running the tests. |

For UI development, leave the server running and use `pnpm --dir web run dev` in another terminal. It watches the sources and rebuilds into the same directory. Reload the browser after a change. Restart the server for Python or native model changes.

## Verify locally

With all 92 wheels present, the default suite needs no optional Python packages, API key or browser.

```sh
python3 -B scripts/verify.py
```

This verifies artifact integrity and notices, tests every supported test and release pair, checks the planner and study archives, and replays the reference plans. See [Claim check](claim-check.md) for the 90 synthetic cases and 90 public reports, [search](test-search.md) for 49 Click and 80 pytest issues, and [test strength](strength.md) for the additional mutation checks. The frozen studies retain their original predictions. The web suite checks the [original editor](workflow.md) and replays the [current policy](recommendations.md) through the same selection and review functions. It also verifies the reviewer study schedules and reference answers. The comparison permits a different interpreter version label but still checks the cases, counts, decisions and versions. The separate JSON evidence replay command always compares the actual runtime.

| Option | Additional requirement and behavior |
| --- | --- |
| `--exact-runtime` | Require the same interpreter version as the reference, CPython 3.12.14. |
| `--historical` | Reconstruct the old planner in a temporary directory using the POSIX `patch` tool, then reproduce the earlier decisions. |
| `--web` | Use the installed frontend dependencies to check licenses, formatting and TypeScript, build the UI, run the browser suite, regenerate the interactive case study and test it offline. |
| `--live-lab` | On a Mac, also exercise the installed local model, actual framework adapters, worker isolation and cached GitHub case replays. Requires `--web` and the additional setup below. |
| `--verbose` | Show successful subprocess output, including per-study metrics. |

The browser suite uses Playwright with a local Chrome or Chromium executable, temporary browser profiles and ephemeral loopback ports. Set `CHROME_PATH` if needed. Automated accessibility checks cover a selection of states. Keyboard and screen-reader testing with people remains valuable.

```sh
python3 -B scripts/verify.py --historical --web --exact-runtime --verbose
```

The tests can also use Playwright’s WebKit and Firefox engines. Installing the additional test engines needs a network connection. The commands below keep them inside the project.

```sh
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.work/playwright"
pnpm --dir web exec playwright-core install webkit firefox
for engine in firefox webkit; do
  TEST_ENGINE="$engine" PYTHON="$(command -v python3)" pnpm --dir web run e2e
  TEST_ENGINE="$engine" PYTHON="$(command -v python3)" pnpm --dir web run tour
done
```

The tour tests require a freshly built interactive file. Run the full `--web` command above first, or use `python3 -B scripts/build_tour.py`.

The browser classifier is a JavaScript port of the local ranking stage. The [parity test](../web/tests/parity.test.mjs) compares the fitted Python model and the JavaScript scores across 190 reports and 13 edge cases. It does not claim parity for the Python input extractor, policy or release workers. The separate [retrieval test](../web/tests/search-parity.test.mjs) checks all three search methods, including the exact source locations and additional test matches. The [workflow audit](../web/tests/workflow.test.mjs) uses the actual Python planners and release workers and the browser’s selection and scope functions. It verifies the simulated outcomes assuming every confirmation was granted.

### Inspect the repository evaluation

Follow the [offline audit](repository-reproduction.md#audit-the-numbers-offline) to recompute all seven samples and verify their source pins. The optional [import diagnostic](checkout-experiment.md) also has an offline consistency check.

```sh
python3.12 -EsBS -m benchmarks.repository.checkout_study --check
```

To rerun the live tests, [install the pinned model](repository-lab.md#optional-model-installation) and make the two [framework environments](repository-reproduction.md#prepare-an-independent-replication) in `.work/flagship/agents`. Cache the six [GitHub cases](repository-lab.md#replay-a-real-report) in advance. The default verification needs none of those downloads.

```sh
for id in E11 F02 G02 C12 B01 A55
do
  sh './Replay GitHub Case.command' "$id" --fetch
done
python3.12 -IBS scripts/verify.py --web --historical --exact-runtime --verbose --live-lab
```

### Check the test generation studies

The next commands read the saved files and run without a model or a network connection. Use the [case tables](test-drafting.md) to distinguish the first attempts from later repeats. The sample audit checks identities and timestamps, including the link between a previous search and the next one. It cannot reconstruct the private screening process.

~~~sh
python3.12 -EsBS -m benchmarks.grounding.sample_proof
python3.12 -IBS scripts/verified_drafts.py --json
python3.12 -IBS scripts/draft_pack.py --audit
python3.12 -IBS scripts/replay_assisted.py K08
~~~

To inspect a setup change on this Mac, use `python3.12 -IBS scripts/replay_assisted.py K08 --open`. The two-wheel setup is the smallest one tested successfully. `K08-3-wheels` adds a third declared dependency. Both need the local checkout and wheel cache for a fresh run. Neither is a first-attempt result.

### Run the exported tests with unittest

The [test file check](test-drafting.md#does-a-normal-python-test-runner-find-the-exported-files) uses Python’s standard `unittest.TestLoader.discover` in a new isolated worker for each revision. The default command checks recorded filenames, test hashes, receipts and outcomes offline. It never imports the target projects.

```sh
PYTHON="$(sh './Launch Still Broken.command' --python)"
"$PYTHON" -IBS scripts/verify_discovery.py
"$PYTHON" -IBS scripts/verify_discovery.py --json
```

To run one of the verified files again, first [review the case](repository-lab.md) and cache its pinned sources. The first command below may download missing GitHub archives. Discovery itself uses only local data and requires a [verified isolated backend](repository-isolation.md). Use `--run ALL` when every verified source pair is cached.

```sh
"$PYTHON" -IBS scripts/replay_prediction.py G01 --fetch
"$PYTHON" -IBS scripts/verify_discovery.py --run G01 --json
```

On the old revision the runner must report the matching assertion failure or operation exception. The same file must pass on the new revision. The loader starts in a directory with the one exported test. The repository’s other tests stay out of discovery.

### Inspect example coverage

The bundled comparisons contain compact judgments, normalized issue hashes, result hashes and release lists. They exclude downloaded issue text. Check the [full results and protocol](coverage-results.md) offline.

```sh
python3 -EsBS -m benchmarks.coverage --check
python3 -EsBS -m benchmarks.coverage_display --previous --check
python3 -EsBS -m benchmarks.coverage_display --transfer --check
python3 -EsBS -m benchmarks.coverage_display --check
python3 -EsBS -m benchmarks.coverage_display --report
python3 -EsBS -m benchmarks.coverage_consumers --report
python3 -EsBS -m benchmarks.coverage_search --check
python3 -EsBS -m benchmarks.coverage_relevance --check
python3 -EsBS -m benchmarks.coverage_routing --report
python3 -EsBS -m benchmarks.coverage_mdhistory --report
python3 -EsBS -m benchmarks.coverage_more --check
python3 -EsBS -m benchmarks.coverage_upstream --report
```

The first command verifies the first two comparisons. The next two commands verify trials three and four. The default display command verifies the fifth trial, including the earlier comparisons. It reconstructs the scorecard and the list of reports excluded from future sampling. The consumer command verifies the separate 2026 sample from other repositories. The next three check the retrospective search, refit the relevance model and verify its decisions on unseen Click reports. The historical and follow-up commands recompute the archive comparison and check the full issue count, year breakdown and panels. The upstream report checks the stored comparison of the 21 first proposals with the linked tests. The displayed results use only the first candidate, even if the interface offers more. These checks validate recorded grades and scores. They cannot establish that a reviewer was correct.

An optional live replay uses the recorded CPython 3.12.14, Node, the local wheels and read access to GitHub. It requires a byte match on normalized issue text. For example, run `python3 -EsBS -m benchmarks.coverage_display --replay 'Python-Markdown/markdown#1712'`. See [Example replay](example-replay.md) to check inputs in a receipt without contacting GitHub. The CLI `check` command returns a status suitable for CI. The CLI `replay` command returns the comparison as data.

Recheck actual public Click suggestions on the same CPython 3.12.14 with Node 24 and GitHub access.

```sh
python3 -EsBS -m benchmarks.coverage_more --replay 'pallets/click#1064'
python3 -EsBS -m benchmarks.coverage_more --replay 'pallets/click#1823'
```

These compare the original reader decision, leading definitions, 19 features per candidate and selected test. The first lead was a direct fit and the second was a miss. To [rerun Markdown #979 and save a receipt](example-replay.md#when-an-older-report-looks-fine), use CPython 3.11.18. Only that optional historical experiment needs the older interpreter for the full set. The app's standard selection works throughout the supported interpreter range.

Use `python3 -EsBS -m benchmarks.coverage_upstream --replay 1712` on the recorded CPython 3.12.14 to re-read a [merged assertion](coverage-results.md#what-the-upstream-tests-say). Use `--replay all` to verify all five. This requires GitHub read access, Node 24 and the local wheels. The verifier reads test source at the recorded merge commit, checks its SHA-256 fingerprint and extracts literal strings from the syntax tree. It never imports that file. It checks the re-fetched issue and runs the original reader against the same 16 pinned releases.

The [optional browser check](../web/tests/portable.mjs) imports the same five issues through the current interface, compares their fingerprints, measures the examples and downloads five [standalone Python tests](example-replay.md#keep-a-regression-test-in-your-own-project). Run this with the built interface, web dependencies, Chrome, public GitHub access and the local wheels.

```sh
PYTHON="$(sh './Launch Still Broken.command' --python)" node web/tests/portable.mjs --live
```

The [checker](../scripts/check_markdown_export.py) verifies the exact input and the upstream HTML digests. It requires the entire downloaded syntax tree to match a fixed template before testing it on local wheels. On CPython 3.12.14 all 80 results agreed with the recorded comparisons, including 29 HTML differences and the one 3.11.3 exception. Issue text and downloaded tests are discarded. An edited issue, rate limit or changed reader can stop this check.

### Inspect the recommendation study

Run `python3 -EsBS -m benchmarks.recheck --report` to inspect the six recommendation corrections and both GitHub studies offline. Use `--replay --history` with Node and the pinned wheels for the synthetic reports on every archived version. See the [replay guide](recommendations.md#reproduce) for optional network reads of the fixed public samples. The public responses must match the saved input hashes.

For an optional end-to-end check, run `PYTHON="$(sh './Launch Still Broken.command' --python)" node web/tests/public-check.mjs --live` with a built interface, installed web dependencies and Chrome. It requests two public issues through the actual browser importer. Fiona #414 must stop before executing a test. The historical Click #3085 must identify 8.3.0, keep the upgrade out of the initial JSON, and show 8.3.2 only after simulated confirmation. This reuses two scored inputs. The test uses a disposable profile and does not post or save issue content.

The optional `--refresh` commands in [the challenge](claim-check.md#reproduce-the-measurements) and [search studies](test-search.md#reproduce-the-results) fetch public inputs and check for drift. They are separate from offline verification. [Runtime measurements](claim-check.md#runtime-cost-on-the-reference-mac) are recorded separately and vary by machine.

## Optional model paths

On a compatible Mac with Apple Intelligence available, the native reviewer requires a Swift toolchain with the macOS 26 or newer SDK. To enable it, build the local helper and restart the app.

```sh
sh scripts/build_reviewer.sh
python3 -EsBS -m stillbroken serve --open
```

The helper is built locally, outside the source distribution. The separate `sh scripts/build_study.sh` helper records the [release advice experiment](decision-study.md). The ordinary verification suite re-scores archived choices without rerunning device inference. Generative outputs can change across OS and model versions.

To exercise live public GitHub import and, when available, the on-device reviewer, opt into a separate browser run after building the frontend.

```sh
PYTHON="$(command -v python3)" STILLBROKEN_LIVE=1 pnpm --dir web run e2e
```

The [optional compatible chat endpoint](planner.md#optional-model-routing) has mock transport tests. It was not used for the recorded evaluations. The standalone case study and regular offline suite never require it.

## Exercise all original reports from the editor

The optional browser study below uses all sixteen **Start from report** inputs on an Apple silicon Mac. It checks the issue text hash and both snapshot hashes, confirms that no receipt was preloaded and asks the installed local model to plan. It checks the preview bytes before approving each local run and compares each resulting receipt with its development record. This run preserves the five inconclusive outcomes.

Run `python3.12 -IBS scripts/start_report.py --list` to check availability. If an input is missing, `python3.12 -IBS scripts/start_report.py G02 --fetch` shows how to fetch one public issue and two revisions. Substitute each desired ID. Changed report text or an unavailable archive can prevent a new installation from reproducing the exact run.

The first run below authorizes isolated execution for all 16 examples. The second selects **Literal examples** in the browser. Six reports have no proposed call, so it approves only ten comparisons. Review the source and project checkouts first. Both tests use the local inputs and reject requests outside the workbench.

~~~sh
export PYTHON="$(sh './Launch Still Broken.command' --python)"
STILLBROKEN_REPORTS=1 node web/tests/start-report.mjs
STILLBROKEN_REPORTS=1 STILLBROKEN_REPORT_BASELINE=1 node web/tests/start-report.mjs
~~~

To repeat the same browser check on another sample, set `STILLBROKEN_REPORT_GROUP` to one letter. Use `G` for the original 16, `H` through `J` for the other development reports, or `K` through `O` for the later trials. For the later trials the check uses the v10 result, including retrospective reruns. The test checks the pre-fix snapshot, the report, the generated file when applicable and the exact receipt. A source-limit case must have neither a start button nor a download prompt. An abstention must leave the call blank with no approval. These replays do not count as new predictions in the study.

~~~sh
STILLBROKEN_REPORTS=1 STILLBROKEN_REPORT_GROUP=K node web/tests/start-report.mjs
~~~

## Rebuild the portfolio artifacts

Run these commands only when intentionally refreshing local outputs. They do not publish anything.

**Public demo.** Run `python3.12 -IBS showcase/export.py .work/preview` at the repository root, then `python3.12 -m http.server 8090 --bind 127.0.0.1 --directory .work/preview`. Open [the local page](http://127.0.0.1:8090/). This exports three recorded checks, the test search model and index, static assets and notices. It requires neither cached projects nor the optional generative model. The preview folder is the entire web deployment. With the preview server running and the web test dependencies installed, run `node web/tests/showcase.mjs` from the repository root to check the examples, downloads, video and local search.

**Offline research file.** The opening card contains the archived E11 call, test, typed observations and receipt. The page also includes the original Shiftlog exercise and downloadable comparison results for seven repository samples. The regression test study has its own case selector and separate results for each sample. Run `python3 -B scripts/build_tour.py` with the web build and pinned wheels in place. Open `dist/Still Broken - Interactive.html` directly in a modern browser. The classifier weights, search index, quantized embeddings, fonts, studies, screenshot and measured examples are embedded. Open **Evaluation → Try a review** to compare two similar reports and inspect the underlying assertion. Open **Inspect the six mismatched recommendations** to switch between the original and corrected examples. Use **Link to G01** to bookmark a particular report. The link stays within that HTML file and preserves the selected first or assisted attempt. Expand **With and without the model** to see both outcomes and planning times. GitHub and PyPI source links are optional. Open **Coverage** to inspect the blind sample counts and select a recorded example from each of five packages. The build records release observations in Python. The browser computes fresh rankings and lets you download the exact example receipt. Run `PYTHON="$(command -v python3)" pnpm --dir web run tour` for the network-disabled browser checks.

**Portfolio cover.** After building the interactive file, run `pnpm --dir web run cover`. A network-disabled Chromium page renders a 1280 × 640 preview using the same measurements as the interactive matrix.

**Screens and film.** With Chrome available, `PYTHON="$(command -v python3)" pnpm --dir web run screens` writes high-resolution captures to `.work/screens`. Compare them with the reviewed images in `docs/images` before replacing anything. Use `STILLBROKEN_REPLAY_ISSUE=1 STILLBROKEN_REPORTS=1 pnpm --dir web run screens:lab` to capture the editor suggestion and the original G02 investigation in `docs/images`. The 39-second repository film uses the bundled overnight-shift sample. It needs the installed model and FFmpeg with libx264, available through PATH or `FFMPEG`.

```sh
PYTHON="$(command -v python3)" pnpm --dir web run demo
```

The capture script operates the local app and writes a silent 1080p demo and WebVTT captions to `.work/repo-film`. Copy the MP4 to `dist` and the associated captions to `dist/Still Broken - Demo.vtt` after inspection. It composes recorded states with timed captions. Video duration does not measure task time.

**One-page project brief and 11-page case study.** The PDF generator uses the web build’s fonts, a screenshot from the Turkish translation report and the checked scores. Both PDFs go to `dist`. Install the print dependencies in an isolated environment.

```sh
python3 -m venv .work/pdf-env
.work/pdf-env/bin/python -m pip install reportlab==4.4.9 fonttools==4.69.1 brotli==1.2.1
.work/pdf-env/bin/python scripts/case_study.py
```

**Offline ZIP.** Check the source list in `scripts/contents.txt` after adding files. The packager also collects the referenced hashed frontend assets and the exact wheels in the lock file. It excludes unrelated local state and native executables. It verifies entry order, modes and bytes before replacing the ZIP.

```sh
python3 -B scripts/bundle.py
python3 -B scripts/bundle.py --check
```

For an independent smoke test, extract the ZIP into a new folder and run the launcher check and `scripts/verify.py` from its root. Retain the hidden wheel directory. Source review and deciding how to distribute your own code remain separate from packaging. Third-party terms are collected in [wheel notices](wheel-notices.txt), [web notices](web-notices.txt), [indexed package notices](test-notices.txt) and [model notices](embedding-notices.txt).
