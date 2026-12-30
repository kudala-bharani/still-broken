# Can a pure-Python dependency unblock the original proposal?

**One of ten blocked proposals returned a repeatable value. Its test passed on both revisions.** The extra dependency therefore gave us an observation and zero new fail-to-pass results. The [original trial](fit-trial-plan.md) and its scores are unchanged.

## A separate setup check

The current planner made 19 first proposals on the 32 reports in group F. Ten proposals hit a package import failure on both attempts against the original code. All ten also had two import failures on the merged code. Three contained a proposed expectation.

I reviewed static imports in the original sources, chose known pure-Python dependencies and [locked one set per project](../benchmarks/followup/wheel-study.lock.json) before inspecting the later sources or outcomes for this diagnostic. The same versions applied to both sides. The release files came from PyPI and matched the SHA-256 digests in its metadata. No packages were installed. The [wheel loader](dependency-wheels.md) accepted five files and rejected six. I left every archive intact and made no substitutions. No generated metadata or new planner suggestions were added.

| First cases | Setup result | Outcome |
| --- | --- | --- |
| F03, F10, F23, F24, F25 | At least one required wheel failed validation | Five proposals stayed blocked |
| F18 | No appropriate dependency identified | One proposal stayed blocked |
| F13, F14, F28 | Added wcwidth 0.9.6 | Three proposals still failed to import on both revisions |
| F19 | Added [mdurl 0.1.2](https://pypi.org/project/mdurl/0.1.2/) | Four identical return values. The exported test passed twice, once per revision |

The four executable proposals used 18 fresh isolated workers on macOS with CPython 3.12.14. Each side ran twice. The one stable proposal with an expectation got two further workers for its generated unittest. Each call, expectation and original checkout was tied to a sealed first proposal and its original measurement. The assisted snapshots have separate digests.

**Interpretation.** A missing dependency can prevent any evidence from appearing. Supplying one can still reveal that the proposed test misses the reported behavior. The workbench suppresses import tracebacks. An unresolved failure cannot tell us which import or project resource is missing. These hand-selected dependencies cannot establish the upstream environment, symptom reproduction or a project fix.

## Audit and replay

The [public record](../benchmarks/followup/wheel-study.json) contains hashes, statuses and counts. Check the frozen dependency set, recorded outcome consistency and all denominators offline.

```sh
python3.12 -EsBS -m benchmarks.followup.wheel_study --check
python3.12 -EsBS -m unittest tests.test_wheel_study
```

A full replay requires the original private F workbench proposals, measurements, prediction and measurement locks in `$RUN/followup/F/trial`, plus the pinned trees under `$RUN/trees` for F13, F14, F19 and F28. The offline bundle omits these inputs and the wheels. Use a fresh local trial workspace for an independent run.

```sh
RUN=.work/flagship
python3.12 -EsBS -m benchmarks.followup.wheel_study --fetch --workspace "$RUN"
python3.12 -EsBS -m benchmarks.followup.wheel_study --prepare --workspace "$RUN"
python3.12 -EsBS -m benchmarks.followup.wheel_study --run --workspace "$RUN"
```

Only `--fetch` authorizes reading missing release metadata from pypi.org and intact wheels from files.pythonhosted.org. It rejects redirects and changed hashes. Skip it with a complete `$RUN/wheel-study/cache`. The preparation step checks the original input seals, wheel eligibility and execution snapshot digests without running a proposal. The last command explicitly approves the macOS worker runs. It writes under `$RUN/wheel-study/first` and refuses to overwrite an earlier run. See the [audit code](../benchmarks/followup/wheel_study.py) for the full procedure.
