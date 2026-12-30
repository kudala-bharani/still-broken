# What can a passing test miss?

Two small changes kept every previous check green. One left a caller’s dictionary untouched. The other made an omitted flag truthy. Both changes were simulated in memory. The published wheels passed the stronger tests.

| Package and behavior | Previous checks | Added checks | What the caller saw |
| --- | ---: | ---: | --- |
| jsonpath-ng 1.9.1, published | 7/7 | 1/1 | Original dictionary contained `{"c": 2}` |
| Same wheel, update a copy | 7/7 | 0/1 | Original dictionary still contained `{"c": 1}` |
| Click 8.2.1, published | 3/3 | 2/2 | Omitted flag gave the boolean `False` |
| Same wheel, stringify flags | 3/3 | 0/2 | Omitted flag gave the nonempty string `'False'` |

## Inspect the object after the call

For [jsonpath-ng #104](https://github.com/jsonpath-ng/jsonpath-ng/issues/104), the six release checks inspect returned values. The [seventh check](mutations.md) inspects the original `UserDict`. In the new simulation, `Fields.update` copies instances of `dict` before updating them. The returned dictionary still looks correct, and `UserDict` takes the unchanged path because it wraps a dictionary.

The eighth check keeps a reference to the input and examines it after the call.

```python
data = {"c": 1}
parse("'c'").update(data, 2)
assert data == {"c": 2}
```

## Inspect the value inside the callback

For [Click #2897](https://github.com/pallets/click/issues/2897), the three release checks compare printed output. The simulation converts the result of boolean conversion to a string for non-eager flags. Both versions print `False` when `--version` is absent. Only the simulated version would enter an `if value:` branch in that case.

The two added tests capture the callback argument and use `assertIs` to require the actual booleans `True` when supplied and `False` when omitted. The [recording](../benchmarks/strength.json) includes the value, type and truth value for both calls.

## Try a stronger test on your checkout

From the Still Broken project root, export either test. Both use standard Python `unittest` and include the previous checks. The simulations stay in the experiment.

```sh
python3 -B -m benchmarks.strength --test jsonpath-nonmapping > test_jsonpath_state.py
python3 -B -m benchmarks.strength --test click-typed-flag > test_click_callback.py
```

Run the matching file with the target project’s Python environment and dependencies. Replace the path with the repository root.

```sh
python3 -B test_jsonpath_state.py --checkout /path/to/jsonpath-ng
python3 -B test_click_callback.py --checkout /path/to/click
```

The script verifies the imported package against the flat or `src` layout and prints its path. Omit `--checkout` to test whichever copy the environment imports. Each check runs once. If a control fails, inspect that failure before interpreting a symptom.

## Reproduce the comparison offline

With the [pinned wheels](runner.md) available, run both commands from the project root.

```sh
python3 -B -m benchmarks.strength --check
python3 -B -m unittest discover -s tests -p test_strength.py -v
```

The [experiment](../benchmarks/strength.py) starts four isolated interpreters, one per row. Each loads a verified wheel and repeats every check three times. The command compares all 26 observations with the recording from CPython 3.12.14. The [tests](../tests/test_strength.py) also execute the original and strengthened files on both versions of each behavior, including the intermediate `UserDict` file for JSONPath.

These two examples were chosen after inspecting the test code. They show specific gaps in these inputs. They cannot estimate how often a real patch slips through, characterize the upstream suites or change the release recommendations.
