# Evidence check

Two planners can agree on the right test and still get its inputs wrong. The local classifier and keyword rules share an extractor. When an issue defines a list on one line and samples it on the next, both can choose the right sampling test while silently relying on the template’s default length.

The optional **Evidence check** route reviews that proposal against the report. It runs offline, uses the existing [local planner](planner.md) and adds deterministic checks. Its version is `evidence-1`. The route proposes a test for human review. Only the [runner](runner.md) executes a test against installed releases.

## Try a correction

Run the following from a checkout with Python 3.11 or later.

```python
from stillbroken.guard import assess_plan
from stillbroken.planner import plan
from stillbroken.runner import catalog

report = """Pydash
cities = ('NY', 'SF', 'LA', 'DC')
sample_size(cities, 0) picked a city."""
probes = catalog()
original = plan(report, probes)
reviewed = assess_plan(report, probes)

print(original["params"], original["defaults_used"])
print(reviewed["params"], reviewed["parameter_sources"])
print(reviewed["signals"])
```

The local plan starts with size 3. The review finds four literal entries in the assignment, preserves the requested count of zero and records that assignment in `parameter_sources["size"]`. The test checks the number of sampled items. It uses representative data, so the city names are never inserted into a program.

## Three possible decisions

| Report | Decision | Why |
| --- | --- | --- |
| Four cities and a zero sample count, as above | `ready` | The assignment provides a single length and the call supplies the count. |
| “Click CliRunner drops stderr after sys.exit(4). It also fails after sys.exit(8).” | `clarify` | Choosing one exit code would discard another reported failure. The user can isolate one call. |
| “Click. There is no color in stderr after sys.exit(4).” | `unsupported` | This test measures missing error text. It cannot check color rendering. |

Both abstention states clear the probe ID, inputs, defaults and parameter sources. They preserve the reason and any useful report excerpts. A clarification also includes a question.

## How the review works

1. **Compare the routes.** The [reviewer](../stillbroken/guard.py) runs the frozen `pa-tfidf-2` model and keyword baseline. If they propose different checks, it asks which behavior matters. One route can supply a candidate by itself. When a working clause masks a failure after “works until,” the reviewer can retry the keyword route on that clause’s continuation.
2. **Check the behavior.** Each operation requires a relevant subject and condition. A report about `full_path` must involve hashing or use as a key. A report about option provenance must describe conversion. A single API name cannot establish either condition. The reviewer also checks for contradictory contexts, such as a formatting complaint about otherwise visible output.
3. **Trace the inputs.** The reviewer checks literal numbers, fields, switches, ranges and collection sizes. It can follow one identifier to a preceding flat list or tuple assignment. It declines to resolve computed collections and repeated assignments. When multiple boolean switches are declared, the reviewer looks for a unique one mentioned outside the declarations. For multiple negative indices, it looks for a unique failure in the nearby text.
4. **Keep provenance.** Changed values need a source excerpt present in the report. Each remaining template default is listed in `defaults_used`. The runner validates the final inputs against the allowed types, bounds and relationships. If a version remains unclear, the reviewer looks for one failing clause with a stable release in the primary report. Linked examples can supply context without assigning their release to the reporter.

`assess_plan(text, catalog, package=None)` returns the [standard plan fields](planner.md#why-separate-the-choice-from-the-inputs) with `mode="guard"`, `model="evidence-1"` and `engine="Evidence check"`. The `signals` list records each initial route, the review decision, and the input counts when a proposal is ready. A supplied flag or recovered version may add another signal. Match strength reflects the local text model’s support for the chosen operation. It gives no probability that the input values are correct or that a release fixes the issue.

## Evidence and limits

The first two evaluation splits became development material for this route. Their errors informed the scope checks and extraction review. They provide debugging evidence only. See the [evaluation](evaluation.md) for the separate study of the frozen route. The [development tests](../tests/test_guard.py) use hand-authored reports, the four built-in examples, conflicting conditions and restricted catalogs.

```sh
python3 -m unittest discover -s tests -p 'test_guard.py'
```

The review is intentionally narrow. It reads English text and small literal fragments. It does not understand general Python control flow, infer the contents of external files or execute user code. A reference to an option in explanatory prose can resemble an invocation. Missing context and different symptoms in a single paragraph can still cause the wrong decision. Read the cited text and inspect the preview before accepting any proposal.
