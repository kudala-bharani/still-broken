# Offline framework comparisons

These controls ask a narrow question. Given the same local model, issue packet, validated tools and turn budget, how often does each framework produce a usable proposal or ask for missing information?

The results apply to **Aider AskCoder with shared tools** and **mini-SWE-agent DefaultAgent with shared tools**. Their normal coding environments permit additional actions. This comparison measures proposal selection and covers neither code repair nor full CLI performance.

| Control | Framework behavior retained | Adaptation |
| --- | --- | --- |
| Aider 0.86.2 | `Coder.create(edit_format="ask")`, native AskCoder system prompt, no-file acknowledgment, language reminder, message formatting, nonstreaming `send` and assistant history | The common tool protocol is the model's system prompt prefix. A local `Model` supplies metadata, delegates `send_completion` to the parent and returns actual MLX usage. An outer loop sends each reply to the shared tool validator. |
| mini-SWE-agent 3.1.0 | Stock `DefaultAgent.run`, step accounting, full-history context, message flow and terminal state | The model and environment implement the framework protocols over local pipes. Each assistant reply is one candidate action. Feedback becomes the next user message. The common system prompt replaces shell-oriented instructions. |

Aider's CLI, command parsing, URL and file discovery, repository map, Git, shell, editor, linting, automatic tests, commits, updates and analytics stay disabled or outside the invoked code path. The adapter calls AskCoder's prompt, send and history methods directly. It never enters CLI post-processing. Aider's provider tokenizer is unavailable here. The shared inference worker checks the real context limit and returns token counts. Native prompt overhead therefore counts toward the budget.

Mini's two Jinja templates are fixed strings. The issue and source packet enter as ordinary values, so template syntax inside a report stays literal. The only environment action returns the assistant's raw answer to the parent for validation. No shell environment is instantiated.

## Boundaries and accounting

The parent owns the existing `LocalModel` instance and `Library`. One fresh child process per comparison receives a bounded JSON-lines channel. Only system, assistant and user text crosses the model interface. The parent checks the framework version, message shape, turn count and remaining deadline. It accepts exactly one tool request per completion and requires byte-for-byte agreement with that completion before calling `library.step(raw_text)`. Tool rejections, searches and reads return feedback for the next turn. A validated proposal or an explicit request for missing information ends the run. The adapter never executes a proposal.

The bridge requires macOS Seatbelt, a trusted virtual environment based on the same Python interpreter as the parent and the pinned framework version. It starts Python with `-IBS`, adds the virtual environment's packages only after confinement, and uses an empty private home with allowlisted environment variables. It checks that outside file reads, device writes and socket binds fail before accepting the issue packet. Process creation and networking are denied. Failure to establish isolation leaves the arm unavailable. A nested host sandbox can prevent Seatbelt initialization.

Accounting includes completed model calls, input and output token counts, cumulative model milliseconds, runtime errors and a terminal status. The adapter saves no prompts, raw model replies, agent trajectories or provider credentials. The caller retains the library's validated plan, request for clarification and operational trace.

| Status | Interpretation |
| --- | --- |
| `ok` | A proposal or explicit abstention reached a terminal tool. This status alone says nothing about correctness. |
| `step_limit` | All available turns were used without a terminal action. Invalid tool requests remain visible through `Library.rejections`. |
| `timeout` | The shared deadline elapsed. |
| `unavailable` | Runtime, package pin or isolation requirements were unmet. |
| `model_error`, `agent_error`, `protocol_error` | Inference, framework or bridge validation failed. Keep these failures visible in the denominator. |

## Reproduce the integration checks

The tested setup uses CPython 3.12 on macOS with separate trusted environments. Keep the interpreter symlink paths intact when calling `compare`. The adapter verifies exact top-level framework versions. Transitive dependencies depend on the installed environments.

| Runtime path relative to the project | Package |
| --- | --- |
| `.work/flagship/agents/aider-chat/bin/python` | `aider-chat==0.86.2` |
| `.work/flagship/agents/mini-swe-agent/bin/python` | `mini-swe-agent==3.1.0` |

With those environments installed, run the following from the project root using their base interpreter.

~~~sh
STILLBROKEN_TEST_AGENTS=1 python3.12 -EsBS -m unittest discover -s tests -p 'test_repo_adapters.py' -v
~~~

The opt-in suite uses both installed frameworks, an invented Python repository, the real shared tool validator and a scripted model. It checks prompt history, rejection of shell-like text, search, source reads, literal probes, abstention, step limits, timeouts and transport errors. It requires neither a GPU nor any real issue data. Without the environment variable, the framework-independent contract tests run and the optional integration cases are reported as skipped.
