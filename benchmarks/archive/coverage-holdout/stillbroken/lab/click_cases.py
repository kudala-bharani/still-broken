"""Ground safe Click measurements in literal calls, declarations and argv."""

from __future__ import annotations

import ast
import json
import re
import shlex
import warnings

from .click_schema import control, measure, validate
from .click_syntax import Snippet, name

__all__ = ["control", "infer", "measure", "validate"]

_FENCE = re.compile(r"^[ \t]*(\x60{3,}|~{3,})([^ \t\r\n]*)")
_INLINE = re.compile(r"(?<!\x60)\x60([^\n\r\x60]{1,384})\x60(?!\x60)")
_SCRIPT = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,62}\.py")
_PROMPT = re.compile(r"^(?:(?:\([^)]{1,48}\)|\[[^\]]{1,64}\])\s*)?(?:[$%»❯]\s+|.{1,90} » )")
_TWICE = re.compile(r"(?i)\b(?:twice|a second time|called two times|double conversion)\b")
_CLI_LIMIT = "Captures parsed values and Click output. Application callbacks and formatting are omitted."
_ECHO_LIMIT = "Only the literal Click echo lines run in the capture callback. No application code runs."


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


def _parse(code):
    if len(code) > 7000 or sum(code.count(c) for c in "([{+-*~%&^/|") > 600:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            try:
                tree = ast.parse(code)
            except IndentationError:
                # Preserve the original indented lines for exact citations.
                wrapped = ast.parse("if True:\n" + code)
                if len(wrapped.body) != 1 or wrapped.body[0].orelse:
                    return None
                tree = ast.Module(body=wrapped.body[0].body, type_ignores=[])
                ast.increment_lineno(tree, -1)
        if sum(1 for _ in ast.walk(tree)) > 1100:
            return None
        return Snippet(code, tree)
    except (ValueError, SyntaxError, RecursionError, OverflowError):
        return None


def _snippets(text):
    blocks = list(_blocks(text))
    for code in (blocks or [text])[:24]:
        if "click" in code or "CliRunner" in code:
            snippet = _parse(code)
            if snippet is None and not blocks:
                # Pasted issue title followed by an unfenced, complete example.
                parts = re.split(r"\r?\n\r?\n", code, maxsplit=1)
                if len(parts) == 2:
                    snippet = _parse(parts[1])
            if snippet is not None:
                yield snippet
                imports = [s for s in snippet.tree.body if isinstance(s, (ast.Import, ast.ImportFrom))]
                for fn in snippet.tree.body:
                    if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test"):
                        if any(isinstance(s, ast.FunctionDef) and s.decorator_list for s in fn.body):
                            yield Snippet(code, ast.Module(body=[*imports, *fn.body], type_ignores=[]))


def _shell_lines(text):
    """Tokenize literal command displays as data, without a shell or expansion."""
    lines = [*text.splitlines(), *(match[1] for match in _INLINE.finditer(text))]
    for raw in lines:
        line = raw.strip()
        if not line or len(line) > 512:
            continue
        prompt = _PROMPT.match(line)
        body = line[prompt.end() :] if prompt else line
        if re.search(r"[\x60$;|><&*?\\\[\]{}#]", body):
            continue
        try:
            parts = shlex.split(body)
        except ValueError:
            continue
        if not parts:
            continue
        env = {}
        while parts and re.match(r"^[A-Za-z][A-Za-z0-9_]*=", parts[0]):
            key, val = parts.pop(0).split("=", 1)
            env[key] = val
        if not parts:
            continue
        python = re.fullmatch(r"python(?:3(?:\.\d+)?)?", parts[0])
        if python:
            parts.pop(0)
            if not parts or not _SCRIPT.fullmatch(parts[0].removeprefix("./")):
                continue
        prog = parts.pop(0)
        if not (python or prompt or prog.startswith("./") or (parts and parts[0].startswith("-"))):
            continue
        prog = prog.removeprefix("./")
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,71}", prog):
            kwargs = {"prog_name": prog}
            if env:
                kwargs["env"] = env
            yield prog, parts, kwargs, line


def _case(spec, evidence, summary, limit):
    return {"spec": spec, "evidence": list(dict.fromkeys(evidence)), "summary": summary, "limit": limit}


def _invoke(command, runner, argv, kwargs, evidence):
    spec = {"action": "invoke", "runner": runner, "command": command, "argv": argv, "invoke": kwargs}
    validate(spec)
    summary = "Parse " + shlex.join([kwargs.get("prog_name", command["name"]), *argv])[:135]
    if "input" in kwargs:
        summary += " with the supplied input"
    elif "env" in kwargs:
        summary += " with the supplied environment"
    elif not argv:
        summary += " with no arguments"
    limit = _ECHO_LIMIT if "echo" in command else _CLI_LIMIT
    if "input" in kwargs:
        limit += " Input stops at EOF, including on older releases."
    if "env" in kwargs or any("envvar" in p["attrs"] for p in command["params"]):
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
            yield _case(
                {"action": "stderr", "runner": runner},
                [match[0], property_read[0], access[0]],
                "Read the runner’s separate stderr stream",
                "Tests whether stderr is accessible after a neutral invocation. Application output is omitted.",
            )


def _inline(text):
    omitted = re.search(
        r"(?i)(?:flag (?:is )?(?:missing|omitted)|without the flag|not specified in (?:the )?CLI)", text
    )
    for match in _INLINE.finditer(text):
        code = match[1].strip()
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
    if len(roots) > 16:
        return
    displays = list(_shell_lines(text))[:48] if roots else []
    scripts = {prog for prog, *_ in displays if _SCRIPT.fullmatch(prog)}
    for snippet in snippets:
        calls = [node for node in ast.walk(snippet.tree) if isinstance(node, ast.Call)]
        for call in calls:
            try:
                yield _direct(snippet, call)
            except ValueError:
                continue
        for owner, symbol, command, evidence in roots:
            if snippet is not owner:
                continue
            for call in calls:
                try:
                    runner, argv, kwargs, proof = snippet.invocation(call, symbol)
                    yield _invoke(command, runner, argv, kwargs, evidence + proof)
                except ValueError:
                    continue
            if len(roots) == 1:
                try:
                    yield from _described_prompt(text, command, evidence)
                except ValueError:
                    pass
            filename = re.search(r"(?m)^[ \t]*#[ \t]*(\w[\w.-]*\.py)[ \t]*\r?$", snippet.code)
            main = any(name(c.func) == symbol and not c.args and not c.keywords for c in calls)
            for prog, argv, kwargs, line in displays:
                if _SCRIPT.fullmatch(prog):
                    if filename:
                        if filename[1] != prog:
                            continue
                    elif not main or len(roots) != 1 or len(scripts) != 1:
                        continue
                elif prog not in (symbol, command["name"]) or len(roots) != 1:
                    continue
                # A transcript without a prompt reply is not evidence of EOF.
                if "--help" not in argv and any(
                    p["attrs"].get("prompt") and not any(decl in argv for decl in p["decls"])
                    for p in command["params"]
                ):
                    continue
                try:
                    yield _invoke(command, {}, argv, kwargs, evidence + [line])
                except ValueError:
                    continue
        yield from _custom_defaults(text, snippet)
        yield from _shared_default(text, snippet, calls)
    yield from _runner_cases(text)
    if not roots:
        yield from _inline(text)
        yield from _named_flag(text)


def infer(text: str) -> list[dict]:
    if type(text) is not str or not 1 <= len(text) <= 32_000 or "\0" in text:
        return []
    cases = []
    seen = set()
    for item in _read(text):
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
            if len(cases) == 4:
                break
    return cases
