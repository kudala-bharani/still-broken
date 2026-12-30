# Independent validation of expected results

An AI author created these 60 fictional Python issue reports and their reference labels for this evaluation. Each case supplies one target call. The author worked from the task description without consulting the assistant implementation, benchmark material, reference examples or external sources for this assignment. The reports describe invented APIs. No code from a report was executed.

## Reference decisions

A supported answer requires a concrete result that the author of the report wants from the supplied call. An exact value uses a Python literal. An exception uses the simple class name. The set contains 25 values, 5 exceptions and 30 abstentions. A missing oracle is recorded as JSON null. An explicitly intended Python None is a value with the literal string `None`.

Abstain when the report gives only an observation, allows multiple outcomes, offers conflicting requirements or depends on additional setup. A result from a neighboring call, a mutation or a later transformation only establishes that separate behavior.

## Evaluation procedure

The mixed order and IDs were fixed before predictions. Supply only the ID, title, body and call in reports.json. Keep labels.json and the rationales separate until predictions have been recorded and frozen. Check lock.json against the exact UTF-8 file bytes before evaluation.

Compare by ID. Preserve Python value types, nested containers, mapping insertion order and exact string contents after interpreting supported literals. Exception names match exactly. Report correct supported answers, incorrect suggestions, missed supported answers and correct abstentions separately. These deliberately balanced synthetic cases cannot estimate how often real reports provide an actionable expectation.
