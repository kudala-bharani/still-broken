"""Current local planner. The original two planners remain frozen for replication."""

from __future__ import annotations

import re
import time

from stillbroken.intake import report_text

from . import agent, bindings, bound_exports, contract, evidence, guide, predicates, targets, tools
from .model import Cancelled, ModelError

PLANNER_VERSION = "repo-v3"
MAX_CHOICES = guide.MAX_CHOICES


def _operation(catalog, row):
    spec = row["spec"]
    if "expression" in spec:
        return ("expression", spec["expression"])
    return catalog.operation(spec), spec.get("observe")


def _mentioned_without_input(text, spec):
    """An API name followed by () in prose can refer to a later, parameterized example."""
    if (
        "expression" in spec
        or spec.get("method")
        or spec.get("args")
        or spec.get("kwargs")
        or "```" not in text
        and "~~~" not in text
    ):
        return False
    name = re.escape(spec["function"])
    return bool(re.search(r"(?m)^[^`\n]{0,130}\b" + name + r"\s*\(\s*[^)\s]", text))


def candidates(text, catalog, cancel=None, *, source=None):
    source = source or bindings.inspect(text)
    if not source.typed.strip():
        return [], False
    primary, parsed = guide.candidates(source.typed, catalog, cancel)
    extra = predicates.examples(source.quoted, catalog)
    distinct = {}
    conflicts = set()
    for row in [*primary, *extra, *bound_exports.examples(source.typed, catalog)]:
        if cancel and cancel():
            raise Cancelled
        if _mentioned_without_input(text, row["spec"]) and not row["expected"]:
            continue
        key = _operation(catalog, row)
        previous = distinct.get(key)
        if previous:
            if (
                previous["expected"]
                and row["expected"]
                and not contract.matches(previous["expected"], row["expected"])
            ):
                conflicts.add(key)
            if (not row["expected"] or previous["expected"]) and not row.get("failing"):
                continue
        distinct[key] = row
    pool = [row for key, row in distinct.items() if key not in conflicts]
    # A direct, observable assertion subsumes an earlier assignment of the same call.
    complete = [guide._name(row["spec"]) for row in pool if row["expected"]]
    pool = [
        row
        for row in pool
        if row["expected"] or not any(guide._name(row["spec"]) in full for full in complete)
    ]
    pool = targets.enrich(source.quoted, pool, catalog)
    pool.sort(key=lambda r: (not r["assertion"], r["expected"] is None, bool(r.get("assigned")), r["line"]))
    return pool[:MAX_CHOICES], parsed


def present(candidate, catalog):
    if not candidate:
        return None
    fields = {k: candidate[k] for k in ("spec", "expected", "origin", "evidence", "line", "basis")}
    if candidate.get("mapping"):
        fields["mapping"] = candidate["mapping"]
    call, symbol, _ = predicates.describe(fields["spec"], catalog, fields["expected"])
    return {
        **fields,
        "call": call,
        "symbol": {
            **{k: symbol[k] for k in ("signature", "path", "line", "end")},
            "name": contract.qualified(symbol),
        },
    }


class Library(guide.Library):
    """Model-selected operations still have to pass the host's evidence checks."""

    def __init__(self, snapshot, text, catalog, choices, *, source=None):
        self.source = source or bindings.inspect(text)
        super().__init__(snapshot, self.source.typed, catalog, choices)

    def _step(self, request):
        if request.get("tool") == "probe" and isinstance(request.get("call"), str):
            call = request["call"]
            if call not in self.by_call:
                try:
                    spec = predicates.parse_call(call, self.catalog)
                except ValueError:
                    pass
                else:
                    if _mentioned_without_input(self.text, spec):
                        raise ValueError(
                            "An empty call omits the report's arguments. Ask for a concrete input."
                        )
                    if guide._name(spec) in self.by_call:
                        tools._keyset(request, {"tool", "call"}, {"line", "want", "raises"})
                        if "want" in request or "raises" in request:
                            self.dropped_expectations += 1
                        return self._choose(self.by_call[guide._name(spec)] + 1)
                if self.source.blocked:
                    raise ValueError(
                        "Setup changes a report input. Choose a validated example or request a self-contained call."
                    )
        return super()._step(request)


def _choose(model, library, started, tick, usage, events, cancel):
    system, prompt = library.prompt()
    history = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    failed = 0
    for i in range(tools.MAX_STEPS):
        tick(f"Local model · step {i + 1} of {tools.MAX_STEPS}", i + 2)
        remaining = agent.MAX_SECONDS - (time.monotonic() - started)
        if remaining < 1:
            break
        usage["calls"] += 1
        try:
            answer = model.complete(
                history, tokens=tools.MAX_TOKENS, timeout=min(remaining, 45), cancel=cancel
            )
        except ModelError as exc:
            usage["errors"] += 1
            events.append({"stage": "unavailable", "detail": str(exc)})
            return None
        usage["input_tokens"] += answer.input_tokens
        usage["output_tokens"] += answer.output_tokens
        usage["model_ms"] += answer.elapsed_ms
        events.append(
            {
                "stage": "model",
                "detail": f"Local step {i + 1} · {answer.output_tokens} output tokens.",
                "elapsed_ms": answer.elapsed_ms,
            }
        )
        count, rejections = len(library.actions), library.rejections
        done, message = library.step(answer.text)
        events.extend(library.actions[count:])
        if done:
            return library.plan
        failed = failed + 1 if library.rejections > rejections else 0
        if failed >= 2:
            events.append({"stage": "guard", "detail": "Stopped after two consecutive invalid attempts."})
            break
        reminder = (
            guide.SELECT
            if library.options
            else (
                'If the input needs unavailable setup, respond with {"tool":"ask","need":"context"}. '
                "Use only literal arguments present in the report."
            )
        )
        history.extend(
            [
                {"role": "assistant", "content": answer.text},
                {"role": "user", "content": f"Tool result: {message}. {reminder} JSON only."},
            ]
        )
    return None


def investigate(snapshot, report, *, model=None, cancel=None, progress=None):
    """Bind evidence before proposing. No access to later source or worker results."""
    started = time.monotonic()
    text = report_text(report)
    if evidence.PRIVATE.search(text):
        raise ValueError("Remove credentials and private keys before investigating.")
    events = []
    usage = dict.fromkeys(
        (
            "calls",
            "input_tokens",
            "output_tokens",
            "model_ms",
            "api_fee_usd",
            "errors",
            "rejections",
            "dropped_expectations",
        ),
        0,
    )

    def tick(label, position):
        if cancel and cancel():
            raise Cancelled
        if progress:
            progress(label, position, tools.MAX_STEPS + 2)

    tick("Reading examples and assertions", 0)
    catalog = contract.Catalog(snapshot)
    source = bindings.inspect(text)
    options, parsed = candidates(text, catalog, cancel, source=source)
    if source.blocked:
        events.append(
            {
                "stage": "guard",
                "detail": "Skipped report lines with ambiguous name bindings or unsupported setup.",
            }
        )
    events.append(
        {
            "stage": "parse",
            "detail": f"Bound {len(options)} examples to the source."
            if parsed
            else "Some report syntax could not be read.",
        }
    )
    tick("Finding definitions and tests", 1)
    library = Library(snapshot, text, catalog, options, source=source)
    hits = library.ranked
    events.append(
        {
            "stage": "retrieve",
            "detail": f"Ranked {len(hits['symbols'])} definitions and {len(hits['tests'])} nearby tests.",
        }
    )
    supported = [r for r in options if r["expected"]]
    sole = options[0] if len(options) == 1 else None
    fallback = sole or (supported[0] if len(supported) == 1 else None)
    route = "literal"
    choice = None
    reason = None
    marked = [row for row in supported if row["assertion"] and row.get("failing")]
    if sole and sole["assertion"] or len(marked) == 1:
        choice = marked[0] if marked else sole
        detail = (
            "The reporter marked this assertion as failing."
            if marked
            else "A single bound assertion supplies the input and expectation."
        )
        events.append({"stage": "validate", "detail": detail})
    elif model is not None and (hits["symbols"] or options):
        route = "model"
        choice = _choose(model, library, started, tick, usage, events, cancel)
        usage.update(rejections=library.rejections, dropped_expectations=library.dropped_expectations)
        if not choice and not library.need and fallback:
            choice = fallback
            route = "fallback"
            events.append(
                {
                    "stage": "fallback",
                    "detail": "Retained the only example or the only one with a stated result.",
                }
            )
        elif not choice:
            reason = library.need or (
                "budget"
                if usage["calls"] >= tools.MAX_STEPS
                else "context"
                if len(options) > 1
                else "input"
            )
    else:
        choice = fallback
    tick("Preparing the review", tools.MAX_STEPS + 2)
    question = None
    if choice:
        if "expression" in choice["spec"]:
            events.append(
                {
                    "stage": "compose",
                    "detail": "Verified the inputs and separated setup from the final observation.",
                }
            )
        if choice.get("mapping"):
            events.append({"stage": "mapping", "detail": choice["mapping"]})
        message = (
            "Review the expected result against the quoted report."
            if choice["expected"]
            else "The expected result is open. This check observes behavior."
        )
        events.extend(
            [
                {"stage": "evidence", "detail": message},
                {"stage": "review", "detail": "Review the call before running it."},
            ]
        )
    else:
        reason = reason or ("context" if len(options) > 1 else "api" if not hits["symbols"] else "input")
        question = guide._question(reason, library, options)
        if events[-1]["stage"] == "abstain":
            events.pop()
        events.append({"stage": "abstain", "detail": question})
    alternatives = [row for row in options if not choice or row["spec"] != choice["spec"]]
    result = {
        "version": PLANNER_VERSION,
        "snapshot": snapshot.digest,
        "route": route,
        "plan": present(choice, catalog),
        "reason": reason,
        "question": question,
        "alternatives": [present(row, catalog) for row in alternatives[:4]],
        "symbols": hits["symbols"][:10],
        "tests": hits["tests"][:5],
        "events": events,
        "model": getattr(model, "name", None) if usage["calls"] else None,
        "usage": usage,
    }
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return result
