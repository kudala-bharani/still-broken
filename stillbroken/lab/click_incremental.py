"""Supplemental Click checks based on independently established facts.

Use after the full-statement and public API readers abstain. A pasted
declaration does not on its own imply a launch, a default, or an error.
Bind the smallest supported observation to independent evidence before
sending any structured data to the worker.
"""

from __future__ import annotations

import ast
from collections import Counter
import json
import re

from . import click_fixture, click_introspection, click_schema
from .click_contracts import _launches
from .click_display import prompt_answers
from .click_extract import read
from .click_patterns import case, contract
from .click_rank import feature_only
from .click_syntax import _fields, literal, name, require
from .click_transcripts import request
from .click_witness import declaration, defaults, formatting, names, setup

_SKIP = re.compile(
    r"(?i)\b(?:completion|shell_complete|autocomplet\w*|windows|powershell|cython|"
    r"subprocess|process launch|encoding|tty|security|secret|password|credentials?|"
    r"shell expansion|exploit|malware|injection|COMP_WORDS|COMP_CWORD)\b"
)
_LABEL = r"[a-zA-Z0-9][\w.-]{0,62}"
_USAGE = re.compile(
    r"(?m)^[ \t]*Usage: ("
    + _LABEL
    + r"(?: "
    + _LABEL
    + r"){0,2}) \[OPTIONS\] ([A-Z][A-Z0-9_ -]{0,166})[ \t]*\r?$"
)
_MISSING = re.compile(r"Error: Missing argument ['\"]([A-Za-z]\w{0,62})['\"]\.?$")
_ERROR = re.compile(
    r"(?:Error|UsageError|BadParameter): (?:No such (?:option|command)|Invalid value|Missing (?:option|argument|command)|Got unexpected extra argument|Option [^\n]{1,85} requires|[^\n]{1,75} takes [0-9]+ values?)"
)
_AMBIGUOUS = re.compile(
    r"(?i)\b(?:conflict|collid|collision|same (?:name|destination)|overwrit|shadow|duplicate)"
)
_ENTRY = re.compile(r"(?i)\b(?:standalone_mode|SystemExit|sys\.exit|exit code|return value)\b")
_HELP = re.compile(r"(?i)(?:\bhelp\b|usage|default|metavar|wrapp|indent|newline)")


def _safe(h):
    return not (h.markers or h.paths or h.translations)


def _graph(doc):
    """Use only unique declarations and explicit group ownership."""
    headers = doc.headers
    if not headers or any(h.markers for h in headers):
        return None
    roots = [h for h in headers if h.parent is None]
    if len(roots) != 1 or len({h.symbol for h in headers}) != len(headers):
        return None
    by_symbol = {h.symbol: h for h in headers}
    if any(
        h.parent and (h.parent not in by_symbol or "commands" not in by_symbol[h.parent].command)
        for h in headers
    ):
        return None
    # Require an acyclic, bounded tree, not a partial view of the CLI.
    attached = []

    def attach(h, depth=0):
        require(depth <= 2)
        attached.append(h)
        cmd = h.command.copy()
        if "commands" in cmd:
            cmd["commands"] = [attach(c, depth + 1) for c in headers if c.parent == h.symbol]
        return cmd

    command = attach(roots[0])
    if len(attached) != len(headers):
        return None
    click_schema.validate({"action": "help", "command": command})
    return roots[0], command, [row for h in attached for row in h.proof]


def _all_calls(doc, h):
    for s in doc.calls:
        if h.symbol and name(s.node.func) in (h.symbol, h.symbol + ".main") and s.start >= h.end:
            yield s


def _python_entries(text, doc):
    """A literal list passed to main supplies argv; a bare call does not."""
    if doc.rejected or len(doc.headers) != 1:
        return
    h = doc.headers[0]
    if not _safe(h) or not h.decorated or h.parent or "commands" in h.command:
        return
    for s in _all_calls(doc, h):
        try:
            fields = _fields(s.node, ("args",))
            require("args" in fields and fields.keys() <= {"args", "standalone_mode"})
            argv = literal(fields.pop("args"))
            require(type(argv) in (list, tuple) and all(type(a) is str for a in argv))
            settings = {key: literal(value) for key, value in fields.items()}
            req = {
                "action": "invoke",
                "command": h.command,
                "runner": {},
                "argv": list(argv),
                "invoke": settings,
            }
            segment = text[s.end : s.end + 600]
            # Avoid attributing another interactive command's exception.
            segment = re.split(r"(?m)^(?:> )?(?:In \[\d+\]:|>>> )", segment, 1)[0]
            failure = re.search(
                r"(?:SystemExit: [0-9]{1,3}|(?:UsageError|BadParameter): [^\r\n]{1,176})", segment
            )
            proof = [*h.proof, s.proof, *([failure[0]] if failure else [])]
            if settings and _ENTRY.search(text) and (failure or "--help" in argv):
                yield case(
                    declaration("entry", request=req),
                    proof,
                    "Check whether " + h.symbol + " returns or exits for the shown arguments",
                    "Calls Click with the literal argument list and standalone mode. A fixed observer replaces the command body. Output from the application is excluded.",
                )
            elif (
                failure
                and _ERROR.match(failure[0])
                and not any(p["attrs"].get("prompt") for p in h.command["params"])
            ):
                yield case(
                    req,
                    proof,
                    "Check the shown argument list for " + h.symbol,
                    "Only the literal command arguments, parser diagnostics and parsed values are measured. The reported callback is excluded.",
                )
        except ValueError:
            continue


def _diagnostics(text, doc):
    """Corroborate an omitted operand using the usage and error together."""
    if doc.rejected or not re.search(
        r"(?i)usage|argument|wrapp|error message|metavar", text.partition("\n")[0]
    ):
        return
    for row in _USAGE.finditer(text):
        labels = row[1].split()
        shown = row[2].strip().split()
        if not shown:
            continue
        # Some terminals wrap long operand names over several physical lines.
        continued = []
        trailers = []
        error = None
        for line in text[row.end() : row.end() + 880].splitlines()[:16]:
            value = line.strip()
            if not value:
                continue
            if value.startswith("Try ") and row[1] + " --help" in value:
                trailers.append(line)
            elif re.fullmatch(r"[A-Z][A-Z0-9_-]*", value) and line.startswith(" "):
                continued.append(value)
                trailers.append(line)
            else:
                error = _MISSING.fullmatch(value)
                break
        if not error or error[1].upper() != shown[0]:
            continue
        proof = [row[0], *trailers, error[0]]
        if doc.headers:
            graph = _graph(doc)
            if not graph or not all(_safe(h) for h in doc.headers):
                continue
            root, cmd, quotes = graph
            if "commands" in cmd and len(labels) == 1:
                continue
            current = cmd
            for token in labels[1:]:
                choices = [
                    c
                    for c in current.get("commands", ())
                    if c["name"].replace("-", "_") == token.replace("-", "_")
                ]
                if len(choices) != 1 or current["params"] or current["attrs"]:
                    break
                current = choices[0]
                if current["name"] != token:
                    current["name"] = token
            else:
                required = [p for p in current["params"] if p["kind"] == "argument" and not p["attrs"]]
                operands = [p["decls"][0].upper() for p in required]
                if (
                    "commands" in current
                    or len(required) != len(current["params"])
                    or operands[: len(shown)] != shown
                ):
                    continue
                if "".join(operands[len(shown) :]) != "".join(continued):
                    continue
                proof = [*quotes, *proof]
                note = "The missing first operand establishes an empty positional list. Group spellings come from Usage. No extra flags or callback behavior are assumed."
                yield case(
                    request(cmd, labels[1:], {"prog_name": labels[0]}),
                    proof,
                    "Check the missing argument and usage for " + row[1],
                    note,
                )
        elif (
            len(shown) == 1
            and error[1].islower()
            and not continued
            and trailers
            and not re.search(r"(?m)^[ \t]*@|click\.(?:Option|Argument|command|argument|option)\(", text)
        ):
            # No declaration is available. Restrict this reconstruction to
            # one simple operand, independently named in both output lines.
            cmd = {
                "name": labels[-1],
                "attrs": {},
                "params": [{"kind": "argument", "decls": [error[1]], "attrs": {}}],
            }
            for label in reversed(labels[:-1]):
                cmd = {"name": label, "params": [], "attrs": {}, "commands": [cmd]}
            yield case(
                request(cmd, labels[1:], {"prog_name": labels[0]}),
                proof,
                "Check how Click spells the missing " + shown[0] + " argument",
                "A minimal command uses the displayed command path and one required argument named in the error. The original declaration, options and application are unknown.",
            )


def _flag(p, argv):
    if p["kind"] != "option":
        return False
    for d in p["decls"]:
        if not d.startswith("-"):
            continue
        for f in d.split("/"):
            if any(a.partition("=")[0] == f or len(f) == 2 and a.startswith(f) for a in argv):
                return True
    return False


def _selected(cmd, args):
    selected = [cmd]
    rest = args
    while selected[-1].get("commands"):
        children = [c for c in selected[-1]["commands"] if c["name"] in rest]
        if len(children) != 1:
            break
        selected.append(children[0])
        rest = rest[rest.index(children[0]["name"]) + 1 :]
    return selected


def _answers(row, cmd, settings):
    # A supplied short option (-n12), explicit envvar or a confirmed
    # auto-env value can suppress an otherwise required prompt. The actual
    # command retains all prompt settings for the worker.
    env = row.options.get("env", {})
    prefix = settings.get("auto_envvar_prefix") or cmd["attrs"].get("context_settings", {}).get(
        "auto_envvar_prefix"
    )
    pending = []
    for level in _selected(cmd, row.args):
        for p in level["params"]:
            if not p["attrs"].get("prompt") or _flag(p, row.args):
                continue
            keys = p["attrs"].get("envvar", [])
            keys = keys if type(keys) is list else [keys]
            if (
                prefix
                and click_schema.destination(p)
                and level is cmd
                and p["attrs"].get("allow_from_autoenv", True)
            ):
                keys = [*keys, prefix + "_" + click_schema.destination(p).upper()]
            if not any(env.get(k) for k in keys):
                pending.append(p)
    return prompt_answers(row, {"params": pending, "attrs": cmd["attrs"]})


def _launches_for(text, doc):
    graph = _graph(doc)
    if not graph:
        return
    root, cmd, proof = graph
    if doc.rejected and min(doc.rejected) < max(h.end for h in doc.headers):
        return
    if any(h.markers or h.translations for h in doc.headers):
        return
    if any(name(s.node.func).endswith(".add_command") for s in doc.calls):
        return
    calls = list(_all_calls(doc, root))
    if len(calls) > 1:
        return
    settings = {}
    if calls:
        fields = _fields(calls[0].node)
        require(fields.keys() <= {"auto_envvar_prefix", "obj", "default_map"})
        settings = {k: literal(v) for k, v in fields.items()}
        proof = [*proof, calls[0].proof]
    launches = list(_launches(text[: min(doc.rejected)] if doc.rejected else text))
    scripts = {d.label for d in launches if d.script}
    subject = text.strip().partition("\n")[0][:300]
    opaque = any(h.paths for h in doc.headers)
    prompt_evidence = False
    for row in launches:
        try:
            _, lines = _answers(row, cmd, settings)
            if lines:
                prompt_evidence = True
                break
        except ValueError:
            pass
    for row in launches:
        if not (
            row.label in (root.symbol, cmd["name"])
            or row.script
            and scripts == {row.label}
            or any(r.strip().startswith("Usage: " + row.label + " ") for r in row.following[:3])
        ):
            continue
        if not row.script and row.proof == row.label:
            continue
        selected = _selected(cmd, row.args)
        params = [p for level in selected for p in level["params"]]
        keys = Counter(click_schema.destination(p) for p in params)
        collision = any(
            key
            and count > 1
            and {p["kind"] for p in params if click_schema.destination(p) == key} == {"option", "argument"}
            and any(_flag(p, row.args) and click_schema.destination(p) == key for p in params)
            for key, count in keys.items()
        )
        hits = any(_flag(p, row.args) for p in params)
        shown = [*proof, *row.assignments, row.proof]
        if (
            collision
            and _AMBIGUOUS.search(subject)
            and len(selected) == 1
            and "env" not in row.options
            and not settings
        ):
            note = "Stops at Click’s parser to inspect the shared destination. No signature, output or application code is tested."
            if opaque:
                note += " Path and file arguments are opaque strings. Shell expansion and filesystem checks are omitted."
            yield case(
                {"action": "parse", "command": cmd, "argv": row.args},
                shown,
                "Check the option and argument sharing a destination",
                note,
            )
            continue
        if opaque:
            continue
        # A bare fragment without a command and no matching option cannot
        # establish a launch. A different application may share a filename.
        if not root.symbol and not hits:
            continue
        if not (hits or calls or row.label in (root.symbol, cmd["name"]) or len(selected) > 1):
            continue
        try:
            answers, quotes = _answers(row, cmd, settings)
        except ValueError:
            continue
        shown.extend(quotes)
        error = None
        for line in row.following:
            # Do not attach the next launch's diagnostics to an earlier
            # successful command, even if the later prompt is unsupported.
            clean = line.strip()
            if (
                not clean
                or line in quotes
                or clean.startswith("Usage: " + row.label + " ")
                or (clean.startswith("Try ") and row.label in clean and "help" in clean)
            ):
                continue
            if _ERROR.match(clean) and len(line) < 240:
                error = line
            break
        active_prompt = any(p["attrs"].get("prompt") for p in params)
        if error:
            shown.append(error)
            title = "Check the reported parser error for " + row.label
        elif (
            active_prompt
            and prompt_evidence
            and re.search(r"(?i)\b(?:prompt\w*|multiple|split|input)\b", subject)
            and (quotes or hits or row.options.get("env"))
        ):
            title = (
                "Check how "
                + row.label
                + " reads the "
                + ("prompt" if quotes else "environment" if "env" in row.options else "supplied options")
            )
        elif (
            "--help" in row.args
            and _HELP.search(subject)
            and row.following
            and row.following[0].strip().startswith("Usage: " + row.label + " ")
            and not any(h.bare for h in doc.headers)
        ):
            title = "Render the displayed help for " + row.label
        else:
            continue
        note = "Uses the displayed arguments and declarations only. The Python bodies, docstrings and application output are excluded."
        if any(h.bare for h in doc.headers):
            note += " Tests the declared parameters independently of bare decorator support."
        if not root.symbol or not root.decorated:
            note += " The parameter fragment is attached to a neutral command."
        yield case(request(cmd, row.args, {**row.options, **settings, **answers}), shown, title, note)


def _nested_call(text, doc):
    """Recognize a direct, zero-argument call between registered siblings."""
    if (
        doc.rejected
        or len(doc.headers) != 2
        or not all(
            _safe(h) and h.symbol and h.automatic and not h.parent and "commands" not in h.command
            for h in doc.headers
        )
    ):
        return
    registrations = []
    for s in doc.calls:
        if name(s.node.func).endswith(".add_command"):
            require(len(s.node.args) == 1 and not s.node.keywords and isinstance(s.node.args[0], ast.Name))
            registrations.append((name(s.node.func).split(".")[0], s.node.args[0].id, s.proof))
    require(
        len(registrations) == 2 and {key for _, key, _ in registrations} == {h.symbol for h in doc.headers}
    )
    require(registrations[0][0] == registrations[1][0])
    parent = registrations[0][0]
    entries = [s for s in doc.calls if name(s.node.func) == parent]
    require(len(entries) == 1 and not entries[0].node.args and not entries[0].node.keywords)
    for caller, callee in (doc.headers, doc.headers[::-1]):
        lines = text[caller.end : caller.end + 340].splitlines()
        if (
            not lines
            or not lines[0].startswith((" ", "\t"))
            or lines[0].strip() not in (callee.symbol + "()", "return " + callee.symbol + "()")
        ):
            continue
        if len(lines) > 1 and lines[1].strip() and lines[1].startswith((" ", "\t")):
            continue
        token = caller.command["name"]
        diagnostic = "Error: Got unexpected extra argument (" + token + ")"
        if diagnostic not in text:
            continue
        for usage in re.finditer(r"(?m)^Usage: (" + _LABEL + r") \[OPTIONS\][ \t]*\r?$", text):
            launch = usage[1] + " " + token
            if not any(
                m[1] == launch
                for m in re.finditer(r"(?<![\w.-])(?=(" + _LABEL + r" " + _LABEL + r")(?![\w.-]))", text)
            ):
                continue
            group = {
                "name": parent,
                "attrs": {},
                "params": [],
                "commands": [h.command for h in doc.headers],
            }
            req = request(group, [token], {"prog_name": usage[1]})
            spec = contract("nested_main", request=req, target=callee.command["name"])
            proof = [
                *caller.proof,
                lines[0].strip(),
                *callee.proof,
                *(r[2] for r in registrations),
                entries[0].proof,
                launch,
                usage[0],
                diagnostic,
            ]
            yield case(
                spec,
                proof,
                "Check the arguments seen by the nested command " + callee.symbol,
                "The two registrations supply a neutral group. A fixed sibling call receives the original argument again. Neither Python body runs.",
            )


def _score(item):
    spec = item["spec"]
    if spec.get("operation") == "entry" and "--help" in spec["request"]["argv"]:
        return 6
    options = spec.get("invoke", {})
    if "input" in options:
        return 5
    if any(p.startswith("Error:") for p in item["evidence"]):
        return 4
    if "env" in options:
        return 3
    return 1


def infer(text):
    if type(text) is not str or not 1 <= len(text) <= 32000 or "\0" in text:
        return []
    if (
        feature_only(text)
        or _SKIP.search(text)
        or re.match(r"(?i)^(?:\[?feature\b|proposal:|docs?\b)", text.strip())
    ):
        return []
    if not any(token in text for token in ("@", "Usage:", "Option", "Argument")):
        return []
    try:
        doc = read(text)
    except (ValueError, RecursionError, OverflowError):
        return []
    cases = []
    seen = set()
    for extract in (
        names,
        setup,
        formatting,
        _python_entries,
        _nested_call,
        _diagnostics,
        _launches_for,
        defaults,
    ):
        try:
            for item in extract(text, doc):
                spec = item["spec"]
                quotes = item["evidence"]
                if sum(map(len, quotes)) > 1536 or not all(q and q in text for q in quotes):
                    continue
                try:
                    adapter = {"declaration": click_introspection, "contract": click_fixture}.get(
                        spec["action"], click_schema
                    )
                    adapter.validate(spec)
                    key = json.dumps(spec, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                    if key in seen or len(key.encode("utf-8")) > 4096:
                        continue
                except (
                    TypeError,
                    ValueError,
                    AttributeError,
                    KeyError,
                    RecursionError,
                    OverflowError,
                    IndexError,
                ):
                    continue
                seen.add(key)
                cases.append(item)
                if len(cases) >= 32:
                    break
        except (ValueError, RecursionError, OverflowError):
            continue
        if len(cases) >= 32:
            break
    return sorted(cases, key=_score, reverse=True)[:4]
