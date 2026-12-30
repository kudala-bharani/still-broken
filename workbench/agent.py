"""Evidence-first repository agent. All actions stop at a reviewable plan."""

from __future__ import annotations

import time

from stillbroken.intake import report_text

from .contract import Catalog, call_text, qualified
from .evidence import PRIVATE, report_examples, prose_expected
from .model import Cancelled, ModelError
from .tools import CHOICES, Library, MAX_STEPS, MAX_TOKENS, QUESTIONS, TASK, TOOLS

PLANNER_VERSION = "repo-v1"
MAX_SECONDS = 90


def present(plan, catalog):
    if plan is None:
        return None
    spec = plan["spec"]
    row = catalog.validate(spec)
    return {
        **plan,
        "call": call_text(spec),
        "symbol": {
            "name": qualified(row),
            "signature": row["signature"],
            "path": row["path"],
            "line": row["line"],
            "end": row["end"],
        },
    }


def _literal(candidates):
    if len(candidates) == 1:
        return candidates[0]
    return None


def _reason(candidates, library):
    if not library.ranked["symbols"]:
        return "api"
    if len(candidates) > 1:
        return "context"
    return "input"


def investigate(snapshot, report, *, model=None, cancel=None, progress=None):
    """Build a proposal without executing anything from the project or issue."""
    started = time.monotonic()
    text = report_text(report)
    if PRIVATE.search(text):
        raise ValueError("Remove credentials and private keys before investigating.")
    trace = []
    usage = {
        "calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "model_ms": 0,
        "api_fee_usd": 0,
        "errors": 0,
        "rejections": 0,
        "dropped_expectations": 0,
    }

    def checkpoint(label, position):
        if cancel and cancel():
            raise Cancelled
        if progress:
            progress(label, position, MAX_STEPS + 2)

    checkpoint("Reading the report", 0)
    catalog = Catalog(snapshot)
    examples, parsed = report_examples(text, catalog)
    trace.append(
        {
            "stage": "parse",
            "detail": f"Bound {len(examples)} literal examples to the source."
            if parsed
            else "The bounded parser could not read this report.",
        }
    )
    checkpoint("Finding definitions and tests", 1)
    library = Library(snapshot, text, catalog, candidates=examples)
    hits = library.ranked
    trace.append(
        {
            "stage": "retrieve",
            "detail": f"Ranked {len(hits['symbols'])} definitions and {len(hits['tests'])} nearby tests.",
        }
    )
    literal = _literal(examples)
    choice = literal
    need = None
    route = "literal"
    if literal and literal["expected"] is not None:
        trace.append(
            {"stage": "validate", "detail": "Found a single explicit assertion. No model call needed."}
        )
    elif model is not None and hits["symbols"]:
        route = "model"
        choice = None
        messages = [
            {"role": "system", "content": TOOLS + ("\n" + CHOICES if examples else "")},
            {"role": "user", "content": library.packet(guided=True) + "\n" + TASK},
        ]
        for step in range(MAX_STEPS):
            checkpoint(f"Local model · step {step + 1} of {MAX_STEPS}", step + 2)
            remaining = MAX_SECONDS - (time.monotonic() - started)
            if remaining < 1:
                break
            try:
                usage["calls"] += 1
                completion = model.complete(
                    messages, tokens=MAX_TOKENS, timeout=min(45, remaining), cancel=cancel
                )
            except ModelError as exc:
                usage["errors"] += 1
                trace.append({"stage": "unavailable", "detail": str(exc)})
                break
            usage["input_tokens"] += completion.input_tokens
            usage["output_tokens"] += completion.output_tokens
            usage["model_ms"] += completion.elapsed_ms
            trace.append(
                {
                    "stage": "model",
                    "detail": f"Local step {step + 1} · {completion.output_tokens} output tokens.",
                    "elapsed_ms": completion.elapsed_ms,
                }
            )
            i = len(library.actions)
            finished, feedback = library.step(completion.text)
            trace.extend(library.actions[i:])
            if finished:
                choice = library.plan
                need = library.need
                break
            followup = " One turn left. Submit a probe or ask." if step == MAX_STEPS - 2 else ""
            messages.extend(
                [
                    {"role": "assistant", "content": completion.text},
                    {
                        "role": "user",
                        "content": f"Tool returned: {feedback}.{followup} Next JSON action only.",
                    },
                ]
            )
        else:
            trace.append({"stage": "budget", "detail": "Reached the local step limit."})
        usage.update(rejections=library.rejections, dropped_expectations=library.dropped_expectations)
        if not choice and not need:
            if literal:
                choice = literal
                route = "fallback"
                trace.append(
                    {"stage": "fallback", "detail": "Kept a literal example after the model stopped."}
                )
            else:
                need = "budget"
    elif literal:
        trace.append(
            {"stage": "validate", "detail": "Checked the indexed signature and literal arguments."}
        )
    checkpoint("Preparing the review", MAX_STEPS + 2)
    if not choice:
        need = need or _reason(examples, library)
        if not trace or trace[-1]["stage"] != "abstain":
            trace.append({"stage": "abstain", "detail": QUESTIONS[need]})
    else:
        trace.append({"stage": "review", "detail": "Review the call before running it."})
    if choice and choice["expected"] is None:
        expected, basis = prose_expected(text)
        if expected is not None and len(examples) <= 1:
            choice = dict(choice, expected=expected, basis=basis)
    return {
        "version": PLANNER_VERSION,
        "snapshot": snapshot.digest,
        "route": route,
        "plan": present(choice, catalog),
        "question": QUESTIONS[need] if need else None,
        "reason": need,
        "alternatives": [
            present(item, catalog) for item in examples if not choice or item["spec"] != choice["spec"]
        ][:4],
        "symbols": hits["symbols"][:10],
        "tests": hits["tests"][:5],
        "events": trace,
        "model": getattr(model, "name", None) if usage["calls"] else None,
        "usage": usage,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }
