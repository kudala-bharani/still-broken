# How report expectations are selected

The planner first identifies a call and its source line. Then [the intent resolver](../workbench/intent.py) looks for the reporter’s desired behavior for that exact observation. A model suggestion cannot supply a missing result or break a tie.

For example, consider this report.

```python
print(read("a")[0])
print(read("b")[0])
```

**Expected output**

```text
'alpha'
'beta'
```

The second expression has an expected string of `'beta'`. The report leaves the full return value of `read("b")` unspecified. If the second output line is missing, the resolver leaves both expectations unset. A single shared value needs an explicit statement such as “Both calls should return `None`.”

The current repository planner uses a more conservative input filter before calling this resolver. Console output and text or log fences are excluded from the input stream. For a labeled expected output that this filter drops, enter the value in Review. A matched pair of Python console transcripts has a separate parser that compares identical inputs and reads a typed output. A printed string of digits alone cannot identify an integer return value.

## Evidence and limits

- The resolver accepts a grounded Python expression and a one-based line number. The planner remains responsible for validating the operation, arguments and signature. The existing single-assertion path stays independent.
- Positive evidence can come from assertions, exception checks, comments, nearby prose or a labeled output block. The result includes an exact report passage of at most 600 characters. Conflicting typed values, including `1`, `1.0` and `True`, cannot corroborate each other.
- The search covers the selected line and up to 47 following lines. It handles simple aliases and matches projections such as `list(...)` and indexing. It does not simulate a program, infer a count from a request for silence, or reconstruct a raw value from transformed output.
- A separate Python process parses syntax with a CPU limit and a wall-clock timeout. It never runs report code or imports the target project. The resolver receives no measured results. If parsing fails or the evidence is insufficient, it returns `(None, "")`.

These rules are conservative heuristics. Review the call and quoted evidence together before using an expectation in a test.

Run the [focused tests](../tests/test_report_intent.py) from the project directory.

```sh
python3 -EsBS -m unittest discover -s tests -p test_report_intent.py
```

## Binding the request to the last operation

The [current planner](../workbench/guided.py) first gets a proposal from [the previous planner](../workbench/investigator.py). A [bounded parser](../workbench/claims.py) receives the report, the validated expression and its line, plus two flags about the existing expectation and ambiguous bindings. There is no access to later source, observed results or the model’s proposed answer. The parent accepts only fixed transformations and a short, literal quotation from the report. The editor must be able to parse the revised operation back into exactly the same representation.

- A labeled JSON block can supply a typed result. A single explicitly requested display for `print(...)` can supply text. A displayed `003` stays a string.
- A single, unqualified request for a lossless round trip can justify comparing a nested reader and writer to the original string. Check whether every character really matters. The rule refuses known alternatives, multiple conversions and normalization requests.
- A simple loop over literal inputs can identify a displayed observation for the selected example. An exact requested first item must have the same unique list label and input. Identical-looking sibling values, repeated labels and conflicting alternatives do not qualify.
- The name of a class returned by [a type or copy check](projections.md) can show a narrow change. It says nothing about missing attributes or the values of nested objects.
- If a later computation consumes an assigned value, its final expected output can be unsafe to use for the earlier step. The planner can leave the expectation open and explain the reason.

The input and final result can still be mismatched. Always inspect the quotation and the test. The [development tests](../tests/test_claims.py) include near misses and an independent execution of a round-trip regression.
