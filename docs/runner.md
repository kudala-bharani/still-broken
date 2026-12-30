# How to reproduce a release check

The lab runs a small, reviewed set of operations against published Python wheels. A report supplies bounded values, such as a flag name or list length. It cannot supply Python source, commands, install instructions or a download location.

## Run locally

Use a source checkout and CPython 3.11–3.15 on macOS or Linux. From the project root, download the exact artifacts once. Subsequent runs work offline.

```sh
python3 scripts/fetch_wheels.py
python3 scripts/fetch_wheels.py --verify-only
```

The cache lives at `.work/wheels`. Set `STILLBROKEN_WHEELS` to use an existing cache elsewhere. The fetcher checks every local wheel, including copies found before it started. If an artifact has been altered it leaves that file untouched and reports the mismatch. An operator can inspect the file, move it aside and fetch again.

Try this comparison using [jsonpath-ng #104](https://github.com/jsonpath-ng/jsonpath-ng/issues/104).

```python
from stillbroken.runner import preview_checks, run_matrix

probe = "jsonpath-nonmapping"
params = {"field": "c", "operations": "both", "inputs": "both"}

for check in preview_checks(probe, params):
    print(check["label"], "should produce", check["expected"])

matrix = run_matrix(probe, params, ["1.7.0", "1.8.0", "1.9.0", "1.9.1"])
for row in matrix["releases"]:
    print(row["version"], row["status"], "yanked" if row["yanked"] else "")
```

The results on CPython 3.12.14 are shown below. Version 1.8.0 handles filtering but still raises an error during updates. The next tested version passes both operations, but the [maintainers withdrew it](https://pypi.org/project/jsonpath-ng/1.9.0/) because its Python compatibility metadata was missing.

| Release | Update | Filter | Both dictionary controls | Overall |
| --- | --- | --- | --- | --- |
| 1.7.0 | Fails | Fails | Pass | Fail |
| 1.8.0 | Fails | Passes | Pass | Partial |
| 1.9.0 | Passes | Passes | Pass | Pass, yanked |
| 1.9.1 | Passes | Passes | Pass | Pass, Python ≥ 3.11 |

A more narrowly scoped report can change the answer. Restricting `operations` to `"filter"` produces a passing result on 1.8.0. Always check the selected symptoms before interpreting a passing row.

## Try an exported test on a patch

Open **View test** to inspect or download a standalone unittest file. The default export is the exact release recipe. For the original #104 example the two optional checks add a UserDict mutation and inspect the caller’s dictionary. For the original Click #2897 example the extra checks inspect the callback values. These are [separate regression tests](strength.md). They cannot change the displayed run.

To try the eight-check export on a **trusted** checkout, use its own Python environment with the dependencies already installed. These commands assume the project root is the current directory and the test is in Downloads.

```sh
python3 -B "$HOME/Downloads/test_jsonpath_state.py" --checkout .
```

The exported script supports a flat checkout and a `src/` layout. It checks where Python resolves the target module. Unlike the workbench’s static `--project` index, running this command actually imports and executes code from the checkout. Without `--checkout` it tests the installed package in the selected environment.

For a case that needs further review, `python3 -m stillbroken run … --measurements-only` preserves the observations and suppresses release advice. The Markdown reproduction command includes this flag when necessary. Always inspect identifiers and URLs before sharing an export.

## Supported checks

The probes deliberately reduce a report to one controlled behavior. The examples below link to the underlying public discussions. A mismatch means the operation violated the stated expectation. It does not establish the cause or whether maintainers agree with that expectation.

| Probe | What the check measures | What stays fixed or acts as a control |
| --- | --- | --- |
| [jsonpath-nonmapping](https://github.com/jsonpath-ng/jsonpath-ng/issues/104) | Update and filter field names on a list, a string or both | Apply those same methods to a dictionary |
| [jsonpath-negative-index](https://github.com/jsonpath-ng/jsonpath-ng/issues/203) | A missing negative index should yield no matches | Look up the first item, last item and first index past the end |
| [jsonpath-full-path](https://github.com/jsonpath-ng/jsonpath-ng/issues/224) | Store full paths from array matches as dictionary keys | Read match values without hashing the paths |
| [click-typed-flag](https://github.com/pallets/click/issues/2897) | Pass a boolean flag with or without an explicit type | Omit it, then compare inferred typing when relevant |
| [click-optional-value](https://github.com/pallets/click/issues/3130) | Supply an option alone with an optional value | Omit the option, then supply an explicit argument |
| [click-exit-stderr](https://github.com/pallets/click/issues/2926) | Capture stderr after a nonzero exit | Capture stdout after the same exit |
| [click-parameter-source](https://github.com/pallets/click/issues/3458) | Read an option’s source during conversion | Read the source again in the callback |
| [click-float-clamp](https://github.com/pallets/click/issues/3547) | Verify both the value and the type at integer bounds | Compare a conversion inside the range |
| [pydash-sample-size](https://github.com/dgilland/pydash/pull/278) | Compare sample lengths, independent of which elements were drawn | Sample an empty list and omit the sample count |
| [pydash-range-index](https://github.com/dgilland/pydash/issues/454) | Look up an element in a range with and without a starting index | Repeat both lookups on the equivalent list |

The Click options use one long option per test. The optional-value probe normalizes integer input to a default of 0 and a flag value of 1. For strings it uses `Default` and `Flag`. The JSONPath probes use literal field names on generated data. Custom callbacks, nested schemas, operating-system-specific behavior and unlisted release builds fall outside this lab.

## Public Python interface

- `catalog()` returns independent objects with `id`, `package`, `label`, `description`, `parameters` (JSON Schema), `defaults` and the default `releases`.
- `release_info(package)` returns metadata for all pinned releases of a supported package, in release order.
- `validate_params(probe_id, params)` rejects unknown keys, invalid types and out-of-range values with `ValueError`. It fills omitted fields with defaults. It also checks relationships that the field schemas alone cannot express, such as the lower bound being less than the upper bound.
- `preview_checks(probe_id, params)` returns each symptom or control with its expected value and standalone source snippet. Previewing does not start a worker or import the tested package.
- `run_matrix(probe_id, params, versions=None)` returns normalized inputs, Python version, repeat count, elapsed milliseconds and release rows. An explicit selection must be a nonempty list of distinct pinned versions from the chosen package. Rows always follow the manifest order.
- `export_test(probe_id, params)` returns a standalone Python unittest file. Save it as `test_release.py` and run it in a separate environment with the chosen version installed. No Still Broken dependency is needed. The script uses the same measurement functions and expected values as the worker, once per check. The worker repeats each measurement three times.

Each release row carries published metadata, the artifact SHA-256, runtime compatibility, timing, status, an optional setup error and the checks. Each check includes `id`, `label`, `kind`, `expected`, `observed`, `status` and `code`. Incompatible releases and failed setup have an empty list of checks. A declared runtime requirement is evaluated against the interpreter that actually ran the checks. A missing requirement means no declared lower bound was available.

| Release status | Interpretation |
| --- | --- |
| `pass` | All selected symptoms and controls met their expectations. |
| `fail` | All selected symptoms failed, and controls passed. |
| `partial` | Some symptoms passed and some failed, and controls passed. |
| `error` | A control failed, a check behaved inconsistently, an unexpected exception occurred or the release could not be tested. |

Expected exceptions are recognized only for the relevant operation and a known class and message fragment. A missing wheel, timeout or failed import is inconclusive. A yanked release can demonstrate historical behavior but must never be an upgrade suggestion.

## Execution boundary

The [manifest](../stillbroken/runner/wheels.lock.json) records 23 releases and two supporting wheels from the December 2026 PyPI snapshot. It pins file sizes, hashes, publication times, interpreter requirements and withdrawal metadata. Its withdrawal flags can become stale after publication. Recheck the linked PyPI project before giving real upgrade advice.

1. The bootstrap script accepts only pinned HTTPS URLs on `files.pythonhosted.org`. It rejects redirects, verifies sizes and digests, and publishes files atomically without replacing existing artifacts.
2. Each selected release runs in its own temporary directory with verified copies of the needed wheels. The worker rechecks the bytes and package metadata. The operating system’s Python installation and normal site directories stay untouched.
3. A fresh `python -IBS` process receives only a probe ID, parameters and version. The parent passes a minimal environment, no credentials and no shell. At most four workers run simultaneously per application process. Workers have an eight-second timeout. POSIX workers set CPU, file size and descriptor limits, and Linux workers also set an address-space limit.
4. Python audit hooks reject ordinary socket operations, child processes and file writes. Worker functions invoke reviewed package operations directly. The UI shows the source extracted from those same functions.
5. The parent validates the returned IDs and checks observed values against the frozen expectations. Any invalid result becomes an error. The temporary directory is removed on completion, timeout or failure.

These measures reduce exposure for the specific reviewed pure-Python packages. They do **not** create a secure sandbox for arbitrary packages or generated programs. Python audit hooks are bypassable by hostile software. A production deployment should additionally isolate workers at the operating-system level, with no external network and no mounted secrets. Review new packages and their transitive dependencies before expanding the manifest.

## Packaged previews

When distributing a local preview, retain the original unmodified wheels and include [the collected wheel notices](wheel-notices.txt). The notice collector uses only the verified artifacts and reads their license files and source headers without importing package code. This includes the PLY notices embedded in the lexer and parser sources. Review the notices when changing the manifest.

```sh
python3 scripts/wheel_notices.py --check docs/wheel-notices.txt
```

To create a new notices file, redirect the output of `python3 scripts/wheel_notices.py` to a separate file and compare it before replacing the packaged copy.

## Verify the implementation

```sh
python3 -m unittest discover -s tests -p 'test_runner*.py' -v
STILLBROKEN_EXHAUSTIVE=1 python3 -m unittest discover -s tests -p 'test_runner*.py' -v
```

The unit suite needs no downloads. The integration suite runs when the wheel directory exists. It checks every pinned release for each operation in that package and exercises parameters that remove or narrow a symptom. Exhaustive mode also compares every exported unittest file with its live result across all pinned versions.

On CPython 3.12.14 on macOS, the default arguments across every pinned version produced 91 probe and release pairs. These cover 143 symptom checks and 143 controls. The controls all passed. The runner observed 60 passing rows, 30 failing rows and one partial row. Every exported test agreed with the worker. This measures reproducibility of the runner only. It does not estimate how accurately the AI selects a probe or how often users encounter these issues.
