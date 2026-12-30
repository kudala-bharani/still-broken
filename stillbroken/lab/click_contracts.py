"""Supplemental, fail-closed Click cases grounded in a runtime witness.

Use only when the ordinary command and direct API adapters abstain. The
existing command schema remains the default. The small fixture adapter is
reserved for observations a reconstructed command alone cannot represent.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from itertools import chain, islice
import json
import re
import shlex

from . import click_fixture, click_schema
from .click_display import displays, prompt_answers
from .click_fragments import plain_blocks
from .click_patterns import case, contract, declarations, source
from .click_rank import feature_only
from .click_syntax import literal, name, require
from .click_transcripts import (
    extra_launches,
    group_transcripts,
    projections,
    request as _request,
    commented_invocations,
    contextual_help,
    omitted_defaults,
)

_BRIEF = {
    "datetime": "Compares text rendering of the parsed date or time using only fixed numeric date formats. No application code runs.",
    "nested_main": "A direct call to a sibling command reuses the displayed outer arguments. The two bodies are replaced with fixed observers.",
    "legacy_callback": "A two-argument observer checks callback arity and the legacy warning. Its application logic and the command body are omitted.",
    "iterator": "Supplies the literal choices through a one-shot generator. The application and its expressions do not run.",
    "tuple": "Uses a Python tuple of types, with Python 3 str for Python 2 unicode. The callback and filesystem examples are omitted.",
    "metavar": "Only the shown, two-argument get_metavar signature and its constant return value are modeled by a fixed type.",
    "version_option": "Uses the explicit version and isolated environment assignments. No package discovery or application code runs.",
}
_SKIP = re.compile(
    r"(?i)\b(?:shell completion|tab completion|autocomplete|autocompletion|windows|powershell|"
    r"bash completion|cython|ansi|logger|logging|subprocess|proposal)\b"
)
_INLINE = re.compile(r"(?<!\x60)(\x60{1,3})([^\r\n\x60]{1,320})\1(?!\x60)")
_BAD = re.compile(r"(?i)\b(?:doesn.t work|fails?|wrong|invalid|unexpected|broken|bug|error)\b")


def _launches(text):
    # Keep the original quote, not any synthetic terminal prompt used to
    # tokenize a bare, backtick-quoted installed command.
    seen = set()
    for row in chain(extra_launches(text), displays(text)):
        if len(seen) >= 48:
            break
        key = (row.proof, tuple(row.assignments))
        if key not in seen:
            seen.add(key)
            yield row
    for m in islice(_INLINE.finditer(text), 64):
        quote = m[2].strip()
        if not re.fullmatch(r"[A-Za-z0-9_./-]{1,90}[ \t]+[^\n]{1,240}", quote):
            continue
        if (quote, ()) in seen:
            continue
        launch = list(displays("$ " + quote))
        if len(launch) == 1:
            seen.add((quote, ()))
            yield replace(launch[0], proof=quote)


def _blocks(text):
    # An inline triple-backtick command is not the start of a multiline block.
    start, fence = 0, ""
    for match in re.finditer(r"(?m)^[ \t]*(\x60{3,}|~{3,})[^\x60~\n]*\n?", text):
        if not fence:
            start, fence = match.end(), match[1]
        elif match[0].strip() == fence:
            yield start, text[start : match.start()]
            fence = ""
    for block in plain_blocks(text):
        yield text.find(block), block


def _children(item, symbol):
    result = {}
    for fn in item.tree.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        for d in fn.decorator_list:
            node = d.func if isinstance(d, ast.Call) else d
            if name(node) != symbol + ".command":
                continue
            require(fn.name not in result)
            label = fn.name.replace("_", "-").lower()
            if isinstance(d, ast.Call):
                if d.args:
                    label = literal(d.args[0])
                if any(k.arg == "name" for k in d.keywords):
                    label = literal(next(k.value for k in d.keywords if k.arg == "name"))
            result[fn.name] = (label, d)
    return result


def _registration(text, item, symbol, cmd, launches, proof):
    if cmd["attrs"] or cmd["params"] or len(cmd.get("commands", [])) != 1:
        return
    child = cmd["commands"][0]
    if child != {"name": child["name"], "attrs": {}, "params": []}:
        return
    children = _children(item, symbol)
    if len(children) != 1:
        return
    ((function, (label, decorator)),) = children.items()
    bare = not isinstance(decorator, ast.Call)
    if not bare and (decorator.args or decorator.keywords):
        return
    if not bare and (
        "_" not in function
        or not re.search(r"(?i)\b(?:name|underscores?|hyphen|dashes?|convert|suffix)\b", text)
    ):
        return
    options = {function, label, "--help"}
    for d in launches:
        if len(d.args) != 1 or d.args[0] not in options or "env" in d.options:
            continue
        if not bare and not _BAD.search(text):
            continue
        check = _request({**cmd, "commands": []}, d.args, d.options)
        yield case(
            contract("registration", request=check, symbol=function, bare=bare),
            [*proof, d.proof],
            "Check how Click registers " + function + " for " + d.args[0],
            "Click derives the command name from a fixed no-op with the declared function name. Only registration and selection are compared.",
        )


def _witness(row):
    for line in row.following:
        if line.strip().startswith(("$", "%", ">", chr(96) * 3, "~~~")):
            break
        if line.strip().startswith(("Error:", "TypeError:", "ValueError:")) and len(line) <= 230:
            return line
    return None


def _eligible(item, symbol, cmd, displays):
    main, settings, origin = item.entrypoint(symbol)
    if not main and any(
        isinstance(n, ast.Call) and name(n.func) in (symbol, symbol + ".main") for n in ast.walk(item.tree)
    ):
        return [], {}, []
    file = re.search(r"(?m)^[ \t]*#[ \t]*([\w.-]+\.py)[ \t]*\r?$", item.code)
    scripts = {row.label for row in displays if row.script}
    children = {c.get("registered_as", c["name"]) for c in cmd.get("commands", [])}
    # A launch without a Python entry point can still be grounded by an
    # actual subcommand token. Never treat an arbitrary script as this app.
    child_names = children | {name.replace("-", "_") for name in children}
    rows = []
    for row in displays:
        if row.script:
            if file and file[1] != row.label:
                continue
            bound_date = (
                item.variant
                and item.variant.get("operation") == "datetime"
                and any(value.partition("=")[0] in p["decls"] for value in row.args for p in cmd["params"])
            )
            if not file and (
                len(scripts) != 1 or not main and not child_names.intersection(row.args) and not bound_date
            ):
                continue
        elif row.label not in (symbol, cmd["name"]):
            continue
        rows.append(row)
    return rows, settings, origin


def _commands(text, item, launches):
    if item.partial:
        return
    roots = list(item.commands())
    if len(roots) != 1:
        return
    symbol, cmd, proof = roots[0]
    if sum(isinstance(n, ast.FunctionDef) and n.name == symbol for n in item.tree.body) != 1:
        return
    if any(
        isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == symbol
        for n in ast.walk(item.tree)
    ):
        return
    if any(isinstance(n, ast.Call) and name(n.func).endswith(".add_command") for n in ast.walk(item.tree)):
        return
    click_schema.validate({"action": "help", "command": cmd})
    eligible, settings, origin = _eligible(item, symbol, cmd, launches)
    if "prog_name" in settings:
        return
    proof = [*proof, *item.proof, *origin]
    selected = list(_registration(text, item, symbol, cmd, eligible, proof))
    if selected:
        yield from selected
        return
    details = dict(item.variant or {})
    op = details.pop("operation", None)
    if (
        op == "legacy_callback"
        and not item.legacy_warning
        or item.legacy_warning
        and op != "legacy_callback"
    ):
        return
    if op == "nested_main":
        labels = _children(item, symbol)
        caller, target = details.pop("caller_fn"), details.pop("target_fn")
        require(caller in labels and target in labels)
        details["target"] = labels[target][0]
        eligible = [d for d in eligible if d.args and d.args[0] == labels[caller][0]]
    if op == "metavar" and not re.search(r"(?i)\bmetavar\b", text):
        return
    if op == "iterator" and not re.search(r"(?i)\b(?:iterator|generator|consumed|exhausted|order)\b", text):
        return
    if op == "version_option":
        prefix = settings.get("auto_envvar_prefix", "")
        require(prefix and re.search(r"(?i)env(?:ironment|var)", text))
        env = {d.options["env"].get(prefix + "_VERSION") for d in eligible if "env" in d.options}
        require(len(env) == 1 and None not in env)
        anchor = next(d for d in eligible if "env" in d.options)
        require(len(anchor.options["env"]) == 1 and anchor.assignments)
        # A shell export remains active for matching launches in the same
        # transcript, but not across a change of setup or another script.
        block = next((code for _, code in _blocks(text) if anchor.assignments[-1] in code), "")
        require(not re.search(r"(?m)^(?:\$ )?(?:unset|env |source |\. )", block))
        eligible = [
            replace(d, options={**d.options, "env": anchor.options["env"]}, assignments=anchor.assignments)
            for d in eligible
            if d.proof in block and text.find(d.proof, text.find(anchor.assignments[-1])) >= 0
        ]
    group = cmd.get("commands", [])
    if op is None and not (
        item.scalar_obj
        or item.legacy_print
        or any(c.get("dispatch") or "commands" in c for c in group)
        or any(_witness(row) for row in eligible)
    ):
        return
    for d in eligible:
        error = _witness(d)
        if op is None and group:
            labels = {c["name"] for c in group}
            if not labels.intersection(d.args) and not (
                item.scalar_obj and re.search(r"(?i)\bno such command\b", text)
            ):
                continue
        try:
            stdin, reply = prompt_answers(d, cmd)
        except ValueError:
            continue
        request = _request(cmd, d.args, {**d.options, **settings, **stdin})
        spec = contract(op, request=request, **details) if op else request
        evidence = [*proof, *d.assignments, d.proof, *reply]
        limit = _BRIEF.get(
            op,
            "Only parsed values, selected commands and Click output are observed. No application body runs.",
        )
        if not op and any(c.get("dispatch") for c in group):
            limit = "Checks the declared call between siblings using isolated environment variables. The entry script is matched by subcommand name. No application code runs."
        if item.scalar_obj:
            limit += " The unused application object is omitted."
            err = re.search(r"(?i)Error: No such command ['\"]([\w.-]+)['\"]", text)
            if not err or err[1] not in d.args:
                continue
            evidence.append(err[0])
        if item.legacy_print:
            limit += " Python 2 print statements are omitted."
        if op == "legacy_callback":
            warning = re.search(r"(?i)invoked legacy parameter callback", text)
            require(warning)
            evidence.append(warning[0])
        if error:
            evidence.append(error)
        yield case(spec, evidence, "Check " + shlex.join([d.label, *d.args])[:125], limit)

    if not eligible and item.legacy_print and not group and not op and cmd["params"]:
        empty = re.search(
            r"(?i)\b(?:run|invoke|call)(?:ning)? (?:it|the (?:script|command)) (?:without (?:any )?|with no )(?:parameters|arguments|args)\b",
            text,
        )
        if not empty or not any("default" in p["attrs"] for p in cmd["params"]):
            return
        if any(p["attrs"].get("prompt") for p in cmd["params"]):
            return
        yield case(
            {"action": "invoke", "command": cmd, "runner": {}, "argv": [], "invoke": settings},
            [*proof, empty[0]],
            "Read the declared defaults with no arguments",
            "Uses the stated empty argument list on Python 3. Python 2 print statements are omitted.",
        )


def _narrative(text):
    if re.search(r"(?m)^[ \t]*@\w+\.(?:group|command)\(", text):
        return
    # Two independent witnesses: the declared shape with one uppercase
    # parent argument, then an actual help request with its concrete value.
    shape = re.search(
        r"(?m)^[ \t]*(?:>[ \t]*|\x60)?([a-z][\w.-]*) ([a-z][\w.-]*) ([A-Z][A-Z0-9_]*) ([a-z][\w.-]*)\x60?[ \t]*\r?$",
        text,
    )
    if shape and re.search(r"(?i)\b(?:mandatory|required)\b", text) and re.search(r"(?i)\bmissing\b", text):
        for match in re.finditer(r"\b([\w.-]+) ([\w.-]+) ([\w.-]+) ([\w.-]+) --help\b", text):
            if (match[1], match[2]) != (shape[1], shape[2]) or match[3] == shape[3]:
                continue
            child = {"name": match[4], "attrs": {}, "params": []}
            arg = {"kind": "argument", "decls": [shape[3]], "attrs": {}}
            group = {"name": shape[2], "attrs": {}, "params": [arg], "commands": [child]}
            cmd = {"name": shape[1], "attrs": {}, "params": [], "commands": [group]}
            yield case(
                _request(cmd, match[0].split()[1:], {"prog_name": shape[1]}),
                [shape[0].strip(), match[0]],
                "Check the parent argument in subcommand help",
                "Uses the shown group path, one mandatory parent argument and the concrete child label. Omitted child parameters and application logic are excluded.",
            )
    target = re.search(r"@([A-Za-z]\w{0,62})\.(resultcallback|result_callback)(\(\))?(?![.\w(])", text)
    setting = re.search(r"\binvoke_without_command\s*=\s*True\b", text)
    if (
        target
        and setting
        and re.search(
            r"(?i)\b(?:without (?:having to )?(?:specify |specifying )?(?:a |any )?(?:sub)?command|no subcommand)\b",
            text,
        )
    ):
        if re.search(
            r"(?i)\b(?:not|never|isn.t|doesn.t) (?:being |get )?(?:called|executed|invoked)\b", text
        ):
            yield case(
                contract(
                    "result_callback",
                    name=target[1],
                    bare=not target[3],
                    legacy=target[2] == "resultcallback",
                ),
                [target[0], setting[0]],
                "Count result callback calls without a subcommand",
                "Uses the exact quoted decorator spelling on a minimal group. The application, logging and all handler bodies are omitted.",
            )
    spelling = re.search(r"@([A-Za-z]\w{0,62})\.command\b(?!\()[ \t]{0,8}\x60?[ \t]{0,8}without\b", text)
    launch = re.search(r"\x60([A-Za-z][\w.-]*) --help\x60", text)
    if (
        spelling
        and launch
        and re.search(r"(?i)\bsub-?commands?\b", text)
        and re.search(r"(?i)\b(?:not|didn.t|missing|doesn.t)\b", text)
    ):
        cmd = {"name": spelling[1], "attrs": {}, "commands": [], "params": []}
        yield case(
            contract(
                "registration",
                request=_request(cmd, ["--help"], {"prog_name": launch[1]}),
                symbol=None,
                bare=True,
            ),
            [spelling[0], launch[0]],
            "Check bare subcommand registration in --help",
            "A single fixed child stands in for the unlisted handlers. Tests whether the bare decorator registers it. Installation behavior is outside this check.",
        )
    if (
        "ctx.args" in text
        and re.search(r"(?i)\bleftover\b", text)
        and re.search(r"(?i)\b(?:top|root)\b", text)
    ):
        for m in re.finditer(
            r"\x60([a-z][\w.-]*) ([a-z][\w.-]*) (--[\w-]+) ([A-Za-z0-9_./:-]{1,90})\x60", text
        ):
            opt = {"kind": "option", "attrs": {}, "decls": [m[3]]}
            child = {"name": m[2], "attrs": {}, "params": [opt]}
            cmd = {"name": m[1], "attrs": {}, "commands": [child], "params": []}
            yield case(
                contract("root_args", request=_request(cmd, [m[2], m[3], m[4]], {"prog_name": m[1]})),
                [m[0], "ctx.args"],
                "Check leftover arguments at the root of " + m[1],
                "Models the displayed path as a group and one subcommand with one text option. Observes only the root context. No file or application is accessed.",
            )


def _read(text):
    yield from _narrative(text)
    candidates = []
    for pos, code in islice(_blocks(text), 20):
        if ("@" in code or "help_option_names" in code) and "def " in code and "click" in code:
            item = source(code, text)
            if item is not None:
                candidates.append((pos, item))
    if not candidates and "@" in text and "def " in text:
        item = source(text, text)
        if item is not None:
            candidates.append((0, item))
    launches = list(_launches(text))
    yield from group_transcripts(text, launches)
    for index, (start, item) in enumerate(candidates):
        try:
            yield from declarations(text, item)
        except ValueError:
            pass
        local = launches
        if len(candidates) > 1:
            end = candidates[index + 1][0] if index + 1 < len(candidates) else len(text)
            section = text[start + len(item.code) : end]
            local = [d for d in launches if d.proof in section]
        try:
            yield from contextual_help(text, item)
        except ValueError:
            pass
        try:
            if not launches:
                yield from omitted_defaults(text, item)
            if any(d.proof.startswith("#") for d in launches):
                yield from commented_invocations(item, launches)
        except ValueError:
            pass
        try:
            yield from projections(text, item, local)
        except ValueError:
            pass
        try:
            yield from _commands(text, item, local)
        except ValueError:
            pass


def _score(item):
    spec = item["spec"]
    if spec.get("invoke", {}).get("standalone_mode") is False and not spec.get("argv"):
        return 10
    if spec.get("operation") == "binding":
        keys = {click_schema.destination(p) for p in spec["params"]}
        return 10 if keys != set(spec["required"] + spec["optional"]) else 0
    if spec.get("operation") == "registration":
        return 8 if spec["request"]["argv"] == [spec["symbol"]] else 0
    return 10 if item["evidence"][-1].startswith("Error: ") else 0


def infer(text):
    if type(text) is not str or not 1 <= len(text) <= 32000 or "\0" in text:
        return []
    if feature_only(text) or _SKIP.search(text.strip().partition("\n")[0][:420]):
        return []
    if re.search(r"\b(?:COMP_WORDS|COMP_CWORD|PYTHONIOENCODING|_[A-Z0-9_]+_COMPLETE)\b", text):
        return []
    proposals = {}
    try:
        for candidate in _read(text):
            spec = candidate["spec"]
            target = click_fixture if spec["action"] == "contract" else click_schema
            try:
                target.validate(spec)
            except (ValueError, TypeError, OverflowError, KeyError):
                continue
            proof = candidate["evidence"]
            if (
                not proof
                or sum(map(len, proof)) > 1536
                or any(not line or line not in text for line in proof)
            ):
                continue
            key = json.dumps(spec, sort_keys=True)
            proposals.setdefault(key, candidate)
            if len(proposals) >= 16:
                break
    except (TypeError, KeyError, ValueError, AttributeError, IndexError, RecursionError, OverflowError):
        return []
    return sorted(proposals.values(), key=_score, reverse=True)[:4]
