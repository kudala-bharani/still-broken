"""Bounded follow-up guidance for inconclusive checks, separate from the receipt."""

from __future__ import annotations

from . import contract, import_priority, probe_worker, setup_guidance


def changed_line(result, catalog, compiler):
    """Suggest a slice of a measured string. Never treat a difference as the requirement."""
    if result.get("verdict") != "different" or result["draft"]["kind"] != "observe":
        return None
    values = []
    for name in ("base", "target"):
        side = result.get(name) or {}
        outcome = side.get("outcome") or {}
        value = outcome.get("value")
        if not side.get("stable") or outcome.get("status") != "ok" or type(value) is not str:
            return None
        values.append(value)
    before, after = values
    if before == after or not after or "\n" not in after:
        return None
    # Python indices count code points. Include the ending so a longer line
    # with the same prefix won't pass. Never split a CRLF or test a blank row.
    at = next(
        (i for i, pair in enumerate(zip(before, after)) if pair[0] != pair[1]), min(len(before), len(after))
    )
    start = after.rfind("\n", 0, at) + 1
    end = after.find("\n", at) + 1
    value = after[start:end]
    if (
        not value.strip()
        or value == after
        or before[start:end] == value
        or len(value) > 512
        or "\r" in value.removesuffix("\r\n")
        or len(value.splitlines()) != 1
    ):
        return None
    call = result["draft"]["call"]
    try:
        direct = compiler.parse_call(call, catalog)
        if set(direct) != {"module", "function", "args", "kwargs"}:
            return None
        expression = f"{call}[{start}:{end}]"
        spec = compiler.parse_call(expression, catalog)
        expected = {"status": "ok", "value": value}
        rendered, _, test = compiler.describe(spec, catalog, expected)
        if not test or rendered != expression:
            return None
        return {
            "start": start,
            "end": end,
            "number": 1 + after.count("\n", 0, start),
            "input": {"call": rendered, "kind": "value", "literal": contract.format_outcome(expected)},
        }
    except (ValueError, TypeError, RecursionError, OverflowError, UnicodeError):
        return None


def _views(call, before, after, compiler):
    """Return editor-ready alternatives only. No new operations run here."""
    if len(call) > 8050 or call.startswith(("type(", "len(", "str(")):
        return []
    options = [
        (
            "Return type",
            f"type({call}).__name__",
            "Check the class name without comparing the object’s contents.",
        ),
        ("Text", f"str({call})", "Inspect its text representation. Formatting can hide differences."),
        ("Length", f"len({call})", "Check size only. An object without a length may raise an exception."),
        (
            "Deep copy",
            f"type(copy.deepcopy({call})).__name__",
            "Check the copied type or an exception from copying. This does not compare nested values.",
        ),
    ]
    catalogs = [contract.Catalog(snapshot) for snapshot in (before, after) if snapshot]
    views = []
    for title, expr, detail in options:
        try:
            spec = compiler.parse_call(expr, catalogs[0])
            rendered, _, _ = compiler.describe(spec, catalogs[0])
            if rendered == call or len(rendered) > 8192:
                continue
            for other in catalogs[1:]:
                compiler.describe(spec, other)
            views.append({"label": title, "call": rendered, "detail": detail})
        except (ValueError, TypeError, RecursionError, OverflowError, UnicodeError):
            continue
    return views


def explain(result, project, spec, compiler):
    """An unsuccessful run stays unsuccessful even if a new observation is available."""
    if result["verdict"] != "inconclusive":
        return None
    call, symbol, _ = compiler.describe(spec, contract.Catalog(project.base))
    issues = []
    can_project = False
    for key, snapshot in (("base", project.base), ("target", project.target)):
        if snapshot is None or not result.get(key):
            continue
        side = result[key]
        if side["stable"]:
            test = result.get("test") or {}
            if test.get("replays", {}).get(key, {}).get("result") == "inconclusive":
                issues.append({"side": key, "kind": "replay", "imports": []})
            continue
        attempts = side["attempts"]
        common = {a.get("detail") for a in attempts if a["status"] == "error"}
        imports = []
        if len(common) == 1 and all(a["status"] == "error" for a in attempts):
            detail = next(iter(common))
            if detail == probe_worker.IMPORT:
                kind = "import"
                imports = import_priority.inspect(snapshot, symbol["module"])
            elif detail == probe_worker.UNSUPPORTED:
                can_project = True
                kind = "unsupported"
            elif detail == probe_worker.RUNTIME:
                kind = "runtime"
            elif detail in (
                probe_worker.SYMBOL,
                probe_worker.METHOD,
                probe_worker.ARGUMENTS,
                "The indexed call is unavailable on the comparison.",
            ):
                kind = "signature"
            else:
                kind = "other"
        elif len(attempts) >= 2 and all(a["status"] in ("ok", "exception") for a in attempts):
            kind = "unstable"
        else:
            kind = "other"
        issues.append({"side": key, "kind": kind, "imports": imports})
    alternatives = []
    if can_project and all(row["kind"] == "unsupported" for row in issues):
        alternatives = _views(call, project.base, project.target, compiler)
    if not issues:
        return None
    guidance = {"issues": issues, "views": alternatives}
    if notes := setup_guidance.notes(project, symbol["module"], issues):
        guidance["setup"] = notes
    return guidance
