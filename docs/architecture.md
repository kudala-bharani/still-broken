# From a report to a reproducible test

The [repository lab](repository-lab.md) asks whether one concrete Python operation reproduces a reported behavior and whether a second source revision changes it. It can open a local checkout, a pair of trees, a Git revision or a pinned demonstration. The release tools below answer a separate question about choosing a package version.

## Repository workflow

```text
Python tree → bounded source snapshot → definitions, signatures and nearby tests
                                                   ↓
Issue → literal examples and stated outcomes → local planner → clarification
                                                   ↓
                     editable call, citation, preview token → optional setup check
                                                   ↓
                                   explicit approval by the maintainer
                                                   ↓
                two fresh workers per snapshot → stable result or inconclusive
                                                   ↓
                  optional generated unittest → independent replay and receipt
```

| Boundary | Responsibility |
| --- | --- |
| [Index](repository-index.md) | Read selected Python files without importing the package. Rank source and test locations with lexical, structural and embedding signals. Identify partial snapshots. |
| [Live planner](../workbench/report_reader.py) | Work from the report and the earlier source. Bind examples to Python signatures. The optional local model can inspect source, choose a call or ask for clarification. The [editor](../workbench/editor.py) checks the surrounding text for controls, mistakes and retracted assertions. |
| [Expected result](../workbench/claim_planner.py) | Link a result to one specific example. For uncertain cases the model can judge whether an existing quote describes the desired behavior and whether it fits the call. [Citation checks](../workbench/result_citations.py) reject unsupported values. When the answer is missing, the editor can still offer an observation. |
| [Result paths](../workbench/result_paths.py) | A [restricted parser](../workbench/result_path_worker.py) follows an assignment to a later method, attribute or item in a small example. It emits data for validation. It never runs the example. If the reader proposes a check on a field, the verdict applies to that field. |
| [Call grammar](../workbench/projections.py) | Validate a bounded expression and regenerate it from typed operations. A data-only parser handles issue syntax. Checks of earlier formats remain replayable. |
| [Report claims](../workbench/claims.py) | Read one already selected operation in a bounded parser. Quote a statement of intent, identify an intermediate value or select an allowed observation. No comparison source or worker output enters this step. |
| [Optional evidence search](editor-evaluation.md) | For a call with a blank result, the user can request an additional search. The [citation boundary](../workbench/report_pointer.py) returns an excerpt and context. The user decides what to enter. |
| [Setup check](../workbench/setup_scan.py) | Check the selected module and its local imports for unresolved dependencies and package metadata. Retain the [original checks](../workbench/readiness.py) for package roots and identical snapshots. The scan never installs or imports a dependency. |
| [Service](../workbench/service.py) | Hold the selected snapshots. Any edit invalidates the UI's preview. Consume a single-use, expiring ticket when the user approves a specific call. |
| [Queue](../workbench/jobs.py) | Limit concurrency, collapse identical active jobs, bound retained results, stop cancelled work and account for model and runner usage. |
| [Isolation](repository-isolation.md) | Start a fresh restricted worker before importing project modules. No approved backend means no measurement. Distinguish setup errors from an exception in the operation being tested. |
| [Recovery](../workbench/recovery.py) | Explain inconclusive runs. List possible missing imports or offer narrower checks for objects. Every new observation returns to the editor and requires a separate approval. |
| [Receipt](../workbench/experiment.py) | Bind the exact operation, expectation, snapshot digests, typed observations, backend and test digest. Recompute results against the original receipt even if a previous replay differed. |

**Starting from a report.** The [local catalog](../workbench/prediction_cases.py) separates original issues from saved predictions. The [report loader](../scripts/start_report.py) checks the title, body and source digests. The planning request has no saved draft, receipt, later source or previous worker result. The UI can compare a newly generated test against the archived digest after the user runs it.

**Review and retry.** The [service](../workbench/service.py) uses `prepare` for an editable call or an exact receipt replay. The optional `setup` request reads the preview without consuming it. Only `check` can start an approved run. When a checkout has changed, `reuse` can copy the reviewed inputs into a new draft. The old receipt and approval stay with the earlier snapshots.

The optional [version file](checkout-support.md) and [wheel](dependency-wheels.md) modes record different snapshot identities. A hash can find a mismatch with a saved file. A user who controls both the file and the comparison can replace them both.

**Local privacy.** The service screens typed arguments, expectations and returned attempts for recognizable credentials. The UI prepares a bounded Markdown summary only from the approved call, measured outcomes and run metadata. Secret detection is heuristic. Inspect every export. No telemetry or issue comment leaves the device through these controls.

## Release workflow

A maintainer has two questions. Does this test measure what the reporter meant? If so, which releases pass it? Still Broken? separates those questions at the API boundary. A model can propose a test. The release runner accepts a small typed object, and an independent policy works from observations.

```text
Pasted text, an example or an approved public issue
                │
                ▼
       Local planner ───────► Clarify or decline ──► Search existing tests
                │
     Proposed operation, inputs and source passages
                │
                ▼
       Maintainer review ◄── Cross-check, edit inputs, inspect controls
                │
       Test ID, bounded values, releases and metadata target
                │
                ▼
       Release runner ──────► Isolated workers, one interpreter per wheel
                │
       Repeated observations, controls and setup errors
                │
                ▼
       Decision policy ─────► Release matrix and editable reply
                │
       Standalone test, Markdown or replayable evidence
```

The diagram shows curated investigations. For independent observations, the same report can enter [Example replay](#measuring-a-report-example), a separate path that ends in a receipt.

The [React client](../web/src/main.tsx) and [command line](../stillbroken/__main__.py) use the same [Python service](../stillbroken/service.py). The standard library serves the compiled frontend on IPv4 loopback. A fresh session loads a built-in example and runs its checks. The benchmark explorer reads recorded studies. The standalone HTML case study runs the classifier and test search in the browser. It uses recorded release observations, study results and mutation experiments. The links are the only part that needs internet access.

## Where judgment enters

**Intake.** The [reader](../stillbroken/intake.py) accepts a title and body with up to two explicitly included linked reports. It bounds the combined text at 32,000 characters. GitHub import makes a separate anonymous GET to `api.github.com` for each confirmed issue. The UI offers up to four same-repository references. The reporter’s Python target comes only from the primary report. Conflicting targets require an explicit selection.

**Planning.** The default [supervised ranker](planner.md) combines a passive-aggressive linear classifier with nearest-example similarity. The planner then extracts values, distinguishes failing calls from working comparisons and checks the catalog. A ready result contains an operation, source excerpts and any defaults. It has no authority to run. The optional [Evidence check](guard.md) adds deterministic reconciliation. The keyword baseline shares the extractor, which means the two approaches can share a mistake.

**Checking scope.** When the browser requests `review_fit`, the service also checks the selected plan with [Claim check](claim-check.md), unless the user already selected that planner. The second opinion runs locally even when the primary planner used a provider. The result can flag a disagreement or offer a different plan. The maintainer must select it to replace the active proposal. All planners pass through [preflight checks](../stillbroken/preflight.py) for literal conflicts, competing inputs or releases, and unsupported stream ordering.

**Connecting a report to its evidence.** Every ready proposal goes through [release attribution](../stillbroken/releases.py), [installation checks](../stillbroken/installation.py) and [test scope](../stillbroken/report_fit.py). The primary title and body establish which package release failed. A linked issue can provide an example without establishing the current installation. The editor asks for clarification if two releases could have produced the result or if a test loses the relevant difference. A manual plan can still collect measurements. The [browser policy](../web/src/api.ts) keeps the candidate out of the reply and exports when a custom report remains unresolved. See [the six decisions](recommendations.md).

**Finding an existing test.** [Test search](test-search.md) ranks files from a static index of Python definitions. It combines matched identifiers or local embeddings, and can show the other functions that contributed to the file score. This path never dispatches a worker. A separate opt-in `--project` path parses a local checkout at startup without importing it. The HTTP handler can query that index and cannot open an arbitrary checkout.

**Review.** The [plan editor](../web/src/Composer.tsx) shows extracted values, missing evidence and editable options. For a recognized reported release, a new UI plan adds it to the test’s default releases if necessary. The CLI and fixed studies use the test defaults unless given an explicit list. Any omitted reported release makes the conclusion inconclusive. Opening a known example from the sidebar is the fast path. Custom reports require an explicit run action. When a candidate is found, [the reviewer confirms the match](workflow.md) before the interface shows version advice. Preset examples have been reviewed. Changes to an example start a fresh investigation.

The optional [second opinion](../stillbroken/review.py) reselects a test from the source without seeing the first selection. With a local or Evidence check proposal, the second route uses Apple Foundation Models when available, otherwise keyword rules. Other routes use the local classifier as a second opinion. Code compares the operations, inputs and missing symptoms. Both planners can be wrong. A cross-check cannot change the approved plan or grant permission to run it.

## Where the measurements enter

The request below is enough to reproduce a bounded Click test. The API rejects extra fields, including arbitrary source or an installer URL.

```json
{
  "probe_id": "click-typed-flag",
  "params": {"name": "version", "typed": true},
  "versions": ["8.1.8", "8.2.0", "8.2.1"],
  "reported": "8.2.0",
  "target_python": "3.12"
}
```

1. The [catalog](../stillbroken/runner/_catalog.py) validates the test ID, parameter types, bounds and defaults. The engine orders the selected releases using the package manifest.
2. The [engine](../stillbroken/runner/_engine.py) stages verified copies of a release and its pinned dependencies in a temporary directory. Up to four worker processes run concurrently. Each has an eight-second timeout and a minimal environment without model credentials.
3. The [worker](../stillbroken/runner/_worker.py) verifies the files again, imports the pinned wheel directly, and calls the [reviewed functions](../stillbroken/runner/_recipes.py). Each symptom and each control runs three times. Unexpected exceptions and inconsistent results become errors. No reporter-supplied Python runs.
4. The [decision policy](../stillbroken/decision.py) rechecks observation consistency, control outcomes, check identities and release ordering. It distinguishes a partial failure, a full failure, missing evidence, failure to reproduce, no eligible upgrade and a verified candidate.
5. A candidate needs a failure followed by uninterrupted passing evidence through the newest tested release. It must meet the selected Python minimum, work on the host and be eligible for installation. A withdrawn release can supply historical evidence. It cannot be the candidate. A passing reported release blocks advice for that complaint. Untested gaps stay unknown.
6. The worker API returns the observation-based decision. The browser applies [the review policy](../web/src/api.ts) to that result, the history, exports and copyable draft. It keeps clarification text and the confirmed reply in separate fields. An unchanged rerun retains a confirmation. Editing the plan creates a new run. An optional saved history includes the underlying measurement and conditional decision, even while the UI withholds the suggestion.
7. A template states exactly what was tested, the Python runtime, observed failures and the suggested next action. The user can edit or copy it. The service has no write path to GitHub.

The [mutation experiment](mutations.md) and [state and callback checks](strength.md) challenge the tests themselves. They have separate exports for the fixed #104 and Click #2897 examples. Their simulated observations never enter release advice.

The release runner receives no report. A consistent matrix can still answer the wrong question. The [browser policy](../web/src/api.ts) masks advice when a review flagged a gap, a planner disagreed or the reviewer selected a test after the planner withheld a proposal. It keeps the raw observations and eligibility warnings visible. The extra `scope_status` can restrict advice, never authorize a test.

## Measuring a report example

The ten reviewed tests encode specific hypotheses. Moving a classifier threshold cannot make them measure a different effect. [Example replay](example-replay.md) lets the same input supply a new check through a separate typed interface. The two routes share wheel verification, worker limits and the local server. A measurement on the example route can never become an upgrade action.

1. **Find a candidate.** The [service](../stillbroken/lab/service.py) reads the primary title and body, with a package hint from the upstream repository, an explicit selection or an unambiguous import. It screens for sensitive material. The five [adapters](../stillbroken/lab/contract.py) read literal syntax, narrowly specified prose, or display transcripts. They do not import modules named in a report. Each candidate has exact evidence excerpts, structured inputs, a description of what runs, and limits such as omitted application callbacks. When there is no candidate, the interface can suggest a specific question.
2. **Review it.** The browser can show up to four proposals. A change in the report, package or proposed check changes its identifier. On confirmation, the server proposes the check again and verifies that the identifier is still current. An ordinary run accepts a selected ID and version list. Receipt replays separately validate the entire data structure. Both paths use the same allowlist.
3. **Measure it.** The [engine](../stillbroken/lab/engine.py) stages unmodified wheels from [verified pins](../stillbroken/lab/pins.py) in fresh temporary directories. One release gets two runs in a first interpreter and one run in a second. Each process tests its control before and after. The [worker](../stillbroken/lab/worker.py) accepts a bounded operation with fresh inputs for every repeat. It returns a typed result, including selected package exceptions, or a reason it could not measure. Missing APIs, disagreements, failed controls and resource errors leave gaps. The client displays returned markup as text.
4. **Compare or replay.** The [comparison view](../web/src/ReleaseDifference.tsx) groups consecutive equal observations and can compare any two measured releases. The server preserves typed JSON so that `1.0`, `1` and `true` remain distinct and dictionary iteration order survives browser round trips. An explicit expected value is shown only for supported unambiguous assertions. A receipt preserves measured releases, wheel hashes, runtime and observations. Its digest detects accidental changes. Anyone can recompute the digest, so recipients still need to inspect the inputs.
5. **Test a dependency change.** The [CLI check](../stillbroken/lab/check.py) accepts a human-selected reference and one or more target versions. It remeasures the reference before comparing the targets, including exception type and output shape. CI can distinguish a difference from a missing or inconsistent reading. The reference may itself describe a failure. Neither a match nor a version boundary implies that a fix is appropriate.

**A test for the project environment.** After a reviewer checks the desired Markdown HTML, a [browser template](../web/src/markdownTest.ts) encodes the validated document and display settings as Python literals. The resulting [standalone test](examples/heading.py) uses the project's installed Python-Markdown and the standard library. It omits the report narrative, upstream code and metadata. The expectation goes into that test only. The [export verifier](../scripts/check_markdown_export.py) accepts only the five reviewed inputs and their merged expectations, compares the entire syntax tree with a fixed template, then runs the generated test in isolated Python processes against verified wheels.

**Reconstructing an example.** The [Click reader](../stillbroken/lab/click_extract.py) treats a decorator, command signature and invocation as separate evidence. Its [declaration adapter](../stillbroken/lab/click_introspection.py) runs fixed observers. It never treats a report’s function body as a callback. [Progress checks](../stillbroken/lab/click_progress.py) use memory streams and a deterministic clock scoped to the worker’s progress module. The [Markdown reader](../stillbroken/lab/markdown_extract.py) preserves document whitespace, strips interpreter prompts only in matched transcripts and rejects settings that no longer bind to the named extension. The [calendar reader](../stillbroken/lab/calendar_extract.py) can turn a small, literal comparison into a list of independently checked calls. A bounded date overflow is recorded as a library result. Worker overflow still invalidates a measurement.

**Release selection.** The standard route has 77 releases across five libraries. Choosing extra Markdown releases is explicit. The archive expands Markdown from 16 to 26 on CPython 3.11, or 21 on Python 3.12–3.15. The [pin metadata](../stillbroken/lab/pins.py) and [runner](../stillbroken/lab/engine.py) enforce compatibility even if someone submits a saved receipt by hand. The archive comparison used CPython 3.11.18. The original comparisons keep their 3.12.14 snapshots.

**A fallback for Click.** When the original report has no proposed check, search can offer a [suggested test to read](test-search.md#choosing-a-click-test-to-read). A [TypeScript feature extractor](../web/src/pointer.ts) receives the title, body and existing search results on the device. It ranks the distinct leading definitions with [19 learned weights](../benchmarks/coverage-ranking-model.json) and may abstain. The highlighted test never becomes a run request. A manually supplied checkout and direct test-name lookup keep their own behavior. The [training code](../benchmarks/coverage_relevance.py) groups all candidates for one issue in the same fold.

See [coverage results](coverage-results.md) for the five frozen comparisons and separate follow-ups. Each trial used the first example, its standard release set and two independent AI judgments before the reviewers saw any outputs. The historical comparison changes the selected releases while keeping the input and grades fixed.

## Replay contract

A JSON export contains a schema number, time, matrix, decision, scope, draft, test and fingerprint. The SHA-256 fingerprint covers the observations, pinned metadata, runtime and measured recipes. Timings are excluded. The original report, model prompt, linked text and unreviewed proposal are absent. Parameters and generated code can still contain user-supplied identifiers.

On import, the server validates the old matrix fingerprint, reconstructs the bounded request and reruns it. It compares the new fingerprint and the complete decision with the old values. The server regenerates the draft and code from trusted recipes, ignoring the old text and program. A matching setup failure is still incomplete. CLI replay returns a failure status in this case.

A reviewed export can carry `scope_status` of `needs_review` or `unlinked`. On replay the service reconstructs the restricted decision using [the same wording as the UI](../stillbroken/scope-policy.json). A fresh comparison uses strict JSON types. The browser labels replays without the original report as measurements only. For an unscoped legacy export the CLI still checks and returns the experiment’s release decision. A successful replay does not certify that the input matched the report.

The fingerprint detects changes to a snapshot. There is no signature, external timestamp or assertion that the original file came from a particular maintainer. The fresh run is the evidence a reviewer can rely on.

## Local API map

All routes are relative to the loopback origin. POST requests use JSON and a single Content-Length capped at 256 KiB. The handler rejects duplicate JSON keys, non-finite numbers and invalid origins. See [the repository handler](../workbench/server.py), [the release dispatcher](../stillbroken/server.py) and [HTTP tests](../tests/test_server.py) for error behavior.

| Route | What it does |
| --- | --- |
| GET `/api/health` · `/api/bootstrap` | UI fingerprint, release inventory, model availability, examples |
| POST `/api/repository` | Same-origin session requests to inspect indexed files, plan, edit, submit approved checks, retrieve receipts, view activity or read benchmark summaries |
| POST `/api/issue` | Read one public issue at a validated GitHub URL |
| POST `/api/plan` · `/api/review` | Propose a bounded operation or compare an existing plan against another selection |
| POST `/api/related` | Rank test files in a pinned or preselected local index without executing them |
| POST `/api/preview` · `/api/run` | Inspect reviewed checks or execute selected releases |
| POST `/api/replay` | Verify a saved matrix, rerun the bounded plan and return fresh evidence |
| POST `/api/examples/plan` · `/api/examples/run` | Extract evidence and typed operations, then confirm a current proposal and compare selected releases |
| POST `/api/examples/inspect` · `/api/examples/replay` | Validate and preview a receipt, then repeat its inputs on the same pins and compare outputs |
| GET `/api/benchmarks` · `/api/benchmarks/validation` | Recorded predictions, reference labels and scores |
| GET `/api/benchmarks/field` · `/decisions` · `/consequences` · `/mutations` under the same prefix | Recorded audits and experiments |
| GET `/api/benchmarks/prospective` · `/location` · `/transfer` · `/strength` under the same prefix | Claim challenge, Click and pytest retrieval studies, optional state checks |
| GET `/api/pilot/A` through `/api/pilot/D` · POST `/api/pilot/check` | Study packets and fresh observations without the release recommendation |

## Trust and storage boundaries

- The server rejects cross-site browser requests, limits worker concurrency and disables response caching. Local programs on the same computer are trusted. There is no account system or isolation between people sharing a browser profile.
- The default planner and the runner operate offline. The native model, when enabled, runs on the Mac. A configured compatible endpoint is a separate optional route. The UI requires explicit consent for each request and sends the full report and any included context. See [provider configuration](planner.md#optional-model-routing).
- The server has no investigation database or request log. By default, an investigation lasts for the tab session. Opting into history stores up to 20 records in the browser, including source text. Settings can persist independently of history. Turning saved history off clears saved entries. Exported files and clipboard contents are outside that control.
- [Review logs](../web/src/review.ts) contain allowlisted categories, timings and edit flags for rated custom runs. They omit source text, parameter values and drafts. These records do not measure time saved. [Pilot responses](pilot.md) use a different schema and stay in memory until the participant chooses to download.
- CPython audit hooks, resource limits, fixed recipes and verified inputs reduce exposure. They cannot contain malicious native code. Keep the service local. Running arbitrary repositories or deploying a shared worker would require an OS isolation boundary, access controls, independent package review and per-user resource limits.

## Extending the library

Start with a real report and write an explicit expectation plus controls for nearby valid behavior. Find releases on both sides of the change and record hashes and compatibility metadata. Include a negative example that would pass a superficially similar test. Then add the operation, bounded schema, export, rules and training examples. Reserve new reports before changing the planner. Version any affected studies so the original inputs and predictions can still be recovered. The current [selection criteria](selection.md) illustrate one such decision.
