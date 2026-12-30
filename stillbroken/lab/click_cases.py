"""Ground safe Click measurements in literal calls, declarations and argv."""

from __future__ import annotations

import ast
import json
import re
import shlex

from .click_declarations import command_claims, explicit_defaults
from .click_display import displays as read_displays, matches, prompt_answers
from . import (
    click_api,
    click_contracts,
    click_fixture,
    click_public,
    click_schema,
    click_incremental,
    click_introspection,
    click_observations,
)
from .click_schema import control
from .click_rank import feature_only, prioritize
from .click_fragments import (
    described_argv,
    option_witnesses,
    displayed_help,
    fragments,
    plain_blocks,
    shown_commands,
    prompt_transcript,
    usage_fragments,
)
from .click_syntax import Snippet, parse as _parse

__all__ = ["control", "infer", "measure", "validate"]

_FENCE = re.compile(r"^[ \t]*(\x60{3,}|~{3,})([^ \t\r\n]*)")
_INLINE = re.compile(r"(?<!\x60)\x60([^\n\r\x60]{1,384})\x60(?!\x60)")
_TWICE = re.compile(r"(?i)\b(?:twice|a second time|called two times|double conversion)\b")
_CLI_LIMIT = "Captures parsed values and Click output. Application callbacks and formatting are omitted."
_ECHO_LIMIT = "Only the literal Click echo lines run in the capture callback. No application code runs."


def _adapter(spec):
    action = spec.get("action") if type(spec) is dict else None
    if action == "api":
        return click_api
    if action == "contract":
        return click_fixture
    if action == "public_api":
        return click_public
    if action == "observation":
        return click_observations
    if action == "declaration":
        return click_introspection
    return click_schema


def validate(spec: dict) -> None:
    _adapter(spec).validate(spec)


def measure(spec: dict):
    return _adapter(spec).measure(spec)


def _blocks(text):
    fence, block = "", []
    for line in text.splitlines(keepends=True):
        match = _FENCE.match(line)
        if not fence and match:
            fence = match[1]
            block = []
        elif fence and line.strip() == fence:
            yield "".join(block)
            fence = ""
        elif fence:
            block.append(line)


def _snippets(text):
    blocks = list(_blocks(text))
    standalone = _parse(text) if not blocks else None
    if standalone is None:
        blocks.extend(plain_blocks(text))
    for code in (blocks or [text])[:24]:
        if "click" in code or "CliRunner" in code:
            snippet = standalone if standalone is not None else _parse(code)
            if snippet is None and not blocks:
                # Pasted issue title followed by an unfenced, complete example.
                parts = re.split(r"\r?\n\r?\n", code, maxsplit=1)
                if len(parts) == 2:
                    snippet = _parse(parts[1])
            if snippet is not None:
                tests = [
                    fn
                    for fn in snippet.tree.body
                    if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test")
                ]
                for fn in tests:
                    snippet.bind_fixtures(fn, snippet)
                yield snippet
                imports = [s for s in snippet.tree.body if isinstance(s, (ast.Import, ast.ImportFrom))]
                for fn in tests:
                    if any(isinstance(s, ast.FunctionDef) and s.decorator_list for s in fn.body):
                        nested = Snippet(code, ast.Module(body=[*imports, *fn.body], type_ignores=[]))
                        nested.bind_fixtures(fn, snippet)
                        yield nested


def _case(spec, evidence, summary, limit):
    return {"spec": spec, "evidence": list(dict.fromkeys(evidence)), "summary": summary, "limit": limit}


def _invoke(command, runner, argv, kwargs, evidence, *, script=False):
    spec = {"action": "invoke", "runner": runner, "command": command, "argv": argv, "invoke": kwargs}
    if script:
        spec["script"] = True
    validate(spec)
    summary = "Parse " + shlex.join([kwargs.get("prog_name", command["name"]), *argv])[:135]
    if "input" in kwargs:
        summary += " with the supplied input"
    elif "env" in kwargs or "env" in runner:
        summary += " with the supplied environment"
    elif not argv:
        summary += " with no arguments"
    limit = _ECHO_LIMIT if "echo" in command else _CLI_LIMIT
    if "exception" in command:
        limit = "A fixed callback raises the shown ClickException with the literal message and notes."
    elif "returns" in command:
        limit = "A fixed callback returns the named parsed parameter. No other application logic runs."
    elif "context_color" in command:
        limit = "Captures Click's context color setting, without styling or terminal emulation."
    elif "default_child" in command:
        limit = "Replays the declared Context.invoke fallback only if no subcommand was selected."
    elif any("dispatch" in child for child in command.get("commands", [])):
        method = (
            "forward"
            if any(c.get("dispatch", {}).get("forward") for c in command["commands"])
            else "invoke"
        )
        limit = f"Replays the call between declared sibling commands with Context.{method}. Application bodies are omitted."
    elif any(param.get("observe_name") for param in command["params"]):
        limit = (
            "A fixed observer records option names and parsed values. Application callbacks are omitted."
        )
    if any("observe" in p for p in command["params"]):
        limit = (
            "A fixed observer records values and Click context at option callback time. "
            "It returns the declared input or None. Custom validation and application logic are omitted."
        )
    if any(
        type(p["attrs"].get("type")) is dict and p["attrs"]["type"].get("value_string")
        for p in command["params"]
    ):
        limit += " A standard StrEnum stands in for the string enum whose string method returns its value."
    if any("class_flag" in p for p in command["params"]):
        limit = (
            "Two fixed inert marker classes stand in for the empty classes in the report. "
            "Only the resulting parameter types are comparable. No user classes run."
        )
    if "input" in kwargs:
        limit += " Input stops at EOF, including on older releases."
    if "env" in runner or "env" in kwargs or any("envvar" in p["attrs"] for p in command["params"]):
        limit += " Environment names are prefixed for isolation."
    return _case(spec, evidence, summary, limit)


def _direct(snippet, call):
    spec = snippet.conversion(call)
    kind = spec["type"]
    label = kind["kind"] if type(kind) is dict else kind
    return _case(
        spec,
        [*snippet.constants_for(call), snippet.lines_for(call)],
        f"Convert {repr(spec['value'])[:75]} with Click {label}",
        "Measures the converter directly, without command parsing or a context.",
    )


def _custom_defaults(text, snippet):
    """A narrower question than reproducing the application's custom type."""
    if (
        not re.search(r"\bdefault\w*\b", text, re.I)
        or not re.search(r"\b(?:conver\w+|custom type|type cast)\b", text, re.I)
        or not _TWICE.search(text)
    ):
        return
    witness = next((s.strip() for s in text.splitlines() if _TWICE.search(s)), "")
    for func in snippet.tree.body:
        if not isinstance(func, ast.FunctionDef):
            continue
        for decorator in func.decorator_list:
            try:
                spec = snippet.counter(decorator)
            except ValueError:
                continue
            yield _case(
                spec,
                [snippet.lines_for(decorator), witness],
                "Count conversions of the reported option default",
                "A fixed converter returns a tuple. This measures calls with the option omitted, "
                "without running the reported converter or reproducing its own errors.",
            )


def _shared_default(text, snippet, calls):
    if not re.search(r"(?i)\b(?:same (?:list|object)|mutable default|shared default|reuse[ds]?)\b", text):
        return
    for func in snippet.tree.body:
        if not isinstance(func, ast.FunctionDef) or len(func.decorator_list) != 2:
            continue
        root, option = func.decorator_list
        if not isinstance(root, ast.Call) or snippet.click_name(root.func) != "command" or root.keywords:
            continue
        try:
            spec = {"action": "reuse", "param": snippet.parameter(option)}
            validate(spec)
        except ValueError:
            continue
        proof = []
        for call in calls:
            try:
                runner, args, kwargs, evidence = snippet.invocation(call, func.name)
            except ValueError:
                continue
            if (
                not (runner or args or kwargs)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "invoke"
            ):
                proof.append(evidence)
        if len(proof) >= 2:
            yield _case(
                spec,
                [snippet.lines_for(root, option), *proof[0], *proof[1]],
                "Check whether two invocations receive the same default list",
                "Compares object identity without mutating the list or running the application callback.",
            )


def _described_prompt(text, command, evidence):
    """Require both an explicit empty argv and a literal prompt response."""
    prompts = [p for p in command["params"] if p["attrs"].get("prompt")]
    if (
        len(prompts) != 1
        or prompts[0]["attrs"].get("confirmation_prompt")
        or "commands" in command
        or any(p["kind"] == "argument" for p in command["params"])
    ):
        return
    match = re.search(
        r"(?i)\b(?:no|without(?: any)?) (?:options|arguments|flags)"
        r"(?: (?:are |were )?(?:given|passed|provided|supplied))?(?:[,.] | and )"
        r"(?:(?:I )?(?:input|entered|typed|type|enter) )?"
        r"([\x60_'\"])([a-zA-Z0-9.-]{1,48})\1 (?:is (?:input|entered|typed) )?(?:at|into) the prompt\b",
        text,
    )
    if match:
        yield _invoke(command, {}, [], {"input": match[2] + "\n"}, [*evidence, match[0]])
        return
    empty = re.search(
        r"(?i)\b(?:run|invoke|call) (?:the |my )?(?:application|program|command|script) (?:with no|without(?: any)?) (?:options|arguments|flags)\b",
        text,
    )
    if empty and prompts[0].get("observe"):
        prompt = prompts[0]["attrs"]["prompt"]
        if prompt is True:
            prompt = click_schema.destination(prompts[0])
            if not prompt:
                return
            prompt = prompt.replace("_", " ")
        for line in text.splitlines():
            prefix, colon, answer = line.strip().partition(":")
            if colon and answer.strip() and prefix.split(" [", 1)[0].casefold() == prompt.casefold():
                yield _invoke(
                    command, {}, [], {"input": answer.removeprefix(" ") + "\n"}, [*evidence, empty[0], line]
                )
                return


def _runner_cases(text):
    """Constructor and property incompatibilities can be observed independently."""
    error = re.search(r"(?i)unexpected keyword argument [^\n]{0,8}mix_stderr", text)
    access = re.search(r"(?i)ValueError[^\n]{0,30}stderr (?:is )?not (?:separately|independently)", text)
    property_read = re.search(r"\b\w{1,64}\.stderr\b", text)
    constructor = r"\bCliRunner\(\s{0,16}(?:mix_stderr\s{0,16}=\s{0,16}(True|False)\s{0,16},?\s{0,16})?\)"
    for match in re.finditer(constructor, text):
        runner = {} if match[1] is None else {"mix_stderr": match[1] == "True"}
        if error and runner:
            yield _case(
                {"action": "runner", "runner": runner},
                [match[0], error[0]],
                "Construct " + match[0].strip(),
                "Only constructor compatibility is measured.",
            )
        elif access and property_read and runner.get("mix_stderr", True):
            # Require code showing the runner creation. Merely mentioning a
            # runner default in surrounding prose is insufficient.
            prefix = text[text.rfind("\n", 0, match.start()) + 1 : match.start()].strip()
            if not re.fullmatch(r"(?:\w+\s*=|return|yield)?", prefix):
                continue
            spec = {"action": "stderr", "runner": runner}
            evidence = [match[0], property_read[0], access[0]]
            exit_call = re.search(r"(?m)^[ \t]*(?:sys\.|ctx\.)?exit\(([1-9]\d?)\)[ \t]*\r?$", text)
            status = re.search(r"\bassert [a-zA-Z]\w{0,63}\.exit_code\s*==\s*([1-9]\d?)\b", text)
            if exit_call and status and exit_call[1] == status[1]:
                spec["exit_code"] = int(status[1])
                evidence.extend((exit_call[0].strip(), status[0]))
            yield _case(
                spec,
                evidence,
                "Read the runner’s separate stderr stream",
                "Checks whether the stderr property raises. No application or error message is simulated.",
            )


def _inline(text):
    omitted = re.search(
        r"(?i)(?:flag (?:is )?(?:missing|omitted)|without the flag|not specified in (?:the )?CLI)", text
    )
    examples = [m[1].strip() for m in _INLINE.finditer(text)]
    examples.extend(m[1].strip() for m in re.finditer(r"(?m)^>>> (click\.[^\r\n]{1,384})", text))
    for code in examples[:80]:
        if "click." not in code:
            continue
        snippet = _parse(code.removeprefix("@"))
        if snippet is None or len(snippet.tree.body) != 1:
            continue
        expr = snippet.tree.body[0]
        if not isinstance(expr, ast.Expr) or not isinstance(expr.value, ast.Call):
            continue
        try:
            if code.startswith("@click.option(") and omitted:
                param = snippet.parameter(expr.value)
                if not param["attrs"].get("is_flag"):
                    continue
                cmd = {"name": "example", "params": [param], "attrs": {}}
                item = _invoke(cmd, {}, [], {}, [code, omitted[0]])
                item["summary"] = "Parse the omitted flag " + param["decls"][0]
                item["limit"] = "Only this option is attached to a neutral command with no arguments."
                yield item
            elif not code.startswith("@"):
                yield _direct(snippet, expr.value)
        except ValueError:
            continue


def _named_flag(text):
    """An explicitly supplied single flag can be isolated from a larger CLI.

    Never use a wildcard as a flag. If a report describes a family of flags,
    require a concrete member shown separately in the same report.
    """
    shape = re.search(
        r"\bsingle\s+\x60(--[A-Za-z][A-Za-z0-9_-]*\*?)\x60\s+(?:flag|option)\s+with\s+"
        r"\x60is_flag\s*=\s*True\s*,\s*default\s*=\s*(True|False)\x60",
        text,
    )
    if not shape:
        return
    supplied = re.search(
        r"(?i)\b(?:when|if) (?:the |this )?(?:flag|option) is (?:passed|given|supplied|present)\b",
        text[shape.end() : shape.end() + 320],
    )
    if not supplied:
        return
    flag = shape[1]
    if flag.endswith("*"):
        members = re.finditer(r"\x60(--[A-Za-z][A-Za-z0-9_-]{0,52})\x60", text[shape.end() :])
        flag = next((m[1] for m in members if m[1].startswith(flag[:-1])), None)
        if not flag:
            return
    attrs = {"is_flag": True, "default": shape[2] == "True"}
    cmd = {"name": "example", "params": [{"kind": "option", "decls": [flag], "attrs": attrs}], "attrs": {}}
    try:
        case = _invoke(cmd, {}, [flag], {}, [shape[0], supplied[0], flag])
    except ValueError:
        return
    case["summary"] = "Parse the supplied flag " + flag
    case["limit"] = (
        "One named flag is isolated with the two stated settings. Application behavior is omitted."
    )
    yield case


def _read(text):
    snippets = list(_snippets(text))
    roots = [(snippet, *root) for snippet in snippets for root in snippet.commands()]
    # When a report compares a valid declaration with a variant containing
    # an unsupported converter, the valid command may be only the control.
    recognized = {(s.code, symbol) for s, symbol, _, _ in roots}
    unsupported = {
        fn.name
        for s in snippets
        for fn in s.tree.body
        if isinstance(fn, ast.FunctionDef)
        and (s.code, fn.name) not in recognized
        and any(
            s.click_name(d.func if isinstance(d, ast.Call) else d) in ("command", "group")
            for d in fn.decorator_list
        )
    }
    if len(roots) > 16:
        return
    if len(roots) > 1 and not unsupported and len({symbol for _, symbol, _, _ in roots}) == 1:
        # Multiple revisions of one command can each have a local help
        # transcript. Keep the boundaries rather than pairing globally.
        positions = [text.find(owner.code) for owner, _, _, _ in roots]
        if positions == sorted(set(positions)) and positions[0] >= 0:
            for (owner, _, command, proof), left, right in zip(
                roots, positions, [*positions[1:], len(text)]
            ):
                section = text[left + len(owner.code) : right]
                if "Options:" not in section or "Usage:" not in section:
                    continue
                try:
                    validate({"action": "help", "command": command})
                    yield from displayed_help(section, command, proof)
                except ValueError:
                    continue
    displays = list(read_displays(text))[:48] if snippets or "@" in text else []
    if len(roots) == 1 and roots[0][1] not in unsupported:
        try:
            validate({"action": "help", "command": roots[0][2]})
            yield from command_claims(text, *roots[0], displays)
        except ValueError:
            pass
    if re.search(r"(?i)unexpected keyword argument ['\"](?!mix_stderr\b)\w+['\"]", text):
        return
    scripts = {d.label for d in displays if d.script}
    confirmed = {
        d.label
        for d in displays
        if any(line.strip().startswith("Usage: " + d.label + " ") for line in d.following[:3])
    }
    for snippet in snippets:
        try:
            yield from explicit_defaults(snippet)
        except ValueError:
            pass
        calls = [node for node in ast.walk(snippet.tree) if isinstance(node, ast.Call)]
        for call in calls:
            try:
                yield _direct(snippet, call)
            except ValueError:
                continue
        for owner, symbol, command, evidence in roots:
            if symbol in unsupported:
                continue
            if re.search(r"(?i)\b(?:ctx|context)\.color\b", text):
                command = {**command, "context_color": True}
            wanted_return = re.search(r"(?i)\.return_value\b", text) or re.search(
                r"(?i)\breturn[_ ]value\b", text.partition("\n")[0]
            )
            if wanted_return and "returns" not in command:
                continue
            if not wanted_return and "returns" in command:
                command = {k: v for k, v in command.items() if k != "returns"}
            # A second code fence can contain a literal test of the one
            # command just declared, but may not redefine or import that name.
            external = snippet is not owner
            if external and (
                len(roots) != 1
                or text.find(snippet.code) <= text.find(owner.code)
                or any(
                    (isinstance(n, ast.Name) and n.id == symbol and isinstance(n.ctx, ast.Store))
                    or (isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name == symbol)
                    or (isinstance(n, ast.alias) and (n.asname or n.name) == symbol)
                    for n in ast.walk(snippet.tree)
                )
            ):
                continue
            for call in calls:
                try:
                    runner, argv, kwargs, proof = snippet.invocation(call, symbol)
                    yield _invoke(command, runner, argv, kwargs, evidence + proof)
                except ValueError:
                    continue
            if external:
                continue
            filename = re.search(r"(?m)^[ \t]*#[ \t]*(\w[\w.-]*\.py)[ \t]*\r?$", snippet.code)
            try:
                main, settings, origin = snippet.entrypoint(symbol)
                # Validate the declarations before using option metadata.
                validate({"action": "help", "command": command})
            except ValueError:
                continue
            if not main and any(
                isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == symbol
                for node in calls
            ):
                # There is a call site, but it was not an eligible executable
                # guard. Do not turn a test or dead branch into a script.
                continue
            matched = [
                d
                for d in displays
                if matches(d, command, symbol, filename, main, len(roots) == 1, scripts, confirmed)
            ]
            if len(roots) == 1:
                try:
                    yield from _described_prompt(text, command, evidence)
                    if not matched:
                        yield from prompt_transcript(text, command, evidence)
                        for argv, quote in described_argv(text, command):
                            yield _invoke(command, {}, argv, {}, [*evidence, quote])
                    if not any("--help" in d.args for d in matched):
                        yield from displayed_help(text, command, evidence)
                except ValueError:
                    pass
            for display in matched:
                argv = display.args
                reported_unknown = any(
                    flag in argv for flag in re.findall(r"(?m)^Error: No such option: ([-\w.]+)", text)
                )
                try:
                    stdin, prompt_proof = ({}, []) if reported_unknown else prompt_answers(display, command)
                    kwargs = {**display.options, **settings, **stdin}
                    rendered, rows = shown_commands(text, command) if argv == ["--help"] else (command, [])
                    proof = [*evidence, *origin, *rows, *display.assignments, display.proof, *prompt_proof]
                    for line in display.following:
                        if line.strip().startswith(("$", "%", ">", chr(96) * 3, "~~~")):
                            break
                        if line.startswith("Error: ") and len(line) <= 240:
                            proof.append(line)
                            break
                    item = _invoke(rendered, {}, argv, kwargs, proof, script=True)
                    if display.script and not (main or filename):
                        item["limit"] += (
                            " The launch is matched to the sole declaration without a script entry point."
                        )
                    if "commands" in command and re.search(r"(?m)^AttributeError:", text):
                        item["limit"] += (
                            " Checks option placement only. The shown decorators do not perform the attribute access in the error."
                        )
                    if rows:
                        item["limit"] += (
                            " The help transcript supplies missing subcommand labels and summaries."
                        )
                    yield item
                except ValueError:
                    continue
        yield from _custom_defaults(text, snippet)
        yield from _shared_default(text, snippet, calls)
    yield from _runner_cases(text)
    if not roots:
        yield from usage_fragments(text, list(_blocks(text)) or list(plain_blocks(text)), displays)
        yield from fragments(text, list(_blocks(text)) or [text], displays)
        yield from option_witnesses(text, list(_blocks(text)) or [text])
        yield from _inline(text)
        yield from _named_flag(text)


def infer(text: str) -> list[dict]:
    if type(text) is not str or not 1 <= len(text) <= 32_000 or "\0" in text:
        return []
    if feature_only(text):
        return []
    if re.search(r"(?i)\b(?:PYTHONIOENCODING|PYTHONUTF8|PYTHONLEGACYWINDOWSSTDIO)\b", text):
        return []
    # General API claims have an independent allowlist. A constructor or
    # removed export can still be measured when there is no runnable CLI.
    original = (
        _commands(text) or click_api.infer(text) or click_contracts.infer(text) or click_public.infer(text)
    )
    if original:
        if original[0]["spec"].get("function") == "progress" and len(original) < 4:
            # The original counter check still comes first. Also offer the
            # bounded, virtual-clock trace when the same input supports it.
            traces = [
                item
                for item in click_observations.infer(text)
                if item["spec"].get("function") == "progress_trace"
            ]
            return (original + traces)[:4]
        return original
    return click_incremental.infer(text) or click_observations.infer(text)


def _commands(text):
    # These symptoms require a real shell, platform, stream policy, or the
    # user's code. A successful parse would say nothing about that complaint.
    subject = text.strip().partition("\n")[0][:512]
    if re.search(
        r"(?i)\b(?:shell completion|tab completion|autocomplet\w*|windows|powershell|"
        r"ansi escapes?|subprocess|logger|logging)\b",
        subject,
    ):
        return []
    if re.search(r"\b(?:COMP_WORDS|COMP_CWORD|_[A-Z0-9_]+_COMPLETE)\b", text):
        return []
    cases = []
    seen = set()
    # A later workaround can redefine the failing command with custom
    # code. Do not attach earlier terminal output to the replacement.
    original = re.split(
        r"(?im)^#{1,5}[ \t]+(?:workaround|proposed (?:solution|fix)|suggested fix)[ \t]*:?[ \t]*\r?$",
        text,
        maxsplit=1,
    )[0]
    if not re.search(r"(?m)^[ \t]*@[\w.]+(?:command|group)\b", original):
        original = text
    for item in _read(original):
        try:
            validate(item["spec"])
        except ValueError:
            continue
        snippets = item["evidence"]
        if (
            not all(fragment and fragment in text for fragment in snippets)
            or sum(map(len, snippets)) > 1536
        ):
            continue
        key = json.dumps(item["spec"], sort_keys=True)
        if key not in seen:
            seen.add(key)
            cases.append(item)
            if len(cases) == 32:
                break
    return prioritize(cases, text)
