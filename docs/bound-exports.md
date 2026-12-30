# Reviewing a reconstructed default instance

Some packages expose a method that already belongs to a shared object. The local planner can suggest checking the same public method on a fresh object. **Review the state assumption before running the check.** The shared object may have accumulated state, read different configuration or been initialized at a different time.

For example, `booklet/decoder.py` might contain these declarations.

```python
class Reader:
    def read(self, value):
        return value.strip()


_shared = Reader()
read = _shared.read
```

If `booklet/__init__.py` contains `from .decoder import read`, a report can use the package name.

```python
from booklet import read as load

assert load(" raw ") == "raw"
```

The suggested call is `booklet.decoder.Reader().read(' raw ')`. Its review note identifies the substitution. The quoted assertion remains the evidence for the expected string. A successful check describes the fresh instance only. If the bug depends on earlier calls or a configured shared object, skip this suggestion.

## What qualifies

- The report names the function through an explicit import, import alias or exact qualified name. A call through `booklet.decoder` can use its public module export directly. A call through `booklet` needs a direct, same-name relative re-export. An unqualified `read(...)` on its own supplies too little information.
- The defining module must contain a public class, a synchronous instance method and either a direct assignment such as `read = Reader().read` or a single, earlier no-argument construction as shown above. A bare class or a class with only the unshadowed built-in `object` as a base can qualify.
- Each example has imports followed by one literal call, a simple `print` around that call or a direct equality or identity assertion with a supported literal. Separate Markdown examples have independent imports. A prose expectation goes through the [existing intent resolver](intent.md) using the reported function. Without reliable evidence, the check has no expected result.
- The [discovery code](../workbench/bound_exports.py) declines ambiguous declarations, modified receivers, unknown decorators on the selected definitions, custom construction hooks, wildcard imports, conditional setup and unsupported projections. Its checks are syntactic. They cannot rule out every indirect side effect or establish that the objects are interchangeable.

## Boundaries

Discovery reads the frozen package initializer and matching immediate child modules. It does not reopen the checkout, import the package, run report code or register any new catalog names. The ordinary catalog validates the proposed constructor, method and arguments. Execution and test generation receive the existing call format.

The report is limited to 32,000 characters. Discovery skips triple-quoted strings and backslash continuations because console cleanup could change their contents. It considers at most 24 source files totaling 2 MiB, and returns up to ten examples with complete evidence of at most 1,200 characters each. A disposable parser gets two CPU seconds, a three-second wall timeout and a 256 MiB address-space limit on Linux. Ambiguous duplicate module paths, parser failure or exhausted input budgets yield no suggestion.

Run the [invented-package tests](../tests/test_bound_exports.py) from the project directory.

```sh
python3 -EsBS -m unittest discover -s tests -p test_bound_exports.py
```
