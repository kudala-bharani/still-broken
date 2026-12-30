# Check an object without exporting it

An API can return a useful object that the isolated worker cannot serialize. If the report concerns its class or a failure during copying, review one of these narrower checks before running it.

| Question | Example call | Expected result |
| --- | --- | --- |
| What class name does the result report? | `type(unit.make('x')).__name__` | `'Record'` |
| Can Python deep-copy it and report the copied object's class name? | `type(copy.deepcopy(unit.make('x'))).__name__` | `'Record'` or a specific exception such as `ValueError` |

For a local package named `unit` with a public `make` function, a comparison could look like this. Running `check` approves the operation.

```sh
python3 -EsBS -m workbench check --project ./before --against ./after \
  --call "type(copy.deepcopy(unit.make('x'))).__name__" --want "'Record'"
```

Omit `--want` to observe the result without asserting an expectation. Use `--raises ValueError` when raising that exception is the intended behavior. A matching name alone says nothing about field values, class identity across modules, or whether a copy shares nested objects with the original.

## What runs

The editor accepts these two outer forms around a checked public call or method. The parser constructs a typed plan with bounded inputs. The runner generates the operation from fixed templates and indexed identifiers. It rejects arbitrary attributes, extra arguments to `type` or `deepcopy`, and staged modules that shadow required standard library imports.

The API runs once per attempt. Binding, constructing a receiver and calling the API are setup. A failure there is inconclusive, even if the exception has the expected name. Only the final observation can supply a measured exception. Python can invoke package-defined copy hooks, so the [usual isolation limits](repository-isolation.md) apply. The full object stays inside the worker.

The two revisions must support the same setup. Each side runs twice. With an expectation and stable observations, a separate worker checks the generated `unittest` on each side. A disagreement leaves the result inconclusive. Receipts bind the canonical expression and `projection/1` grammar to the snapshot digests and generated test when present. These checks detect inconsistencies. Replaying a receipt is how to verify the behavior. Review literal inputs and outcomes before sharing a test or receipt.
