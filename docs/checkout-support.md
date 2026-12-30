# Missing generated version files

Some Python projects create a small version module during packaging. A source checkout can lack that module even when the public function you want to call has no use for a version. Python imports the package initializer first, so the missing file can block every call in the package.

**Keep strict mode for evidence.** If the project has an authentic generated file for the revision, include it in the selected checkout and re-index it. The workbench only sees the frozen Python sources. It cannot recover a release number from a tag or tell which packaging tool produced a missing file.

## Explore an import failure

For a custom project, expand **Missing a generated version file?** and select **Include the exploratory flag in the command** or start the lab with the flag below. Review the added files and diagnostic message before deciding whether to run a check.

```sh
sh './Launch Still Broken.command' --project /path/to/project --version-files
```

Use `prepare(snapshot)` for a static check. It accepts an existing [index](../workbench/index.py) snapshot from a directory or a local Git revision. Its diagnostics describe a possible blocker. The isolated worker suppresses tracebacks, so this check cannot establish which import failed at runtime.

For an exploratory run, explicitly enable `version_files=True` on the original snapshot. The following example uses an illustrative package with a public `scale` function.

```python
from pathlib import Path
from workbench import checkout_support, index, isolate

original = index.scan(Path("my-project"))
strict = checkout_support.prepare(original)
print(strict.info()["diagnostics"])

support = checkout_support.prepare(original, version_files=True)
print(support.info())
if support.caveated:
    call = {"module": "units.api", "function": "scale", "args": [5], "kwargs": {}}
    result = isolate.run(support.snapshot.files, call)
    print({"checkout": support.info(), "observation": result})
```

The only supported addition is one missing `<package>/_version.py` containing exactly this line and a trailing newline.

```python
__version__ = "0+unknown"
```

This value is synthetic. Keep the compatibility label and diagnostics with the observation. Never count an assisted result as a strict reproduction, a verified regression, or proof of a fix. A project can consult metadata dynamically, and the presence of a module can itself change behavior. Rerun in strict mode with authentic metadata to check a result.

## Eligibility

The check deliberately recognizes a narrow, common pattern.

- One top-level package initializer unconditionally imports only `__version__` from `._version` or its fully qualified local equivalent. The name appears once in a literal `__all__` list or tuple.
- The initializer otherwise consists of simple imports, literal string collections and constant expressions. Conditional imports, fallback handlers, wildcard imports, calls, function bodies, extra version symbols and renamed version imports are ineligible.
- No other indexed runtime source contains the literal marker `_version`. Even a comment can prevent support. Existing modules, package directories with indexed source, case variants, ambiguous packages and standard library package names are left alone.
- The original index must fit within the file and byte budgets, including tests and the addition. Truncation, syntax errors, symlinks and other unusual omissions block support. Normal exclusions for hidden entries, excluded directories and excluded scripts are allowed.

The parser examines source in a separate, time-limited interpreter. The check never imports the project, executes a build script, reopens the checkout, installs a dependency, changes a source file or supplies other missing imports. A declined request keeps the strict snapshot. Calls still use the [existing OS isolation boundary](repository-isolation.md).

## Provenance and replay

`support.info()` contains the requested `mode`, `original_digest`, execution `digest`, relative paths in `added`, plain-text `diagnostics`, and `caveated`. The last field is true exactly when a file was added. A request without an addition reuses the original snapshot and digest.

An assisted snapshot has a distinct SHA-256 identity over a versioned policy prefix and the length-delimited original digest, relative path and added bytes. Its runtime file and byte counts include the addition. Search results, source excerpts, indexed symbols and the checkout remain unchanged. The synthetic file cannot be cited as source evidence. Keep both digests and the support details with a saved run. To replay it, start with the original index and request the same option again. Preparing an already assisted snapshot raises an error.

## Local checks

Run the synthetic tests from the project root. Set `STILLBROKEN_TEST_BOX=macos` on a supported Mac to include the isolated public-call check.

```sh
python3 -EsBS -m unittest discover -s tests -p test_checkout_support.py -v
```

## Temporary distribution metadata

Some packages look up their installed version through `importlib.metadata` on import. In a source checkout the corresponding distribution may be missing. When the lab identifies a self-version lookup, use the top-level import name only if it is also the distribution name. For example, the following local command applies to a matching pair of `humanize` checkouts.

```sh
sh './Launch Still Broken.command' \
  --project "$HOME/projects/humanize-before" \
  --against "$HOME/projects/humanize-after" \
  --distribution-metadata humanize
```

The [setup reader](../workbench/distribution.py) requires a simple, unambiguous version lookup in the package initializer. The worker receives one temporary `METADATA` file containing the package name and the placeholder version `0+unknown`. The original Python sources remain unchanged. No package is installed and no dependency is fetched. Rejections can mean that the package needs real installation metadata or has a more complex initializer.

Review the distribution, temporary version and metadata digest in **Project**. The receipt records the exploratory setup and requires that same setting for replay. This can help diagnose an import. It cannot establish the historical version or reproduce version-dependent behavior. A missing generated `version.py` import and a missing distribution are different problems. The lab reports likely missing or excluded modules without fabricating their implementation.

## Large Python dictionaries

The normal index skips Python files larger than 512 KiB. If importing a package needs data from a skipped module, the lab can add that module to an exploratory worker. In **Open project**, choose local directories and expand **Did the index skip a large dictionary?**. Enter one path per line, relative to the checkout. The lab needs the same paths in both directories. This option cannot be combined with a Git reference, generated version files, temporary metadata or dependency wheels.

The following example uses two dictionaries from [G16](test-drafting.md#the-five-inconclusive-tests).

```sh
sh './Launch Still Broken.command' \
  --project "$HOME/projects/pypinyin-before" \
  --against "$HOME/projects/pypinyin-after" \
  --literal-table pypinyin/pinyin_dict.py \
  --literal-table pypinyin/phrases_dict.py
```

- **Try the original bytes first.** The [reader](../workbench/literal_tables.py) accepts one to three oversized modules, each at most 3 MiB, totaling at most 5 MiB. It requires ordinary files inside indexed Python packages and rejects links. A separate [syntax check](../workbench/literal_table_worker.py) accepts a single UTF-8 dictionary assignment. Keys are strings or integers. Values can also use simple lists. Imports and calculations are excluded apart from an optional `unicode_literals` declaration.
- **If a worker exhausts its memory**, consider adding `--render-tables` to the same command. The [renderer](../workbench/table_render.py) gives the worker smaller modules of up to 192 KiB each. The generated Python code changes. This can affect imports, module names, memory and code inspection. Original files remain untouched.
- **Inspect the result.** Open **Project → Exploratory dictionary files** to see the exact input hashes. Replaying requires the same data and mode. Neither mode earns strict evaluation credit.

In G16 the original modules exceeded the worker memory limit during import. The generated modules allowed the same check to run on both snapshots. It is evidence about those derived snapshots.

```sh
python3.12 -EsBS -m unittest tests.test_literal_tables tests.test_table_render tests.test_table_integration
python3.12 -IBS scripts/replay_assisted.py G16
```
