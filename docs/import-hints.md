# Investigate an import failure

A check can stop at `Package import failed.` before it reaches the operation you want to test. The worker keeps exception text private. The workbench can still point to source lines worth inspecting.

For example, suppose `src/loom/__init__.py` imports a local file whose second line reads `from paint.mix import tint`. If the staged snapshot has no `paint` module, the hint gives its name, the path of the local file and line 2. Open that line and compare it with the project’s documented requirements. An import name can differ from a distribution name. Never install a package just because the source references a similar name.

- Check the project root, any skipped files and the revision. A partial index can omit a local package.
- Compare the snapshots separately. Each suggestion uses the sources and dependencies available on that side.
- If a required module comes from a trusted pure-Python wheel, review the [local wheel workflow](dependency-wheels.md). For generated package metadata, see [version file support](checkout-support.md). Either change makes the resulting comparison exploratory.

A hint is a lead. The failure could instead come from an initializer, an incompatible Python version, an unavailable resource or a missing transitive dependency. Finding no hints leaves those possibilities open. The original result and receipt stay unchanged.

## How the check works

[The helper](../workbench/import_hints.py) starts at the requested module and its package initializers. It follows direct, top-level imports through nearby indexed modules in source order. It skips wildcard imports, branches, type-checking blocks, function bodies, exception handlers, dynamic imports and unresolved relative names. It filters standard-library names and roots already present in the staged files. Optional wheels count as present, but this helper never parses their code.

An isolated parser reads only previously indexed source. It receives up to 64 files totaling at most 1.5 MiB and follows at most four local hops, 16 modules and 256 edges. The response contains at most six public import names with source coordinates. Sensitive names are filtered. Timeouts and malformed responses can suppress suggestions. The check never executes source, searches the host environment, contacts a registry or changes the worker.

Run the [synthetic tests](../tests/test_import_hints.py) from the project root.

```sh
python3 -EsBS -m unittest tests.test_import_hints
```
