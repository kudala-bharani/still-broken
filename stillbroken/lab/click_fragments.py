"""Narrow, independently reviewable checks for incomplete CLI transcripts.

Only accept fragments with a concrete witness for the missing side, such as
an option declaration paired with Click's own invalid-value diagnostic.
"""

from __future__ import annotations

import ast
import re
import shlex

from .click_schema import destination, validate
from .click_syntax import literal, parse, require


def _proposal(spec, evidence, summary, limit):
    return {"spec": spec, "evidence": evidence, "summary": summary, "limit": limit}


def _isolated(params, argv, evidence, summary, limit):
    command = {"name": "example", "attrs": {}, "params": params}
    spec = {"action": "invoke", "runner": {}, "invoke": {}, "argv": argv, "command": command}
    return _proposal(spec, evidence, summary, limit)


def shown_commands(text, command):
    """Fill omitted child labels only for rendering a displayed group help page."""
    if command.get("commands") != []:
        return command, []
    start = re.search(r"(?m)^Commands:[ \t]*\r?\n", text)
    if not start:
        return command, []
    children = []
    lines = []
    for line in text[start.end() :].splitlines(keepends=True):
        row = re.fullmatch(r"  ([A-Za-z0-9][\w.-]{0,48}) {2,}([^\r\n]{1,96})\r?\n?", line, re.ASCII)
        if not row:
            break
        lines.append(line)
        children.append({"name": row[1], "params": [], "attrs": {"short_help": row[2].strip()}})
    if not 1 <= len(children) <= 8 or len({c["name"] for c in children}) != len(children):
        return command, []
    return {**command, "commands": children}, [start[0] + "".join(lines).rstrip()]


def _flag_row(text, params):
    flags = {
        flag
        for p in params
        for d in p["decls"]
        if type(d) is str
        for flag in d.split("/")
        if flag.startswith("-")
    }
    for line in text.splitlines():
        if not line.lstrip().startswith("-") or len(line) > 250:
            continue
        first = line.strip().split("  ", 1)[0].split(" [", 1)[0]
        keys = re.findall(r"(?<!\w)(--?[\w.-]+)", first)
        if flags.intersection(keys):
            return line
    return None


def displayed_help(text, command, evidence):
    """A usage or options block can ground a help request without argv."""
    subject = text.strip().partition("\n")[0]
    usage = re.search(r"(?m)^Usage: ([\w.-]+)(?: [^\r\n]{0,200})?", text)
    header = re.search(r"(?m)^[ \t]*Options:[ \t]*\r?$", text)
    row = _flag_row(text, command["params"])
    transcript = header and row and "--help" in text
    if not transcript and not (
        usage
        and usage[1] == command["name"]
        and re.search(r"(?i)\b(?:usage|help|metavars?|epilog|show_default)\b", subject)
    ):
        return
    command, rows = shown_commands(text, command)
    spec = {"action": "help", "command": command}
    proof = [*evidence, *rows]
    if usage:
        proof.append(usage[0])
        if usage[1] != command["name"] and usage[1] != "...":
            spec["prog_name"] = usage[1]
    if transcript:
        proof.extend((header[0].strip(), row))
    limit = "Renders Click help directly from the declarations. No user command runs."
    if rows:
        limit += " The displayed command list supplies the omitted subcommand summaries."
    yield _proposal(spec, proof, "Render help for " + spec.get("prog_name", str(command["name"])), limit)


def prompt_transcript(text, command, evidence):
    """Use an observed prompt and validation error without assuming how it was invoked."""
    if len(command["params"]) != 1 or "commands" in command:
        return
    param = command["params"][0]
    prompt = param["attrs"].get("prompt")
    if type(prompt) is not str or not prompt or param["attrs"].get("confirmation_prompt"):
        return
    lines = text.splitlines()
    for line, error in zip(lines, lines[1:]):
        label, colon, answer = line.strip().partition(":")
        if not colon or label != prompt or not error.strip().startswith("Error: "):
            continue
        yield _proposal(
            {"action": "prompt", "param": param, "input": answer.removeprefix(" ") + "\n"},
            [*evidence, line, error],
            "Replay the option prompt " + prompt,
            "Calls the option prompt directly with one shown response and stops at EOF. No CLI arguments are inferred.",
        )


def _option_stack(code):
    """Read a trailing decorator stack without inventing a user function."""
    require(len(code) <= 6000 and not re.search(r"(?m)^[ \t]*def ", code))
    # The inert terminator lets Python parse an otherwise dangling decorator
    # stack. It does not enter the operation, argv, or source citations.
    suffix = "\ndef fragment(): pass\n"
    source = parse(code + suffix)
    repaired = False
    if source is None:
        # One unambiguous omission between a numeric endpoint and a literal
        # keyword does not change either input. Show the correction explicitly.
        fixed, count = re.subn(
            r"(\b(?:IntRange|FloatRange)\(\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?)"
            r"[ \t]+(?=(?:clamp|min_open|max_open)\s*=\s*(?:True|False)\b)",
            r"\1, ",
            code,
        )
        require(count == 1)
        repaired = True
        source = parse(fixed + suffix)
    require(source is not None and source.tree.body)
    tail = source.tree.body[-1]
    require(isinstance(tail, ast.FunctionDef) and tail.name == "fragment" and tail.decorator_list)
    for node in source.tree.body[:-1]:
        require(
            isinstance(node, (ast.ImportFrom, ast.Import))
            or (isinstance(node, ast.ClassDef) and node.name in source.enums)
            or (isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple))
        )
    params = [source.parameter(item) for item in tail.decorator_list]
    return params, repaired


def _detached_help(text, code, params, limit):
    command = {"name": "example", "attrs": {}, "params": params}
    spec = {"action": "help", "command": command}
    validate(spec)
    reference = re.search(r"(?<![\w-])--help\b", text)
    if not reference:
        return
    proof = [code, reference[0]]
    if re.search(r"\bdefault_map\b", text):
        # A loader is opaque. Require its exact, quoted result and an
        # unambiguous association with the options visible in this example.
        patterns = list(
            re.finditer(
                r"(?i)\bdefault_map\b\x60?(?: value)?(?:\s*(?:=|:)|\s+(?:is|of|to|set to|as|contains|would be))"
                r"(?: in (?:this|my|the) example)?"
                r"\s*\x60(\{[^{}\r\n\x60]{1,180}\})\x60",
                text,
            )
        )
        if len(patterns) != 1:
            return
        match = patterns[0]
        parsed = parse(match[1])
        require(parsed is not None and len(parsed.tree.body) == 1)
        expression = parsed.tree.body[0]
        require(isinstance(expression, ast.Expr) and isinstance(expression.value, ast.Dict))
        values = literal(expression.value)
        require(values and values.keys() <= {destination(p) for p in params})
        command["attrs"]["context_settings"] = {"default_map": values}
        proof.append(match[0])
        limit += " Uses the supplied default_map literal without loading any external configuration."
    elif reference.start() > len(text.partition("\n")[0]):
        return
    yield _proposal(spec, proof, "Render the declared option help", limit)


def _detached_options(text, code):
    params, repaired = _option_stack(code)
    require(all(p["kind"] == "option" for p in params))
    limit = "Only the displayed options are attached to a neutral command."
    if repaired:
        limit += " Inserted one missing comma before the range keyword."
    yield from _detached_help(text, code, params, limit)
    if len(params) != 1:
        return
    for row in re.finditer(
        r"(?m)^(?:Error: )?Invalid value for ['\"](-{1,2}[\w.-]+)['\"]: "
        r"(['\"])([^'\"\\\r\n]{1,120})\2 (?:is not|is an invalid)[^\r\n]{0,240}",
        text,
    ):
        if row[1] not in params[0]["decls"]:
            continue
        # An expected-output block alone is a proposed outcome. Anchor the
        # rejected input in the actual diagnostic when both are present.
        before = text[max(0, row.start() - 300) : row.start()]
        headings = re.findall(r"(?im)^[ #*]*(expected|desired|actual|observed)\b[^\n]{0,95}", before)
        if headings and headings[-1].lower() in ("expected", "desired"):
            continue
        yield _isolated(
            params,
            [row[1], row[3]],
            [code, row[0]],
            "Check the reported invalid value for " + row[1],
            limit + " The diagnostic supplies the rejected value. Only literal choices are recreated.",
        )


def _short_option(text):
    """A reported unknown suffix can identify a multi-letter short option."""
    if not re.search(r"(?i)\bshort option\b", text):
        return
    bad = re.search(
        r"(?i)\b(?:wrong|incorrect|invalid|unknown|mistyped) (?:short )?option "
        r"(?:(?:such as|like) )?\x60(-[a-z0-9]{2,48})\x60",
        text,
    )
    error = re.search(r"(?i)no such option: ['\"]?(-[a-z0-9]+)", text)
    if not bad or not error or not bad[1].startswith(error[1]):
        return
    flags = {
        m[1]
        for m in re.finditer(r"\x60(-[a-zA-Z0-9]{2,32})\x60", text[: bad.start()])
        if bad[1] != m[1] and bad[1].startswith(m[1])
    }
    if len(flags) != 1:
        return
    (flag,) = flags
    param = {"kind": "option", "decls": [flag], "attrs": {}}
    yield _isolated(
        [param],
        [bad[1]],
        [flag, bad[0], error[0]],
        "Check the unknown option " + bad[1],
        "Only the reported multi-letter short option is registered. Other application flags are unknown.",
    )


def _partial_command(code, displays):
    """Ellipses can omit Python arguments or subcommands, never CLI values."""
    signature = re.search(
        r"(?m)^def ([a-zA-Z][a-zA-Z0-9_]*)\(\s*\.\.\.\s*\)\s*:\s*(?:\.\.\.|pass)[ \t]*\r?$",
        code,
    )
    require(signature)
    rest = code[signature.end() :].strip()
    if rest:
        tail = re.fullmatch(r"@([A-Za-z0-9_]+)\.command\(\)\s*\.\.\.", rest)
        require(tail and tail[1] == signature[1])
    partial = code[: signature.start()] + signature[0].replace("...", "", 1)
    snippet = parse(partial)
    require(snippet is not None)
    snippet.lines = code.splitlines(keepends=True)
    commands = list(snippet.commands())
    require(len(commands) == 1)
    symbol, command, evidence = commands[0]
    require(command["params"])
    for display in displays:
        prog, argv, kwargs, line = display.label, display.args, display.options, display.proof
        if prog not in (symbol, command["name"]) or not argv or "env" in kwargs:
            continue
        yield _proposal(
            {"action": "parse", "command": command, "argv": argv},
            [*evidence, line],
            "Parse " + shlex.join([prog, *argv])[:135],
            "The example omits the function signature or subcommands. Only the declared parameter parser runs.",
        )


def fragments(text, blocks, displays):
    for code in blocks[:20]:
        if "@" not in code or "click" not in code or parse(code) is not None:
            continue
        try:
            if re.search(r"(?m)^def ", code):
                yield from _partial_command(code, displays)
            elif "option(" in code:
                yield from _detached_options(text, code.strip())
        except ValueError:
            continue
    yield from _short_option(text)


def plain_blocks(text):
    """Recognize old Markdown indentation and pasted, unfenced programs."""
    start = re.compile(
        r"^(?:from click(?:\.testing)? import |import click\b|@click\.(?:command|group|option)\b)"
    )
    end = re.compile(
        r"^(?:[$>❯%] |Traceback \(|(?:python\d*(?:\.\d+)?|py|rpy) \S+\.py\b|"
        r"Usage: |Error: |[A-Za-z][a-zA-Z ]{1,48}:$|#{1,4} (?:Actual|Expected|Output|Environment))"
    )
    code = []
    margin = 0
    fenced = False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        marker = stripped.startswith((chr(96) * 3, "~~~"))
        if marker:
            fenced = not fenced
        if fenced and not marker:
            continue
        indent = len(line) - len(line.lstrip())
        if code and (
            marker or (stripped and indent < margin) or (indent == margin and end.match(stripped))
        ):
            yield "".join(code)
            code = []
        if not code:
            if not start.match(stripped):
                continue
            margin = indent
        code.append(line)
    if code:
        yield "".join(code)


def option_witnesses(text, blocks):
    """A concrete help discrepancy or explicit no-flag result can ground an isolated check."""
    group = re.search(
        r"\b(?:click\.)?(?:Group|group)\([ \t]*invoke_without_command[ \t]*=[ \t]*(True|False)[ \t]*,?[ \t]*\)",
        text,
    )
    witness = re.search(r"(?m)^[^\n\r]{0,220}\bCOMMAND\b[^\n\r]{0,160}", text)
    if (
        group
        and witness
        and re.search(r"(?i)\b(?:usage|--help|help (?:text|output))\b", witness[0])
        and re.search(
            r"(?i)\b(?:instead|wrong|incorrect|missing|unexpected|optional|required)\b", witness[0]
        )
        and not re.search(r"\b(?:subcommand_metavar|options_metavar|group_class|chain)\s*=", text)
    ):
        cmd = {
            "name": "example",
            "params": [],
            "commands": [],
            "attrs": {"invoke_without_command": group[1] == "True"},
        }
        yield _proposal(
            {"action": "help", "command": cmd},
            list(dict.fromkeys([group[0], witness[0]])),
            "Inspect the command placeholder in group usage",
            "Shows help for an empty group with the stated invocation setting. No custom help text, child commands or application code run.",
        )

    # A bare option pair with the same destination and a reported unflagged
    # value can expose default collisions without the rest of the program.
    result = re.search(
        r"(?im)^[ \t]*(?:\([ \t]*)?(?:no|without)(?: any)? (?:flags|arguments|args|options)\)?[ \t]*"
        r"(?:->|=>|:)[ \t]*([a-z_]\w{0,63})[ \t]*=[ \t]*([^ \t\r\n]{1,80})[ \t]*\r?$",
        text,
    )
    if not result or re.search(r"(?i)\b(?:envvar|default_map|auto_envvar_prefix)\b", text):
        return
    for code in blocks[:24]:
        source = code.strip()
        lines = source.splitlines()
        if not 2 <= len(lines) <= 5 or any(not line.strip().startswith("@click.option(") for line in lines):
            continue
        omitted = False
        params = []
        try:
            for line in lines:
                call = line.strip()[1:]
                plain = re.sub(r",[ \t]*\.\.\.[ \t]*\)$", ")", call)
                omitted |= plain != call
                snip = parse(plain)
                require(snip is not None and len(snip.tree.body) == 1)
                stmt = snip.tree.body[0]
                require(isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call))
                param = snip.parameter(stmt.value)
                require(
                    destination(param) == result[1]
                    and param["attrs"].keys() <= {"default", "is_flag", "flag_value", "type", "help"}
                )
                params.append(param)
            require(any("default" in p["attrs"] for p in params))
            require(any("flag_value" in p["attrs"] for p in params))
            limit = "Attaches only the shown options in order to a neutral command. Captures the shared parameter without running an application callback."
            if omitted:
                limit += " Trailing ellipses mark omitted settings. The check uses Click defaults for them."
            yield _isolated(
                params, [], [source, result[0].strip()], "Check the shared default for " + result[1], limit
            )
        except (ValueError, TypeError, IndexError, AttributeError):
            continue


def described_argv(text, command):
    """Only exact argument strings with an explicit invocation verb."""
    if command.get("commands") or any(p["attrs"].get("prompt") for p in command["params"]):
        return
    declared = {decl for p in command["params"] for decl in p["decls"] if type(decl) is str}
    for match in re.finditer(
        r"(?i)\b(?:i (?:pass|passed|supply|supplied)|passing|supplying|"
        r"(?:run(?:ning)?|ran|invok(?:e|ed|ing)|call(?:ed|ing)?) (?:it |(?:this|the) (?:command|script|cli) )?with(?: the arguments?)?)"
        r"[ \t]+\x60(-[^\x60\n\r]{1,200})\x60",
        text,
    ):
        if re.search(r"[$;|><&*?\\\[\]{}#]", match[1]):
            continue
        try:
            args = shlex.split(match[1])
        except ValueError:
            continue
        if not args or args[0].partition("=")[0] not in declared or "..." in args:
            continue
        yield args, match[0]
    omitted = re.search(
        r"(?i)\b(?:run(?:ning)?|ran|invok(?:e|ed|ing)|call(?:ed|ing)?) "
        r"(?:(?:it|the command|the cli) )?(?:without (?:any )?|with no )(?:arguments|args|parameters)\b",
        text,
    )
    if omitted:
        yield [], omitted[0]


_USAGE = re.compile(
    r"(?m)^Usage:[ \t]+([A-Za-z0-9_.-]+(?: [A-Za-z0-9_.-]+){0,2})"
    r"[ \t]+\[OPTIONS\][^\r\n]{0,160}"
)
_DIAGNOSTIC = re.compile(
    r"(?mi)^Error: (?:Missing (?:argument|command|option)|No such option|"
    r"Got unexpected extra argument|Invalid value)[^\r\n]{0,180}"
)


def _usage_source(code):
    """Read a command fragment, including a signature with an omitted body."""
    snippet = parse(code)
    if snippet is None and re.search(r"(?m)^def [a-zA-Z]\w*\([^\n]{0,200}\):\s*\Z", code):
        # One inert body permits parsing the declaration alone.
        snippet = parse(code.rstrip() + "\n    pass\n")
        if snippet is not None:
            snippet.lines = code.splitlines(keepends=True)
    require(snippet is not None)
    functions = [fn for fn in snippet.tree.body if isinstance(fn, ast.FunctionDef) and fn.decorator_list]
    require(len(functions) == 1)
    fn = functions[0]
    first = fn.decorator_list[0]
    root = first.func if isinstance(first, ast.Call) else first
    if snippet.click_name(root) == "option":
        params = [
            snippet.parameter(d)
            for d in fn.decorator_list
            if snippet.click_name(d) not in ("pass_context", "pass_obj")
        ]
        cmd = {"name": fn.name, "params": params, "attrs": {}, "commands": []}
        return "options", cmd, [snippet.lines_for(first, fn)]
    parent = None
    if not snippet.click_name(root) and isinstance(root, ast.Attribute) and root.attr == "command":
        require(isinstance(root.value, ast.Name))
        parent = root.value.id
    cmd, proof = snippet.declaration(fn, parent, declaration_only=True)
    return "child" if parent else "root", cmd, proof


def _shown_failure(uses, diagnostics):
    """Prefer the final diagnostic when a report contrasts expected and actual output."""
    for usage in reversed(uses):
        for error in reversed(diagnostics):
            if usage.end() <= error.start() <= usage.end() + 400:
                return usage, error
    return None


def _display_invoke(command, label, argv):
    return {
        "action": "invoke",
        "runner": {},
        "invoke": {"prog_name": label},
        "command": command,
        "argv": argv,
        "script": True,
    }


def _child_usage(text, command, proof, usage, error, displays):
    labels = usage[1].split()
    require(len(labels) >= 2 and labels[-1] == command["name"])
    require(error[0].lower().startswith("error: missing argument"))
    require(any(p["kind"] == "argument" for p in command["params"]))
    require(all(not p["attrs"].get("prompt") for p in command["params"]))
    launch = next(
        (d for d in displays if d.label == labels[0] and d.args == labels[1:] and "env" not in d.options),
        None,
    )
    omitted = re.search(
        r"(?i)\b(?:invoked|run|running|called) (?:without (?:any )?|with no )arguments\b", text
    )
    require(launch or omitted)
    for label in reversed(labels[:-1]):
        command = {"name": label, "params": [], "attrs": {}, "commands": [command]}
    return _proposal(
        _display_invoke(command, labels[0], labels[1:]),
        [*proof, launch.proof if launch else omitted[0], usage[0], error[0]],
        "Check the missing argument for " + " ".join(labels),
        "The usage line supplies the omitted parent command names. Only the shown child parameters are parsed. No application bodies are used.",
    )


def _group_usage(kind, text, command, proof, usage, error, displays):
    label = usage[1]
    require(
        " " not in label and "COMMAND" in usage[0] and not command["attrs"].get("invoke_without_command")
    )
    require(not any(p["attrs"].get("prompt") for p in command["params"]))
    if kind == "options":
        require(error and error[0].lower().startswith("error: missing command"))
        known = {flag for p in command["params"] for d in p["decls"] for flag in d.split("/")}
        launch = next(
            (
                d
                for d in displays
                if d.label == label
                and d.args
                and "env" not in d.options
                and all(a in known for a in d.args)
            ),
            None,
        )
        require(launch)
        proof.extend((usage[0], error[0], launch.proof))
        limitation = (
            "The usage line identifies a group. Only the displayed options are attached to it. "
            "No application callbacks or plugin commands run."
        )
    else:
        require(error is None and command["attrs"].get("no_args_is_help") is not False)
        launch = next(
            (d for d in displays if d.label == label and not d.args and "env" not in d.options), None
        )
        require(launch and usage[0] in launch.following)
        command, rows = shown_commands(text, command)
        require(rows)
        proof.extend((usage[0], launch.proof, *rows))
        limitation = "The displayed help supplies child labels and summaries. Only the no-argument group behavior is tested. No plugins are loaded."
    return _proposal(
        _display_invoke(command, label, launch.args), proof, "Check group behavior for " + label, limitation
    )


def usage_fragments(text, blocks, displays):
    """Recover only parser behavior for an orphaned or opaque command.

    The shell display and Click's own usage message must refer to the
    same program. Unknown application logic never enters the schema.
    """
    uses = list(_USAGE.finditer(text))
    if not uses:
        return
    failures = list(_DIAGNOSTIC.finditer(text))
    pair = _shown_failure(uses, failures)
    usage, error = pair or (uses[-1], None)
    declarations = []
    for code in blocks[:20]:
        if "@" not in code or "def " not in code or "click" not in code:
            continue
        try:
            kind, command, proof = _usage_source(code)
            validate({"action": "help", "command": command})
            declarations.append((kind, command, proof))
        except ValueError:
            continue
    if len(declarations) != 1:
        return
    kind, command, proof = declarations[0]
    try:
        if kind == "child" and error:
            yield _child_usage(text, command, proof, usage, error, displays)
        elif "commands" in command:
            yield _group_usage(kind, text, command, proof, usage, error, displays)
        elif kind == "root" and error:
            for launch in displays:
                if (
                    launch.label != usage[1]
                    or "env" in launch.options
                    or usage[0] not in launch.following
                    or error[0] not in launch.following
                    or not launch.args
                ):
                    continue
                yield _proposal(
                    {"action": "parse", "command": command, "argv": launch.args},
                    [*proof, launch.proof, usage[0], error[0]],
                    "Check argument parsing for " + launch.label,
                    "Stops at Click's argument parser before the application callback. The supplied command body is not executed.",
                )
    except ValueError:
        return
