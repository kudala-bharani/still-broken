# Example replay for maintainers

Can a dependency update move a timestamp by a day? **Example replay** extracts a small operation from a report and measures it against pinned Python wheels. Use the result to narrow a bug report, choose a regression test or review a dependency change. You decide whether the operation captures the symptom and which behavior your project needs.

## Find a one-release crash in the browser

Follow [Run locally](../README.md#run-locally) and [verify the extra example wheels](#reproduce-the-end-of-day-from-a-terminal). Open **Example replay** and select **Heading crash**.

1. Open **Show source excerpts**. Check the heading `# Release notes {: data-toc-label }` against the proposed source. The bare label has no value. Both `toc` and `attr_list` must be enabled.
2. Expand the release selection. Keep the default 16 releases for this run. **Latest two** would miss the crash. Select **Run on 16 releases**.
3. Read **Observed behavior**. On CPython 3.12.14, only Python-Markdown 3.11.3 raised `TypeError`. The other 15 tested releases returned `<h1 id="release-notes">Release notes</h1>`. The browser groups consecutive results, so the same HTML appears on both sides of the exception.
4. Open **Compare two releases**. Compare 3.11.2 with 3.11.3, then 3.11.3 with 3.11.4. **Copy comparison** captures the difference. **Markdown** exports a readable report. **Save receipt** gives you JSON to rerun with **Open receipt** → **Replay**.

That evidence describes a single input. It cannot identify the responsible commit, establish the behavior of untested releases or justify an upgrade. Check whether the reported version was available, selected and measured. Yanked releases can appear for historical comparison.

## Check an upstream expectation

For a Markdown render or conversion, open **Check expected HTML** on the results screen. Paste the literal output you expect or choose a release under **Use output from**. Choose **Check HTML**. An empty input is checked only when you choose **Check empty output**. Changes to the expected text clear the previous comparison.

The comparison checks the final HTML string character for character. Spaces and trailing newlines matter. Pasted line endings use LF. Exceptions and missing measurements have separate lists. The tool does not render the markup, execute a pasted test or compare extra metadata. Your expectation stays in the tab unless you copy or download a Python test. The receipt and Markdown report omit it. **Copy summary** includes the receipt digest and version groups.

For a real example, open **Benchmarks → Example coverage → Merged tests for 2026 issues → Inspect Markdown #1712**. Import the issue, compare the source fingerprint, review the proposed operation and run on the default 16 releases. Read [the merged assertion](https://github.com/Python-Markdown/markdown/blob/2c96e36ba4750cf18583d62e2fcecff49e077419/tests/test_syntax/extensions/test_toc.py#L1618-L1631). Its expected HTML, `<h1 id="hello">Hello</h1>`, matched 15 releases. Release 3.11.3 raised a `TypeError`. The bundled teaching example uses a different heading, so its expected HTML contains `Release notes`.

## Keep a regression test in your own project

After **Check HTML**, expand **Use this check in your project**. Review the document, extension order, settings and expected string. Choose **Download Python test** to save a standard `unittest` file. The test compares the final HTML exactly. An exception also breaks the test. A converter with an earlier document processes it first to preserve state. The test omits the earlier output, metadata and any extra assertions. Selecting a measured value as the expectation is a decision about your own project.

The [heading test](examples/heading.py) and [receipt](examples/heading.json) came from the offline **Heading crash** example with 3.11.4 as the reference. The file names are shortened here and the Python file is formatted. Choose the check you need.

- **Test your installed dependency.** From the workbench directory, use the Python environment that contains the version of Python-Markdown your project uses. Run `python3 docs/examples/heading.py`. You can also copy the file into your test directory under a `test_*.py` name. This needs Python-Markdown and the standard library. You can test a release or a local build beyond our pins. Your environment controls extension discovery and optional packages.
- **Repeat the recorded comparison.** Open the JSON file through **Example replay → Open receipt** or run `python3 -EsBS -m stillbroken.lab replay < docs/examples/heading.json` from the workbench root with its verified wheels. A matching replay includes the `TypeError` from 3.11.3. The downloaded test would error there because it requires the expected HTML.

The Python file includes input and expected text even when it differs from every measured output. Keep it private if the example contains private data. Run it only in a trusted environment. The [five upstream examples](coverage-results.md#what-the-upstream-tests-say) use different inputs from this teaching example. Their exported tests reproduced all 80 recorded comparisons.

## When an older report looks fine

The five default sets cover 28 Click, 17 jsonpath-ng, seven pydash, 16 Python-Markdown and nine python-dateutil releases. For Markdown, expand the release selector for ten optional versions. **Select all** includes only compatible releases. Use **Default 16** to return to the standard selection. In the CLI, specify each extra **and** standard release you want with a separate `--version` argument. Once you specify a version, the CLI uses the explicit set.

In the [historical comparison](coverage-results.md#what-the-archive-changed), seven reports could be reproduced only on Python-Markdown 3.2.2. That package and four other older versions rely on an interface for loading extensions that is unavailable on the newer supported interpreters. To enable all 26 versions, start the app from the project root with an installed CPython 3.11.

```sh
python3.11 -EsBS -m stillbroken serve --port 0 --open
```

Try **Benchmarks → Example coverage → Testing earlier Markdown releases → Inspect Markdown #979**. The import reads the public title and body. Confirm the fingerprint, analyze the issue and review the proposed Markdown input. Include 3.2.2 and 3.3. On the [original example](https://github.com/Python-Markdown/markdown/issues/979), the older release leaves trailing asterisks in the output. Check the emitted HTML as plain text. The observations establish a difference on that input only.

Use the following commands to re-read and check the original public report with the exact study interpreter, CPython 3.11.18. The first command also needs Node 24, the verified wheels and network access to GitHub. The second runs from the new receipt offline. The receipt includes the selected input. Check it before sharing.

```sh
out="$(mktemp -d)"
python3.11 -EsBS -m benchmarks.coverage_more --replay 'Python-Markdown/markdown#979' --receipt "$out/archive.json"
python3.11 -EsBS -m stillbroken.lab replay < "$out/archive.json"
```

Expect 26 measured releases, two distinct outputs and `comparison.matches` set to `true`. The saved receipt identifies the wheel hashes and interpreter. The CLI refuses an existing output path.

## Reproduce the end of day from a terminal

Use the project root and one shell throughout. These snippets use `jq` to read JSON. The two verification commands work offline. For a fresh checkout, run them in order without `--verify-only` once with network access. The [base](../scripts/fetch_wheels.py) and [example](../scripts/fetch_examples.py) scripts populate `.work/wheels`. Set `STILLBROKEN_WHEELS` to use a different wheel directory.

```sh
PYTHON="$(sh './Launch Still Broken.command' --python)"
"$PYTHON" -IBS scripts/fetch_wheels.py --verify-only
"$PYTHON" -IBS scripts/fetch_examples.py --verify-only
example_lab() {
  "$PYTHON" -EsBS -m stillbroken.lab "$@"
}
out="$(mktemp -d)"
cat > "$out/report.json" <<'JSON'
{"report":{"package":"python-dateutil","body":"dateutil.parser.isoparse('2024-03-01T24:00:00Z')"}}
JSON
example_lab plan < "$out/report.json" > "$out/plan.json"
jq '.candidates, [.releases[].version]' "$out/plan.json"
```

The browser's **End of day** sample uses the same operation. Planning runs no package code. Check that the sole candidate calls `isoparse` with the exact timestamp and empty options. For a different report, review each candidate's evidence and scope before choosing its index. The full ID binds the proposal to the report text and package. Plan again after edits.

```sh
id="$(jq -er '.candidates[0].id' "$out/plan.json")"
example_lab run --id "$id" --version 2.7.5 --version 2.8.0 --receipt \
  < "$out/report.json" > "$out/midnight.json"
jq '.releases[] | {version, result, error}' "$out/midnight.json"
example_lab replay < "$out/midnight.json" > "$out/replay.json" &&
  jq -e '.comparison.matches' "$out/replay.json"
```

Both releases returned midnight UTC. **2.7.5 returned March 1 and 2.8.0 returned March 2.** A matching replay prints `true` because it reproduced both observations, including their disagreement. On `false`, inspect `comparison.changed_or_failed` and the release errors. The replay command can exit successfully even when observations drift. Test the JSON field explicitly.

Omit `--version` from `run` to cover all compatible pins. Omit `--receipt` to see the full result, including any matches against an explicit expected literal in the report.

## Use a behavior check in CI

Suppose your billing importer treats `24:00` as the start of the next day. Choose 2.8.0 as your measured reference after inspecting its **entire** result. In the browser, select it under **From release** and expand **Use this comparison as a regression check**. The CLI can also compare with another pinned version outside the receipt.

```sh
example_lab check --reference 2.8.0 --version 4.0.0 < "$out/midnight.json"
```

This returns **0** for an exact match. Substitute 2.7.5 to see **1** for a difference. **2** means invalid or inconclusive, including a reference that failed to reproduce. Repeat `--version` for multiple targets. The [check](../stillbroken/lab/check.py) remeasures the reference and targets. Exact comparison includes number types, key order, warning fields and even a recorded exception type.

Commit the reviewed receipt with a short explanation in your repository. Pin the Still Broken revision and Python version in CI, provision its wheels, then run the check from that checkout with the receipt path and your proposed dependency version. In a fresh shell, replace `example_lab` with `python3 -EsBS -m stillbroken.lab`. Keep an application test that imports the timestamp through your billing code and asserts the resulting invoice date. The wheel check runs independently of your application, its lockfile and local patches.

## Decide whether the example fits

Choose **Package** to override automatic detection. An override selects which operations to look for. It cannot establish which library your program imported. Review each proposed call against the failing attempt, especially when a report also describes a workaround. Only the primary title and body supply evidence. The [planner](../stillbroken/lab/service.py) offers up to four candidates. If none fit, use **Ask for a smaller example** when available.

| Package | Useful inputs | What can be lost |
| --- | --- | --- |
| Python-Markdown | Up to 1,280 characters and 56 lines with supported bundled extensions | HTML is compared as text. Browser layout and external plugins are outside the check. |
| python-dateutil | Literal parser calls, calendar arithmetic, short recurrences and small input comparisons | General `parse` defaults to January 1, 2026 at midnight. A supplied default overrides it. The two-digit year reference remains 2026. |
| Click | Declarations, argument lists, prompt replies, progress bars, exception messages and help requests | Fixed observers can record parsed values or callback order. Application callbacks and the user's shell never run. |
| jsonpath-ng | Parser import, path, inline document and a literal replacement for supported writes | Regular expressions are excluded. Rendered paths can change while matched values stay identical. |
| pydash | Supported calls on small collections and literal arguments | Fixed recorders can observe random bounds or retry attempts. They cannot reproduce arbitrary callback behavior. |

### Check the actual operation

A report can contain a failing example, a control and a workaround. Inspect **Review inputs** before you select a check. The runner can measure a smaller part of the example when it explains the limit. That result may still leave the original question open.

- **Click.** A declaration check can compare the generated name, help text or the difference between a normal return and `SystemExit`. A stream check compares a binding captured before invocation to a binding created during invocation. A progress trace uses an in-memory terminal, a redirected stream and a simulated clock. The paced trace advances two seconds per step, without sleeping. An API missing on a release leaves a gap.
- **Python-Markdown.** The reader preserves indentation, embedded newlines and spaces inside Python literals. It can measure two consecutive conversions on one object or compare a document with explicit expected HTML. A configuration key must match the declared extension name exactly. Check inferred extension choices on prose reports. Highlighting runs without Pygments.
- **Calendar and time.** Recurrences normally require an explicit start and a count from 1 to 24. Short unfiltered intervals with an explicit end also qualify when at most 24 occurrences are possible. Counted `rrulestr` strings can use a [reviewed set of time zones](../stillbroken/lab/calendar_zones.py) from the verified `tzdata` 2026.6 wheel. The runner supplies an explicit `ZoneInfo` mapping. It does not exercise the host’s zone lookup. POSIX `tzstr` and transition checks take literal strings.
- **Several inputs.** A short literal loop or a comparison of parser settings can become a series of calls. Inspect every input. The observation lists the result or exception for each case in order. That can differ from a program that stops at its first exception. The supplied Python loop never runs.

For example, paste this into **Example replay** and choose **python-dateutil**. The preview should preserve the single space in one case and a tab in the other.

```python
from datetime import datetime
from dateutil.rrule import rrulestr

for separator in (" ", "\t"):
    rule = "RRULE:FREQ=DAILY;\r\n" + separator + "COUNT=2"
    print(list(rrulestr(rule, dtstart=datetime(2026, 1, 1), unfold=True)))
```

On 2.9.0.post0 the space case returned January 1 and 2 and the tab case raised `ValueError`. This reduction of [dateutil #1591](https://github.com/dateutil/dateutil/issues/1591) is a development example. An exception in the second case is observable even if the first succeeded.

## Trust and sharing

The [runner](../stillbroken/lab/engine.py) validates a structured operation of at most 4,096 UTF-8 bytes. It verifies package and dependency wheels against pinned hashes. Each measured release runs twice in one worker and once in a fresh worker, with controls before and after in both. An eight-second worker timeout, disagreement or failed control leaves a release unmeasured. A repeatable library exception such as the heading's `TypeError` counts as an observation. Worker restrictions assume trusted wheels.

**Import issue** contacts GitHub for a public issue. For private reports, paste a sanitized example into the local app. Sensitive-text detection can miss secrets. Workers run only the reviewed operations with the approved inputs. They never execute report code.

Receipts omit the report narrative and expected literal but preserve inputs, outputs or errors, release hashes, Python version and repeat count. Review exports and CI logs before sharing. Keep the original JSON intact. Replay checks its digest, validates the inputs and compares release hashes with local pins before remeasuring. The digest cannot authenticate the author.
