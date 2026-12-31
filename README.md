# Still Broken?

**Turn a Python bug report into a regression test.** Review the lines that justify the expected result, then run the same test before and after a fix on your machine.

[**Try the interactive demo**](https://kudala-bharani.github.io/still-broken/) · [Watch the 39-second walkthrough](https://kudala-bharani.github.io/still-broken/#demo) · [Download the workbench](https://github.com/kudala-bharani/still-broken/releases/latest/download/Still-Broken-Offline.zip) · [Run locally](#run-locally)

![Reviewing a Python bug report and comparing the test result before and after a fix](docs/preview.webp)

[View the workbench screenshot](docs/images/report-result.png) · [Replay the translation bug](https://kudala-bharani.github.io/still-broken/#case-G02) · [Read the build notes](https://bharani-kudala.me/projects/still-broken/)

The demo replays three recorded investigations. You can also [search existing tests](https://kudala-bharani.github.io/still-broken/#search) in Click, jsonpath-ng and pydash directly in your browser. The local workbench opens your checkout, analyzes new reports and runs Python.

## Should `true` equal `1`?

In [jsonata-python #21](https://github.com/rayokota/jsonata-python/issues/21), the reporter showed the same expression twice. The first transcript showed the bug. The words “instead should be” introduced the expected result in the second. A test built from the first transcript would have passed on the broken revision.

[Open the recorded investigation](https://kudala-bharani.github.io/still-broken/#case-O16) and select **Replay**. The generated `unittest` checks the type as well as the value because Python considers `0` and `False` equal.

```python
instance = subject('true = 1')
actual = instance.evaluate({})
self.assertIs(type(actual), bool)
self.assertEqual(actual, False)
```

| Revision | Returned | Same test |
| --- | --- | --- |
| [Before the fix](https://github.com/rayokota/jsonata-python/commit/c3b9aa9f97de50c32430ea801c6948b5e859e99b) | `True` | Failed |
| [After the fix](https://github.com/rayokota/jsonata-python/commit/6e2d081b9f2e9c2f0e6c5f6f98d36080955441d5) | `False` | Passed |

Open **Receipt** to see the run count, results and hashes of the source snapshots and test. This test covers one expression. The [maintainer’s test](https://github.com/rayokota/jsonata-python/blob/6e2d081b9f2e9c2f0e6c5f6f98d36080955441d5/tests/types_test.py#L48) also checks `false = 0`.

## How the workbench checks a fix

```mermaid
flowchart TD
    Report["Bug report"] --> Draft["Proposed call and evidence"]
    Index["Earlier revision · Python AST index"] --> Draft
    Draft --> Review["Maintainer review"]
    Review -->|Approve| Before["Run twice on earlier code"]
    Review -->|Approve| After["Run twice on later code"]
    Before --> Compare["Compare observations"]
    After --> Compare
    Compare -->|Stable with expected result| Test["Replay the test on both revisions"]
```

**Where does the expected answer come from?** The [report reader](workbench/report_reader.py) sees the issue and the earlier source. Keeping the fix out of this step prevents it from supplying its own expected answer. An optional local Qwen3 4B model can choose a call. [Citation checks](workbench/result_citations.py) tie the proposed result to the report. If the report leaves it open, enter your own expectation or choose **Observe only**.

**What if a run is flaky?** The [runner](workbench/experiment.py) uses fresh, isolated workers. Disagreement between attempts makes the result inconclusive. Running twice adds work and can still miss an intermittent failure. For a stable check with an expectation, separate workers run the exported test. Save the JSON receipt to repeat the check against the same source.

## Run locally

Use macOS or Linux with CPython 3.11–3.15. On Linux, configure [Docker or Podman](docs/repository-isolation.md). The bundled literal examples and test search need no API key. The optional [Qwen3 model](docs/repository-lab.md#optional-model-installation) runs through MLX on Apple silicon.

[Download the ZIP](https://github.com/kudala-bharani/still-broken/releases/latest/download/Still-Broken-Offline.zip), extract it fully and keep the hidden `.work/wheels` directory in place. Launch the workbench from the extracted `Still Broken` folder.

```sh
sh './Launch Still Broken.command'
```

1. In **Repository lab**, choose **Overnight shift** and select **Analyze report**.
2. Select **Preview test**. The shift runs from 23:45 to 00:15 the next day.
3. Select **Run on both**. The [original code](workbench/fixtures/before/src/shiftlog/clock.py) returns `-1410` minutes. The [fix](workbench/fixtures/after/src/shiftlog/clock.py) returns `30`.

For a project of your own, compare a trusted working tree with the previous commit.

```sh
sh './Launch Still Broken.command' --project /path/to/project --base-ref HEAD~1
```

Small, self-contained examples work best. Tests that need live services, native extensions or complex fixtures may require your project’s full development environment. The workbench listens locally and never posts to GitHub. Review exported files for private inputs and outputs.

<details>
<summary><strong>Build from source</strong></summary>

Install Node.js 24, pnpm 11.25.0 and a supported CPython. The initial dependency and release downloads require network access.

```sh
git clone https://github.com/kudala-bharani/still-broken.git
cd still-broken
PYTHON="$(sh './Launch Still Broken.command' --python)"
export PYTHON
"$PYTHON" -IBS scripts/fetch_wheels.py
"$PYTHON" -IBS scripts/fetch_examples.py
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
"$PYTHON" -EsBS -m workbench serve --open
```

Run `"$PYTHON" -IBS scripts/verify.py` for the Python checks or `pnpm --dir web test` for the frontend tests. See the [reproduction guide](docs/reproducing.md) for optional integrations and the static site build.

</details>

## Explore the implementation

- [Repository lab](docs/repository-lab.md) covers importing an issue, editing a proposed call and replaying a receipt.
- [Test search](docs/test-search.md) combines BM25 and quantized Potion embeddings with reciprocal rank fusion.
- [System design](docs/architecture.md) traces the [React and TypeScript interface](web/src) through the Python API to [worker isolation](docs/repository-isolation.md).

Built by [Bharani Kudala](https://github.com/kudala-bharani) with AI coding assistance. Third-party notices cover [curated wheels](docs/wheel-notices.txt), [additional wheels](docs/example-notices.txt), [early Click releases](docs/legacy-click-notices.txt), [the web build](docs/web-notices.txt), [indexed packages](docs/test-notices.txt) and [model weights](docs/embedding-notices.txt).
