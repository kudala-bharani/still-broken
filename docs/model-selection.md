# Choosing the local planner

A small, reviewable operation has a different quality target from a completed patch. The model needs to find the right API, preserve the reporter’s inputs and ask for help when a decisive detail is missing. A quick refusal is useful for a vague report. It is a missed opportunity when the input was already there.

## Development experiment

I used [20 invented reports](../benchmarks/repository/development.py) over two tiny Python projects for prompt development. Thirteen specify an operation, seven should elicit a question. An operation earns credit here if it targets the keyed function or method and produces the keyed observation when checked in the worker. The development score does not check whether a predicted expectation is correct.

| Configuration | Matched operation and output / 13 | Appropriate stops / 7 | Input / generated tokens | Elapsed |
| --- | ---: | ---: | ---: | ---: |
| Literal parser only | 1 | 7 | 0 / 0 | 0.34 s |
| Qwen3 4B, early instructions | 5 | 7 | 13,340 / 298 | 13.96 s |
| Qwen3.5 9B, revised instructions | 11 | 7 | 16,166 / 871 | 50.08 s |
| Qwen3 4B, revised instructions | 13 | 7 | 19,571 / 978 | 30.27 s |

The selected 4-bit 4B model covered the examples with a smaller footprint and a shorter total run than the 9B alternative in this trial. The larger comparison used non-thinking mode. Each time is one local run with model startup, planning and checks where applicable. These examples influenced the instructions and the choice of model. They cannot estimate accuracy on GitHub. The [independent issue comparison](repository-results.md) is the test of that decision.

## What the model controls

The [published prompt and tools](../workbench/tools.py) allow searching ranked symbols and tests, reading short source windows, picking an extracted example, suggesting a structured call or asking a question. An answer is parsed strictly. The host binds the proposed arguments to a local definition and checks evidence for inputs and any desired outcome. A supported explicit assertion can bypass inference. A supported input with an unclear desired result can remain observation-only. These controls reduce error risk, but matching text can still have the wrong meaning.

The [model pin](../workbench/model.lock.json) and [runtime lock](../workbench/mlx.lock.txt) are part of the prediction lock. After [local setup](repository-lab.md#optional-model-installation), rerun the selected configuration on an Apple silicon Mac using the commands below. Development totals can vary with the runtime. The initial and exploratory model runs are design notes.

~~~sh
python3.12 -EsBS -m benchmarks.repository.development --literal
python3.12 -EsBS -m benchmarks.repository.development
~~~

Monitor model calls, context, generated tokens, rejected tool requests, execution latency and failures in **Activity**. The model does not call a hosted provider. Zero API fees exclude hardware, power and developer effort.
