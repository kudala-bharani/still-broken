# Supply a missing Python dependency

If an isolated call reports `Package import failed.`, check which imports the package requires. That message alone cannot identify a missing dependency. A broken initializer or omitted project file can produce the same result.

**Use wheels from a trusted local source.** Check the archive SHA-256 against an independently trusted lockfile or artifact inventory. A wheel author controls both the source and the checksums in `RECORD`. Internal consistency alone gives no guarantee about authorship or behavior. A dependency can run code at import time and read the staged checkout.

## Try a local wheel

Start from the Still Broken project directory. These examples use an invented package and wheel. Substitute your checkout, wheel and public call.

```sh
sh './Launch Still Broken.command' --project "$HOME/projects/units" \
  --dependency-wheel "$HOME/wheels/mint_factor-1.2-py3-none-any.whl"
```

The same flag works with `python3 -EsBS -m workbench` on `serve`, `analyze`, `check` and `verify`. Pass `--project` and repeat `--dependency-wheel PATH` for each local archive, including any transitive dependencies. Omit the flag for the normal checkout.

```sh
python3 -EsBS -m workbench check --project "$HOME/projects/units" \
  --dependency-wheel "$HOME/wheels/mint_factor-1.2-py3-none-any.whl" \
  --call 'units.api.scale(7)' --want 21 --receipt units-check.json

python3 -EsBS -m workbench verify units-check.json --project "$HOME/projects/units" \
  --dependency-wheel "$HOME/wheels/mint_factor-1.2-py3-none-any.whl"
```

The second command previews the receipt. Add `--run` to approve another isolated execution. With `--against` or `--base-ref`, the same frozen dependencies apply to both sides. [Version file support](checkout-support.md), if requested, runs first.

## What changes

The [loader](../workbench/dependency_wheels.py) reads only the named archives into memory. It never searches installed packages, downloads third-party code, resolves requirements, installs anything, extracts an archive to disk or imports the dependency. The [isolated worker](repository-isolation.md) stages the approved `.py` bytes alongside the checkout for each run. Search, source excerpts and selectable definitions still come from the checkout.

**Treat a result as exploratory.** The chosen dependencies can change behavior even if imports already worked. They do not establish the historical environment, a regression or a fix. A generated test still needs the intended project and dependencies when run elsewhere. Validate important results in the project's own pinned environment.

Each side's support details include the original and execution digests and a `wheels` list in filename order. The default entry contains the basename, whole-archive SHA-256, staged source count and staged byte count. Keep the original wheels for replay. Moving them preserves the identity. Repacking one changes it even if all Python files stay identical.

For direct Python use, call `bundle = dependency_wheels.read(paths)` once and save `bundle.info()` with the observation. Pass that same bundle to `dependency_wheels.prepare(snapshot, bundle)` once per checkout. An empty bundle returns the original snapshot unchanged. An invalid wheel or a second application raises `ValueError`.

## Load importable modules only

Some pure-Python libraries also ship a command or extra package documentation. The standard mode rejects those archives. For a trusted local wheel, explicitly request the restricted omissions if the application only needs to import the library.

```sh
sh './Launch Still Broken.command' --project "$HOME/projects/units" \
  --dependency-wheel "$HOME/wheels/mint_factor-1.2-py3-none-any.whl" \
  --wheel-modules-only
```

This mode checks the full archive, including the hashes and sizes of files it leaves out. It recognizes a limited set of credits, short package documents (`CHANGES`, `LICENSE` or `README`), a package-level `__main__.py`, and a single console entry or narrowly defined Python launcher. It checks that command targets belong to the same archive. It does not register commands, supply these omitted files to the worker, or admit arbitrary package resources. Ordinary imported modules can still run code. The support record adds `modules_only`, `omitted` and counts by omission type. A documentation count appears only when applicable. The same flag must be used for receipt replay.

A wheel may retain an old command path under `package/scripts/`. The opt-in mode can omit a pair of files there if the package initializer is empty and a module named for the package only re-exports names from the console entry’s module. The console function must be among those names. Both files must be non-executable and pass the archive checks. Neither reaches the worker. No other member of that directory is allowed. The receipt counts both files under `legacy_command`. An import that still needs that old alias can fail.

The Python equivalent is `dependency_wheels.read(paths, modules_only=True)`. Results with any wheel remain exploratory. Recheck a useful result in the project's actual test environment.

## Accepted input

- Supply up to eight regular local files without hard links or symlinks. Each archive may use up to 4 MiB. The combined limit is 1,024 ZIP entries and 8 MiB expanded, with up to 512 KiB per entry. Use ordinary single-part, stored or deflated ZIP archives without encryption.
- Use `py3-none-any` or `py2.py3-none-any` wheels with a matching distribution, version, purelib declaration, wheel format 1.0 and compatible tags. The loader checks common numeric `Requires-Python` ranges against the host interpreter. Check the Python version of a separate container yourself. Unsupported version syntax is declined.
- Provide a complete `RECORD` with unpadded URL-safe SHA-256 and exact sizes for each regular file, except the empty checksum and size for `RECORD` itself. Standard metadata, recognized license text, type stubs and `py.typed` are checked and left out of the worker. Code that reads package resources or installed distribution metadata may fail.
- The loader accepts UTF-8 Python source with ordinary ASCII module paths and applies the indexer's path and sensitive-content filters. In the default mode it rejects native extensions, bytecode, startup hooks, scripts, `.pth` files, unknown data files and unsafe paths. Source syntax and runtime behavior remain unverified until execution.
- Choose one wheel per distribution. Wheels cannot share a top-level import name with each other or with indexed project modules, including namespace packages. Case aliases, standard library names and reserved worker modules are rejected.
- The combined checkout, tests and additions must fit the [index limits](repository-index.md). The worker must also have room for one generated regression file of up to 256 KiB. A rejected wheel stops setup before execution.

## Offline checks

```sh
python3 -EsBS -m unittest discover -s tests -p test_dependency_wheels.py -v
```

Set `STILLBROKEN_TEST_BOX` to `macos`, `docker` or `podman` with an available backend to include the isolated import and generated regression check. All test wheels are constructed locally from invented source.
