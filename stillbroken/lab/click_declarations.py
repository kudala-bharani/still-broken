"""Declaration-only observations with no assumed command-line input."""

from __future__ import annotations

import ast
import re

from .click_syntax import literal, name, require


def _case(spec, proof, summary, limit):
    return {"spec": spec, "evidence": list(dict.fromkeys(proof)), "summary": summary, "limit": limit}


def _name_case(text, param, fn, proof):
    # Binding errors must refer to the shown callback and to a spelling
    # derived from this particular declaration, not a dependency keyword.
    keys = {s.lstrip("-+/").lower().replace("-", "_") for s in param["decls"] if type(s) is str}
    spec = {"action": "parameter", "operation": "name", "param": param}
    for message in re.finditer(
        r"\b([a-zA-Z][\w]*)\(\) got an unexpected keyword argument ['\"]([\w]+)['\"]", text
    ):
        if message[1] != fn.name or message[2] not in keys:
            continue
        if (
            len(fn.args.args) != 1
            or fn.args.kwarg
            or fn.args.vararg
            or fn.args.posonlyargs
            or fn.args.kwonlyargs
        ):
            continue
        expected = fn.args.args[0].arg
        if expected == message[2]:
            continue
        return _case(
            {**spec, "callback_key": expected},
            [*proof, message[0]],
            "Check the keyword Click derives for " + param["decls"][0],
            "Compares the parameter name with the callback argument. It does not execute or bind the application function.",
        )
    # A displayed one-entry kwargs dict can give direct evidence of
    # conflicting alias choices even when there is no launch transcript.
    if not fn.args.kwarg or len(keys) < 2 or not re.search(r"(?i)\bname\b", text.partition("\n")[0]):
        return None
    shown = {
        m[1]: m[0]
        for m in re.finditer(r"(?m)^\{['\"]([a-zA-Z][\w]{0,62})['\"]:\s*None\}[ \t]*\r?$", text)
        if m[1] in keys
    }
    if len(shown) != 2:
        return None
    return _case(
        spec,
        [*proof, *shown.values()],
        "Check the destination selected from the aliases",
        "Reads the name from the declared option. Does not rely on any particular command-line arguments.",
    )


def _default_case(text, command, param, proof):
    attrs = param["attrs"]
    if "default" not in text.lower() or (not attrs.get("multiple") and "default" not in attrs):
        return None
    location = re.search(
        r"(?m)^\s{0,16}[^\n]{0,120}\b(?:in get_default|self\.get_default\(ctx\))[^\n]{0,70}", text
    )
    error = re.search(r"(?m)^(?:TypeError|ValueError|BadParameter): [^\n]{1,180}", text)
    spec = {"action": "parameter", "param": param, "command_name": command["name"]}
    if location and error and "default" in attrs:
        return _case(
            {**spec, "operation": "default"},
            [*proof, location[0].strip(), error[0].strip()],
            "Read the declared default for " + param["decls"][0],
            "Constructs the parameter and calls get_default in a fresh context. No argv or application callback is assumed.",
        )
    diagnostic = re.search(r"(?m)^Error: Invalid value for ['\"](-[\w.-]+)['\"]: [^\r\n]{1,180}", text)
    if diagnostic and diagnostic[1] in param["decls"] and attrs.get("multiple") and attrs.get("is_flag"):
        return _case(
            {**spec, "operation": "process_default"},
            [*proof, diagnostic[0]],
            "Check conversion of the flag default",
            "Calls get_default and process_value directly on the declared flag. No arguments or application callbacks are used.",
        )
    return None


def _main_case(text, snippet, symbol, command, proof):
    if "returns" not in command or not re.search(
        r"(?i)\b(?:never (?:gets? )?(?:executed?|printed|reached|called|runs?)|"
        r"(?:not|doesn.t|didn.t) (?:executed?|printed?|reached?|runs?)|standalone_mode|returns? (?:none|nothing))\b",
        text,
    ):
        return None
    for block in snippet.entry_blocks():
        for stmt, following in zip(block, block[1:]):
            if (
                not isinstance(stmt, ast.Assign)
                or len(stmt.targets) != 1
                or not isinstance(stmt.targets[0], ast.Name)
            ):
                continue
            call = stmt.value
            if (
                not isinstance(call, ast.Call)
                or name(call.func) not in (symbol, symbol + ".main")
                or call.args
            ):
                continue
            if not (
                isinstance(following, ast.Expr)
                and isinstance(following.value, ast.Call)
                and name(following.value.func) == "print"
                and any(name(a) == stmt.targets[0].id for a in following.value.args)
            ):
                continue
            spec = {"action": "main", "command": command}
            if call.keywords:
                if len(call.keywords) != 1 or call.keywords[0].arg != "standalone_mode":
                    continue
                spec["standalone_mode"] = literal(call.keywords[0].value)
            return _case(
                spec,
                [*proof, snippet.lines_for(stmt, following)],
                "Check whether the command returns to the caller",
                "Tests the standalone call with the declared defaults and empty argv. The callback returns the named value. The following print is not executed.",
            )
    return None


def _group_return(text, snippet, symbol, command, proof, fn, displays):
    """A standalone group invocation with a shown empty shell call."""
    if not re.search(r"(?i)\breturn[_ ]value\b", text) or not command["attrs"].get(
        "invoke_without_command"
    ):
        return
    if not isinstance(fn.body[-1], ast.Return) or not isinstance(fn.body[-1].value, ast.Constant):
        return
    scripts = [d for d in displays if d.script]
    if len(scripts) != 1 or scripts[0].args or "env" in scripts[0].options:
        return
    for block in snippet.entry_blocks():
        for stmt in block:
            if not (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and name(stmt.value.func) == "print"
                and len(stmt.value.args) == 1
            ):
                continue
            call = stmt.value.args[0]
            if not (
                isinstance(call, ast.Call)
                and name(call.func) in (symbol, symbol + ".main")
                and len(call.args) == 1
                and len(call.keywords) == 1
                and call.keywords[0].arg == "standalone_mode"
                and literal(call.keywords[0].value) is False
            ):
                continue
            argv = call.args[0]
            require(
                isinstance(argv, ast.Subscript)
                and name(argv.value) == "sys.argv"
                and isinstance(argv.slice, ast.Slice)
                and argv.slice.upper is None
                and argv.slice.step is None
                and literal(argv.slice.lower) == 1
            )
            spec = {
                "action": "main",
                "command": command,
                "standalone_mode": False,
                "prog_name": scripts[0].label,
                "callback_result": literal(fn.body[-1].value),
            }
            yield _case(
                spec,
                [*proof, snippet.lines_for(fn.body[-1]), snippet.lines_for(stmt), scripts[0].proof],
                "Check whether the group returns its callback value",
                "Uses the displayed empty command line and the literal callback result. The application and its print statements do not run.",
            )


def command_claims(text, snippet, symbol, command, proof, displays):
    """Only offer an isolated parameter where its identity is unambiguous."""
    functions = [f for f in snippet.tree.body if isinstance(f, ast.FunctionDef) and f.name == symbol]
    if len(functions) != 1:
        return
    if "commands" in command:
        yield from _group_return(text, snippet, symbol, command, proof, functions[0], displays)
        return
    claim = _main_case(text, snippet, symbol, command, proof)
    if claim:
        yield claim
    if len(command["params"]) != 1:
        return
    param = command["params"][0]
    claim = _name_case(text, param, functions[0], proof) or _default_case(text, command, param, proof)
    if claim:
        yield claim


def explicit_defaults(snippet):
    """Recognize the fully literal Parameter -> Context -> get_default idiom."""
    saved = {}
    for stmt in snippet.tree.body:
        if (
            not isinstance(stmt, ast.Assign)
            or len(stmt.targets) != 1
            or not isinstance(stmt.targets[0], ast.Name)
        ):
            continue
        key = stmt.targets[0].id
        if key in saved:
            saved[key] = None
        else:
            saved[key] = stmt
    for stmt in snippet.tree.body:
        if not isinstance(stmt, (ast.Assign, ast.Expr)):
            continue
        call = stmt.value
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "get_default"
            and len(call.args) == 1
            and not call.keywords
        ):
            continue
        param = saved.get(name(call.func.value))
        context = saved.get(name(call.args[0]))
        if not param or not context or max(param.end_lineno, context.end_lineno) >= stmt.lineno:
            continue
        ctx = context.value
        if not (
            isinstance(ctx, ast.Call)
            and snippet.click_name(ctx.func) == "Context"
            and len(ctx.args) == 1
            and not ctx.keywords
        ):
            continue
        cmd = ctx.args[0]
        if not (
            isinstance(cmd, ast.Call)
            and snippet.click_name(cmd.func) == "Command"
            and len(cmd.args) == 1
            and not cmd.keywords
        ):
            continue
        # No parameter or context mutation between assignment and lookup.
        allowed = {param, context, stmt}
        for other in snippet.tree.body:
            if other in allowed or not min(param.lineno, context.lineno) <= other.lineno < stmt.lineno:
                continue
            require(
                isinstance(other, ast.Expr)
                and isinstance(other.value, ast.Call)
                and name(other.value.func) == "print"
                and not other.value.keywords
                and all(name(a) == name(call.func.value) + ".type" for a in other.value.args)
            )
        option = snippet.parameter(param.value, constructor=True)
        require("default" in option["attrs"])
        spec = {
            "action": "parameter",
            "operation": "default",
            "param": option,
            "command_name": literal(cmd.args[0]),
        }
        yield _case(
            spec,
            [
                *snippet.constants_for(param),
                snippet.lines_for(param),
                snippet.lines_for(context),
                snippet.lines_for(stmt),
            ],
            "Read the parameter type and declared default",
            "Constructs only the shown parameter and its Click context. No user code is called.",
        )
