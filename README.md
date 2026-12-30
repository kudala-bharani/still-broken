# Still Broken?

**A local AI copilot for Python maintainers.** Turn a bug report into a regression test, review the evidence for its expected result and run the same file on two revisions.

[**Open the interactive demo**](https://kudala-bharani.github.io/still-broken/) · [Watch the 39-second walkthrough](https://kudala-bharani.github.io/still-broken/#demo) · [Download the workbench](https://github.com/kudala-bharani/still-broken/releases/latest/download/Still-Broken-Offline.zip) · [Run locally](#run-locally)

[![Still Broken? showing the before and after results for a Turkish translation bug in num2words](docs/images/report-result.png)](https://kudala-bharani.github.io/still-broken/#case-G02)

## Try it in your browser

- [**Inspect a real fix**](https://kudala-bharani.github.io/still-broken/#case-O16) for JSONata. Read the generated Python test, compare the recorded results and download both the test and its receipt.
- [**Search existing tests**](https://kudala-bharani.github.io/still-broken/#search) by describing a bug in Click, jsonpath-ng or Pydash. Compare keyword, semantic and hybrid matches. The search runs in your browser and links to the relevant lines on GitHub.

The demo replays three selected investigations. Install the local workbench to analyze new reports, open a checkout or execute Python.

## A report with two answers

In [jsonata-python #21](https://github.com/rayokota/jsonata-python/issues/21), the reporter showed the same expression twice. The first transcript returned `True`. The second described what should happen. Choosing the wrong transcript would turn the bug into a passing test.

The local model selected the operation. The reader linked the requested result to the second transcript, then generated this check inside a Python `unittest`.

```python
instance = subject('true = 1')
actual = instance.evaluate({})
self.assertIs(type(actual), bool)
self.assertEqual(actual, False)
```

| Revision | Returned | Test |
| --- | --- | --- |
| [Before the fix](https://github.com/rayokota/jsonata-python/commit/c3b9aa9f97de50c32430ea801c6948b5e859e99b) | `True` | Failed |
| [After the fix](https://github.com/rayokota/jsonata-python/commit/6e2d081b9f2e9c2f0e6c5f6f98d36080955441d5) | `False` | Passed |

The [maintainer’s test](https://github.com/rayokota/jsonata-python/blob/6e2d081b9f2e9c2f0e6c5f6f98d36080955441d5/tests/types_test.py#L48) checks this input and a second comparison involving zero. The generated file covers the first input.

## How it works

1. **Find the relevant code.** The workbench indexes Python definitions, signatures and tests in the earlier revision. You can paste a report or import a public GitHub issue.
2. **Review the proposed check.** Qwen3 4B can select a call using bounded tools. The reader connects the input and expected behavior to lines in the report. If the answer is unclear, leave it open or supply your own.
3. **Compare both revisions.** After you approve, isolated workers repeat the observation on each side. When the results are stable and an expectation is available, separate workers run the generated test.
4. **Keep the evidence.** Export the Python file and a JSON receipt with the operation, snapshot hashes and outcomes. Reopen the receipt to check the same source again.

The best fit is a small Python example with observable behavior. Projects that depend on native modules, live services or complicated fixtures can need manual setup. Use trusted checkouts. The workbench binds to your machine and never posts a reply to GitHub.

## Run locally

Use macOS or Linux with CPython 3.11–3.15. On Linux, configure [Docker or Podman](docs/repository-isolation.md). The optional [Qwen3 model](docs/repository-lab.md#optional-model-installation) runs through MLX on Apple silicon. The bundled literal examples and test search work without an API key.

**Quick start** · [Download the ZIP](https://github.com/kudala-bharani/still-broken/releases/latest/download/Still-Broken-Offline.zip), extract it completely and run the following command in the extracted `Still Broken` folder. Keep the hidden `.work/wheels` directory in place.

```sh
sh './Launch Still Broken.command'
```

In **Repository lab**, choose **Overnight shift**. Select **Analyze report**, inspect the test and choose **Run on both**. The first version drops a shift that crosses midnight. The corrected version counts 225 minutes after the break.

To use your own project, point the launcher at a trusted checkout and a comparison revision.

```sh
sh './Launch Still Broken.command' --project /path/to/project --base-ref HEAD~1
```

<details>
<summary><strong>Build from source</strong></summary>

Install Node.js 24, pnpm 11.25.0 and a supported CPython. The initial dependency and release downloads require network access.

```sh
git clone https://github.com/kudala-bharani/still-broken.git
cd still-broken
PYTHON="$(sh './Launch Still Broken.command' --python)"
"$PYTHON" -IBS scripts/fetch_wheels.py
"$PYTHON" -IBS scripts/fetch_examples.py
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
"$PYTHON" -EsBS -m workbench serve --open
```

Run `"$PYTHON" -IBS scripts/verify.py` for the Python checks or `pnpm --dir web test` for the frontend tests. See the [reproduction guide](docs/reproducing.md) for optional integrations and the static site build.

</details>

## Inside the project

| Component | Implementation |
| --- | --- |
| [Repository lab](docs/repository-lab.md) | Python AST indexing, tool calls, cited expectations and approval |
| [Test search](docs/test-search.md) | BM25, quantized Potion embeddings and reciprocal rank fusion |
| [Execution](docs/repository-isolation.md) | Isolated macOS or Linux workers, time limits and replay receipts |
| [Interface](web/src) | React, TypeScript and Playwright |
| [System design](docs/architecture.md) | Model boundaries, storage and the local API |

Built by [Bharani Kudala](https://github.com/kudala-bharani) with AI coding assistance. Third-party notices cover [curated wheels](docs/wheel-notices.txt), [additional wheels](docs/example-notices.txt), [early Click releases](docs/legacy-click-notices.txt), [the web build](docs/web-notices.txt), [indexed packages](docs/test-notices.txt) and [model weights](docs/embedding-notices.txt).
