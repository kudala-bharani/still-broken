# How Still Broken chooses a test

The planner makes a narrow decision. Given a bug report and a catalog of supported operations, which check would exercise the reported behavior? A maintainer can inspect the decision, correct its inputs or decline to run it. Only the [release runner](runner.md) measures whether a package passed.

This document covers the primary classifier and shared extractor. [Claim check](claim-check.md) adds a measurement contract, stricter input recovery and a model that can flag a mismatch. Run it explicitly with `--mode claim`. [Test search](test-search.md) can also provide a source location when no supported operation fits.

## Try it offline

Run this from a checkout with Python 3.11 or later. Planning uses the standard library. The wheels are only needed to execute the selected test.

```python
from stillbroken.planner import plan
from stillbroken.runner import catalog, preview_checks

text = """Click 8.2.0. Passing --dry-run still prints False.
@click.option('--dry-run', type=click.BOOL, is_flag=True)
This worked on 8.1.8."""
choice = plan(text, catalog(), package="click")

print(choice["status"], choice["probe_id"], choice["reported_version"])
print(choice["params"], choice["parameter_sources"])
if choice["status"] == "ready":
    for check in preview_checks(choice["probe_id"], choice["params"]):
        print(check["label"], check["expected"])
else:
    print(choice["question"] or choice["explanation"])
```

This selects `click-typed-flag`, preserves the explicit boolean type and identifies 8.2.0 as the affected release. An inferred type changes what is being tested. Review that field carefully before interpreting a passing result.

## When to ask for more information

The program can recognize the name of a function and still lack a useful test. Consider three reports about the same function.

| Report | Local decision | Reason |
| --- | --- | --- |
| “pydash sample_size([1, 2, 3], 2) works, but sample_size([3,4], 0) returns one item.” | `ready` | The failing collection has two elements. The requested count is zero. |
| “pydash.sample_size is broken” | `clarify` | The report omits the requested count. The planner asks for it. |
| “pydash.sample_size([]) should be empty when count is omitted.” | `unsupported` | This is a complaint about the omitted-count control. The test targets explicit counts. |

These are development examples. Performance on separate reports is documented in the [evaluation](evaluation.md).

## Model card

| Attribute | Details |
| --- | --- |
| Local model | `pa-tfidf-2`. A supervised multiclass linear classifier with nearest-example retrieval. |
| Intended use | Route English Python bug reports into a bounded set of checks. |
| Training data | [300 original synthetic examples](../stillbroken/planner/_examples.py). The ten supported operations have 18–24 examples each, totaling 196. Two additional classes cover 68 unrelated tasks and 36 reports with missing detail. |
| Data provenance | The examples were written from the reviewed operations and their known failure patterns. They include synthetic error descriptions, paraphrases and illustrative API calls. They contain no issue IDs, release numbers or fix labels. The model never fits on imported issues or evaluation files. |
| Fit | Seven shuffled training passes using a fixed seed of 7433. The model fits once on first local use and is cached in process memory. No downloads or persisted user examples. |
| Alternatives | A transparent keyword baseline, an optional device router, or an explicitly configured chat-completions endpoint. All routes share parameter extraction and validation. |
| Limits | English, a small fixed catalog, and at most 32,000 input characters. The device route has additional limits. Unseen terminology, combined issues and code that depends on environment state can lead to a wrong choice or an abstention. |

### What changed in version 2

The first model used 212 synthetic examples and a single class for unrelated reports. Aggregate feedback from the first evaluation highlighted three problems. It asked for detail on unrelated tasks, missed some reports that needed clarification and sometimes used the input from a working comparison. Version 2 adds a separate class for incomplete reports, more examples of neighboring operations and checks for mismatches between a reported failure and the test’s controls. Development used newly written examples. A separate holdout was reserved before evaluating the revised code.

The [comparison parser](../stillbroken/planner/_focus.py) recognizes working clauses and headings such as “Working” and “Failure.” It keeps the failing example and shared context for local ranking and parameter extraction. On some reports it may remove a shared declaration or mistake a comparison for the symptom. Inspect the original text when those details are split across sentences. The scope checks and extraction changes apply to all routes, including the keyword baseline. Comparisons across versions therefore measure changes to the whole planner.

### How the local score works

1. The [ranker](../stillbroken/planner/_ranker.py) normalizes Unicode and common inflections, splits identifiers and removes URLs, issue numbers and full version strings. It represents a report using individual terms, adjacent pairs and character trigrams. TF-IDF weights downplay common terms. Repeating a term beyond five occurrences adds no weight.
2. The classifier learns a weight vector for each class. When the correct class does not lead its strongest rival by a unit margin, training moves the two weight vectors in opposite directions. The step is capped at one. This implements a multiclass variant of [Crammer et al., Online Passive-Aggressive Algorithms](https://www.jmlr.org/papers/v7/crammer06a.html).
3. For each class, the raw score combines 55% of the positive classifier response and 45% of the cosine similarity to the closest training example. Short fragments with little recognized vocabulary receive less weight.
4. After separating explicit working examples, the model scores the remaining text and up to 32 high-information passages. When the strongest passage scores higher than that text as a whole, it contributes 60% of that class’s score. This keeps an important declaration visible in long logs.
5. The local planner abstains when either additional class wins or raw support falls below 0.28. A plausible rival with at least 0.28 support and a score gap below 0.10 can trigger clarification. A rival at 0.48 or above can also trigger it. These are development heuristics. [Scope checks](../stillbroken/planner/_policy.py) block incompatible contexts such as a different Click flag type and help distinguish missing details from unsupported behavior.

The `confidence` field represents **match strength**. For local predictions the displayed value is `1 - exp(-1.8 × raw_score)`. A value of 0.8 has no calibrated statistical interpretation. For an external model choice the score is the local ranker’s support for the chosen operation. Rules use 1 for a signature hit. Avoid comparing these values across modes. Use measured outcomes from the [evaluation](evaluation.md) instead.

### Why separate the choice from the inputs?

The model chooses an operation. [The extractor](../stillbroken/planner/_extract.py) reads bounded literal inputs such as the option name, list length and requested sample count directly from the report. It treats text as data. No pasted script is imported, evaluated or run. The runner validates the final object against its own catalog before a ready plan can be returned.

Each route returns a JSON-compatible object.

| Field | Meaning |
| --- | --- |
| `status` | `ready` means there is a proposal to review. `clarify` asks for a missing condition. `unsupported` means no suitable check is available. |
| `probe_id`, `package`, `params` | A catalog key, package context and validated inputs. Both abstention states have a null probe ID and empty parameters. |
| `evidence`, `parameter_sources` | Verbatim input snippets that contributed to routing and extraction. They let reviewers compare the original report with the proposed test. An exact quote alone cannot prove the proposal is correct. |
| `defaults_used` | Parameters filled from the template. A derived input can also have a source, such as an index chosen one position before the start of a specified list. |
| `reported_version`, `reported_version_source` | A full stable version and its source, or null. The [version parser](../stillbroken/planner/_versions.py) considers explicit package labels and failure language. It skips recognizable runtime versions, comparison constraints and unclear ties. |
| `alternatives`, `signals` | Other plausible checks and compact diagnostic values for review. |
| `engine`, `mode`, `model`, `duration_ms`, `usage` | Planner identity, elapsed wall time and provider token counts if returned. Unknown token counts stay null. |
| `error_code` | Present for provider configuration, transport or validation failures. These failures are distinct from a valid decision to abstain. |

Report intake can append context under a line such as `Linked report #765`. Linked examples can supply the missing declaration. Only the primary report supplies the affected release. The planner itself never follows URLs.

The templates normalize examples so different releases receive identical test inputs. For example, the optional-value probe preserves integer versus string behavior using a fixed representative value. It does not reconstruct an arbitrary command. JSONPath tests can cover both methods and both collection types in combination. Review the preview when a report mentions only some combinations.

## Optional model routing

The default route needs no credentials. To test a compatible local server, configure the following environment variables before starting Still Broken. Replace the model name with the name actually served by your endpoint.

```sh
export STILLBROKEN_LLM_BASE_URL=http://127.0.0.1:11434/v1
export STILLBROKEN_LLM_MODEL=your-local-model
export STILLBROKEN_LLM_FORMAT=json_object
export STILLBROKEN_LLM_TIMEOUT=45
```

The configured mode sends the full report, any supplied linked context and descriptions of the available checks to `BASE_URL/chat/completions`. The product requires explicit consent for this mode. Direct Python callers opt in by choosing `plan(..., mode="llm")`. Remove private material before sending it to another service.

- Non-loopback endpoints require HTTPS. Set `STILLBROKEN_LLM_API_KEY` in the server environment if the provider needs a bearer token. Keep credentials out of the URL and frontend. Requests ignore ambient proxy settings and reject redirects.
- Available formats are `json_object` by default, `json_schema` for strict schema support, and `prompt` for endpoints that rely on instructions alone. All three enforce the same response checks locally. The timeout accepts 1–300 seconds and applies to socket operations.
- The [adapter](../stillbroken/planner/_provider.py) expects a single JSON object in the assistant response with exactly `probe_id` and `evidence`. A ready choice requires an available ID and a 3–220 character source quote. The adapter can restore original whitespace. A model can also respond with `clarify` or `unsupported`. Extra fields, invalid IDs, invented excerpts and incomplete messages leave no plan to run.
- An independent on-device model can use `plan_from_choice(..., decision="ready", probe_id=..., evidence=...)` to apply the same grounding and input checks without opening an HTTP connection.

## Development checks and extension

```sh
python3 -m unittest discover -s tests -p 'test_planner*.py'
```

The [local tests](../tests/test_planner.py) exercise each operation, parameter constraints, conflicting releases, ambiguity and source grounding. They include working comparisons for all ten operations. The [provider tests](../tests/test_planner_provider.py) use a mock transport and no personal credentials. They establish the adapter contract. Provider-specific quality needs a separate real-model evaluation.

To add a check, define its bounded runner and controls first. Add synthetic examples and near misses, an inspectable baseline rule, a scope check and a parameter extractor. Reserve new test reports for evaluation before reviewing their labels. Report failures and the fraction of cases the system skips alongside successful routes.
