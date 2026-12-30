# Can a bad fix pass all six checks?

**Yes.** A simulated fix that updates only instances of `dict` passed all six checks for [jsonpath-ng issue #104](https://github.com/jsonpath-ng/jsonpath-ng/issues/104). It silently skipped a valid update to a Python `UserDict`. One extra assertion caught the difference.

The planner chooses from predefined tests. This experiment holds that choice fixed and asks whether the selected recipe can distinguish different fixes. Updating or filtering field `c` on `['c']` and `'c'` should leave each input alone. Two controls check that the same methods still change a dictionary. Both use ordinary dictionaries, leaving other mutable mappings untested.

## Why this shortcut is plausible

In the pinned 1.8.0 wheel, `Fields.filter` already limits its work to instances of `dict`. Applying that same condition to `Fields.update` prevents the two reported errors. It also excludes `collections.UserDict`, a mutable mapping that wraps a dictionary. Both published versions tested here can update it.

The guard in [merged PR #259](https://github.com/jsonpath-ng/jsonpath-ng/pull/259) checks whether the input has a `get` attribute. The extra control inspects the original object after the call, so returning a changed copy would still fail.

```python
from collections import UserDict
from jsonpath_ng import parse

data = UserDict({"c": 1})
parse("'c'").update(data, 2)
assert dict(data) == {"c": 2}
```

## What changed under each test

| Base wheel | Behavior | Original checks passed | Final `data["c"]` in `UserDict` | Total passed |
|---|---|---:|---:|---:|
| 1.8.0 | Published release | 4/6 | 2 | 5/7 |
| 1.8.0 | Simulate the PR guard alone | 6/6 | 2 | 7/7 |
| 1.8.0 | Only update instances of `dict` | 6/6 | **1** | 6/7 |
| 1.8.0 | Skip every update | 5/6 | **1** | 5/7 |
| 1.9.1 | Published release | 6/6 | 2 | 7/7 |
| 1.9.1 | Bypass the guard | 4/6 | 2 | 5/7 |

The original checks caught **two of three deliberately broken variants**. The dictionary control caught the implementation that skipped every update. The list and string checks caught the bypass, which raised the same two `TypeError` messages as 1.8.0. Adding the `UserDict` control caught the third variant.

Only the two published rows describe unmodified releases. For the other four rows, the [study](../benchmarks/mutations.py) replaces one method in memory for a single process. The PR simulation adds the guard to 1.8.0 and keeps that wheel’s underlying update logic. It does not reconstruct a historical commit. The bypass calls the 1.9.1 update helper directly. Filtering stays unchanged throughout.

These examples were chosen by hand after examining the fix. They show a specific gap in the selected recipe. They cannot estimate how often the planner picks the right test, how well the upstream suite detects defects or whether all mappings work.

## Use the stronger test

In the default #104 investigation, choose **View test → Add UserDict check → Download test**. Run `python3 -B test_jsonpath_mapping.py` in an environment with the version of jsonpath-ng under review. The file uses Python’s `unittest` and the target package. It contains the original six checks and the additional control, with no simulated patches. This optional export leaves the live release evidence and upgrade advice unchanged.

## Reproduce the measurements offline

Use Python 3.11 or later with the two [pinned wheels](runner.md) already available. From the project root, run both commands.

```sh
python3 -B -m benchmarks.mutations --check
python3 -B -m unittest discover -s tests -p test_mutations.py -v
```

The first command runs six isolated interpreters. Each checks the wheel digest and version, then repeats seven checks three times. That gives 126 calls and 42 recorded observations. An unexpected exception, an inconsistent repeat or a timeout stops the study. The [archive](../benchmarks/mutations.json) records the wheel hashes, Python version, expected values and each observation. Replay compares the raw values, including exception wording. The reference run used CPython 3.12.14.

The [tests](../tests/test_mutations.py) also compare both published releases with the regular runner and execute the standalone file against all six variants. To intentionally refresh this archive after a reviewed change, use `python3 -B -m benchmarks.mutations --write`.
