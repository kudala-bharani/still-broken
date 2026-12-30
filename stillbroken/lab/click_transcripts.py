"""Extra shell displays and small, source-backed Click parser projections."""

from __future__ import annotations

import ast
import re
from dataclasses import replace

from .click_display import displays
from .click_patterns import _head, _path, _replaced, case, contract
from .click_syntax import Snippet, literal, name, require


def request(cmd, args, options):
    return {
        "action": "invoke",
        "script": True,
        "runner": {},
        "command": cmd,
        "argv": args,
        "invoke": options,
    }


_COMMENT = re.compile(r"^[ \t]*#[ \t]+(?=[>$%])")
_POSITION = re.compile(r"^(?:[A-Za-z]:\\[A-Za-z0-9 ._\\-]{0,120}>|[^\n$;|&<>]{1,132}\$[ \t]+)")
_MODULE = re.compile(r"^((?:[$%>] )?)(?:python|py)(?:[23](?:\.\d+)?)? +-m +([A-Za-z][\w.]{0,60})(?= |$)")
_CLOCK = re.compile(r"[ \t]{12,}[0-9.]+[KMGT] [0-9.]+ [0-2]?\d:[0-5]\d$")


def extra_launches(text):
    """Tokenize conventional prompts. The launcher is never executed.

    Only a recognizable clock/status display can be discarded at the right.
    A large visual gap on its own is ambiguous and remains unsupported.
    """
    lines = text.splitlines()
    for i, original in enumerate(lines):
        if len(original) > 512:
            continue
        row = _COMMENT.sub("", original.strip())
        row = _CLOCK.sub("", row)
        row = _POSITION.sub("$ ", row)
        row = _MODULE.sub(r"\1python \2", row)
        row = re.sub(r"^((?:[$%>] )?)python2(?:\.\d+)? ", r"\1python ", row)
        if " #" in row:
            head, _, _ = row.partition(" #")
            if not any(c in head for c in "'\"\\"):
                row = head.rstrip()
        if row == original.strip() or not row or row.startswith(("#", "Error:", "Usage:")):
            continue
        launch = list(displays(row))
        if len(launch) != 1 or launch[0].proof != row.strip():
            continue
        yield replace(launch[0], proof=original.strip(), following=lines[i + 1 : i + 8])


def _page(text):
    pages = {}
    for m in re.finditer(
        r"(?m)^Usage: ([a-zA-Z0-9_.-]+) \[OPTIONS\] COMMAND \[ARGS\]\.\.\.[ \t]*\r?$", text
    ):
        tail = text[m.end() : m.end() + 1650].splitlines()
        labels = []
        reading = False
        for line in tail:
            if line.strip() == "Commands:":
                reading = True
                continue
            if line.startswith(("Usage:", "Error:", chr(96) * 3, "~~~", "$")):
                break
            if reading:
                row = re.fullmatch(r"  ([A-Za-z0-9][\w.-]{0,45})(?: {2,}[^\n]{1,120})?", line.rstrip())
                if not row:
                    break
                labels.append((row[1], line))
        if not 1 <= len(labels) <= 8 or len(set(x for x, _ in labels)) != len(labels):
            continue
        if m[1] in pages and pages[m[1]][1] != labels:
            return None
        pages[m[1]] = (m[0].strip(), labels)
    if len(pages) == 1:
        label, (usage, children) = next(iter(pages.items()))
        return label, usage, children
    return None


def group_transcripts(text, launches):
    """A shown group page supplies names, never assumed arguments."""
    if "Commands:" not in text or re.search(r"(?m)^[ \t]*@\w+\.(?:command|group)", text):
        return
    first_seen = text.find("Usage:")
    expected = re.search(r"(?im)^#{1,5}[ \t]+(?:expected|desired) (?:output|behaviou?r)\b", text)
    if expected and 0 <= first_seen < expected.start():
        text = text[: expected.start()]
    page = _page(text)
    if not page:
        return
    label, usage, children = page
    names = [k for k, _ in children]
    group = {
        "name": label,
        "attrs": {},
        "params": [],
        "commands": [{"name": name, "attrs": {}, "params": []} for name in names],
    }
    rows = [d for d in launches if d.label == label and d.proof in text and "env" not in d.options]
    for d in rows:
        if len(d.args) != 2 or d.args[0] != "--help" or d.args[1] not in names:
            continue
        child = d.args[1]
        control = next((other for other in rows if other.args == [child, "--help"]), None)
        child_usage = "Usage: " + label + " " + child + " [OPTIONS]"
        if control and child_usage in text:
            for shown in (d, control):
                yield case(
                    request(group, shown.args, shown.options),
                    [usage, dict(children)[child], d.proof, control.proof, child_usage],
                    "Check where --help is handled for " + child,
                    "Uses only command labels from the displayed group. Compares which help page opens. Application options and descriptions are omitted.",
                )
    if not re.search(
        r"(?i)\b(?:no error|no exception|silent failure|unrecognized|unknown command)\b", text
    ):
        return
    for d in rows:
        if len(d.args) != 1 or not re.fullmatch(r"/[a-zA-Z][a-zA-Z0-9_-]{0,54}", d.args[0]):
            continue
        key = d.args[0][1:]
        control = next(
            (
                other
                for other in rows
                if other.args == [key] and any("No such command" in line for line in other.following)
            ),
            None,
        )
        if control and key not in names and usage in d.following:
            for shown in (d, control):
                yield case(
                    request(group, shown.args, shown.options),
                    [usage, *(line for _, line in children), d.proof, control.proof],
                    "Check group dispatch for " + shown.args[0],
                    "Command names come from the observed help page. Only unknown-command handling is compared. Right-hand terminal status and application options are excluded.",
                )


_LEVELS = {
    "logging.DEBUG": 10,
    "logging.INFO": 20,
    "logging.WARNING": 30,
    "logging.ERROR": 40,
    "logging.CRITICAL": 50,
}


class Projection(Snippet):
    """Read parse-relevant fields from a command whose body is out of scope."""

    def __post_init__(self):
        super().__post_init__()
        self.omitted_types = False
        self.level = None

    def parameter(self, node, **options):
        require(not options and isinstance(node, ast.Call))
        kept = []
        require(len({k.arg for k in node.keywords}) == len(node.keywords))
        for kw in node.keywords:
            value = kw.value
            if kw.arg == "type" and isinstance(value, ast.Call):
                file_type = (
                    self.click_name(value.func) == "File"
                    and len(value.args) <= 1
                    and not value.keywords
                    and all(literal(a) in ("r", "w", "rb", "wb") for a in value.args)
                )
                if _path(self, value) or file_type:
                    self.omitted_types = True
                    continue
            if kw.arg == "flag_value" and name(value) in _LEVELS:
                require(
                    "logging" in self.modules
                    and not any(
                        isinstance(n, ast.Name)
                        and isinstance(n.ctx, ast.Store)
                        and n.id == "logging"
                        or isinstance(n, ast.Attribute)
                        and isinstance(n.ctx, ast.Store)
                        and name(n) == name(value)
                        for n in ast.walk(self.tree)
                    )
                )
                require(self.level is None)
                self.level = name(value)
                kw = ast.keyword(arg="flag_value", value=ast.Constant(_LEVELS[self.level]))
            kept.append(kw)
        return super().parameter(_replaced(node, keywords=kept))

    def declaration(self, fn, parent=None, *, declaration_only=False):
        cmd, proof = super().declaration(fn, parent, declaration_only=True)
        require(not any("observe" in p or "observe_name" in p for p in cmd["params"]))
        head = "".join(self.lines[fn.decorator_list[0].lineno - 1 : fn.body[0].lineno - 1]).strip()
        if fn.lineno == fn.body[0].lineno:
            head = self.lines_for(fn.decorator_list[0], fn.body[0])
        if ast.get_docstring(fn):
            head = self.lines_for(fn.decorator_list[0], fn.body[0])
        return cmd, [*proof[:-1], head]


def _help_defaults(text, item):
    if not re.search(r"(?i)\b(?:default|show_default)\b", text.partition("\n")[0]):
        return
    if not re.search(r"(?i)\b(?:show|display|render|help|shown|printed|missing)\w*\b", text):
        return
    if "default_map" in text:
        return
    choices = []
    for fn in item.tree.body:
        if not isinstance(fn, ast.FunctionDef) or not fn.decorator_list:
            continue
        root = _head(fn.decorator_list[0])
        if not isinstance(root, ast.Attribute) or root.attr != "command":
            continue
        parent = None if item.click_name(root) == "command" else name(root.value)
        try:
            cmd, proof = item.declaration(fn, parent, declaration_only=True)
        except ValueError:
            continue
        if any("default" in p["attrs"] and p["attrs"].get("show_default") for p in cmd["params"]):
            choices.append((cmd, proof))
    if len(choices) == 1 and not (item.omitted_types or item.level):
        cmd, proof = choices[0]
        yield case(
            {"action": "help", "command": cmd},
            proof,
            "Render declared defaults in " + cmd["name"] + " help",
            "Renders help for the declaring command in isolation. No argument list, parent settings or code from the application is assumed.",
        )


def _error(d):
    for line in d.following:
        if line.strip().startswith(("$", ">", "%", chr(96) * 3, "~~~")):
            break
        if line.strip().startswith("Error: ") and len(line) <= 230:
            return line
    return ""


def _path_parser(text, item, launches, symbol, cmd, proof):
    """Test token association without constructing a filesystem converter."""
    main, settings, _ = item.entrypoint(symbol)
    require(main and not settings)
    require(
        all(
            not p["attrs"].get("prompt") and "default" not in p["attrs"]
            for p in cmd["params"]
            if p["kind"] == "argument"
        )
    )
    for row in launches:
        args = row.args
        if "env" in row.options:
            continue
        if not row.script and row.label not in (symbol, cmd["name"]):
            continue
        if args and (args == ["--help"] or args[-1] != "--help"):
            if "--" not in args and not (
                any(p["attrs"].get("nargs") == -1 for p in cmd["params"])
                and any(child["name"] in args for child in cmd.get("commands", []))
            ):
                continue
            if not re.search(
                r"(?i)\b(?:dispatch|argument|double[- ]dash|separator|consume|extra)\w*\b", text
            ):
                continue
            minimal = {**cmd, "commands": []} if "commands" in cmd else cmd
            yield case(
                {"action": "parse", "command": minimal, "argv": args},
                [*proof, row.proof],
                "Check token assignment in " + row.label,
                "Stops after the root parser, before dispatch. Path and file arguments are plain text. No files, converters or application code are accessed.",
            )
            continue
        if args and (len(args) != 2 or not any(c["name"] == args[0] for c in cmd.get("commands", []))):
            continue
        error = _error(row)
        missing = re.fullmatch(r"Error: Missing (option|argument) ['\"]([\w.-]+)['\"]\.?", error)
        if not missing or not any(line.startswith("Usage: " + row.label + " ") for line in row.following):
            continue
        if not any(
            p["kind"] == missing[1]
            and p["attrs"].get("required", p["kind"] == "argument")
            and any(label.casefold() == missing[2].casefold() for label in p["decls"])
            for p in cmd["params"]
        ):
            continue
        yield case(
            request(cmd, args, row.options),
            [*proof, row.proof, error],
            "Check the missing " + missing[1] + " in " + row.label,
            "The required input is missing before conversion. File and path fields are plain text, and application callbacks are omitted.",
        )


def projections(text, source, launches):
    if source.partial:
        return
    if "show_default" in source.code:
        yield from _help_defaults(text, Projection(source.code, source.tree))
    if not re.search(r"\b(?:Path|File|logging)\b", source.code):
        return
    item = Projection(source.code, source.tree)
    fns = [n for n in source.tree.body if isinstance(n, ast.FunctionDef) and n.decorator_list]
    require(
        fns
        and not any(
            isinstance(n, ast.Call) and name(n.func).endswith(".add_command") for n in source.tree.body
        )
    )
    roots = list(item.commands())
    require(len(roots) == 1)
    symbol, cmd, proof = roots[0]
    if item.omitted_types and not item.level:
        yield from _path_parser(text, item, launches, symbol, cmd, proof)
    elif item.level and not item.omitted_types and len(cmd["params"]) == 1:
        attrs = cmd["params"][0]["attrs"]
        require(attrs.get("is_flag") and attrs.get("envvar") and item.entrypoint(symbol)[:2] == (True, {}))
        for row in launches:
            if row.args or not row.script or attrs["envvar"] not in row.options.get("env", {}):
                continue
            statement = next(
                (
                    item.lines_for(n)
                    for n in item.tree.body
                    if isinstance(n, ast.Import)
                    and any(a.name == "logging" and not a.asname for a in n.names)
                ),
                None,
            )
            require(statement)
            yield case(
                request(cmd, [], row.options),
                [statement, *proof, *row.assignments, row.proof],
                "Check the flag value supplied through " + attrs["envvar"],
                "The standard logging constant is its documented integer. Only the isolated environment and parsed result are measured.",
            )


def commented_invocations(item, launches):
    """Associate commented terminal errors with their immediately preceding definition."""
    comments = [d for d in launches if d.proof.startswith("#") and d.script and d.proof in item.code]
    if not comments:
        return
    roots = list(item.commands())
    if not roots or len(roots) > 6:
        return
    for symbol, cmd, proof in roots:
        functions = [f for f in item.tree.body if isinstance(f, ast.FunctionDef) and f.name == symbol]
        if (
            len(functions) != 1
            or item.variant
            or item.partial
            or any(p["attrs"].get("prompt") for p in cmd["params"])
        ):
            continue
        fn = functions[0]
        if "commands" in cmd:
            # Only a conventional try/except around the root command, with
            # the extra mode explicit and the transcripts inside that block.
            if len(roots) != 1:
                continue
            for statements in item.entry_blocks():
                for statement in statements:
                    if (
                        not isinstance(statement, ast.Try)
                        or len(statement.body) != 1
                        or len(statement.handlers) != 1
                    ):
                        continue
                    caught = statement.handlers[0]
                    if (
                        item.click_name(caught.type) != "UsageError"
                        or statement.finalbody
                        or statement.orelse
                    ):
                        continue
                    invoke = statement.body[0]
                    if not isinstance(invoke, ast.Expr) or not isinstance(invoke.value, ast.Call):
                        continue
                    call = invoke.value
                    if name(call.func) != symbol or call.args or len(call.keywords) != 1:
                        continue
                    mode = call.keywords[0]
                    if mode.arg != "standalone_mode" or literal(mode.value) is not False:
                        continue
                    for d in comments:
                        if "env" in d.options or d.proof not in "".join(item.lines[caught.lineno - 1 :]):
                            continue
                        yield case(
                            request(cmd, d.args, {**d.options, "standalone_mode": False}),
                            [*proof, item.lines_for(invoke), d.proof],
                            "Check the group in non-standalone mode",
                            "The commented launch supplies argv. Observes the group exit or exception before the shown exception handler. No handler runs.",
                        )
            continue
        tail = []
        for line in item.lines[fn.end_lineno :]:
            if line.strip() and not line.strip().startswith("#"):
                break
            tail.append(line)
        local = "".join(tail)
        for d in extra_launches(local):
            if not d.proof.startswith("#") or not d.script or "env" in d.options:
                continue
            error = ""
            for line in d.following:
                if _COMMENT.match(line):
                    break
                if line.lstrip().startswith("# Error:"):
                    error = line
                    break
            if not error or error not in local:
                continue
            if not any(str(p["decls"][0]).lower().lstrip("-") in error.lower() for p in cmd["params"]):
                continue
            yield case(
                request(cmd, d.args, d.options),
                [*proof, d.proof, error],
                "Check the commented launch for " + symbol,
                "The quoted shell command and diagnostic immediately follow this definition. The module name is a label and no module is loaded.",
            )


def _public_settings(node):
    require(isinstance(node, ast.Call) and name(node.func) == "dict" and not node.args)
    fields = {k.arg: k.value for k in node.keywords}
    require(len(fields) == len(node.keywords) and "help_option_names" in fields)
    normalize = fields.pop("token_normalize_func", None)
    settings = {key: literal(expr) for key, expr in fields.items()}
    if normalize is not None:
        # Lowercasing cannot change these already lowercase, literal flags.
        require(isinstance(normalize, ast.Lambda) and len(normalize.args.args) == 1)
        call = normalize.body
        require(isinstance(call, ast.Call) and not call.args and not call.keywords)
        require(name(call.func) == normalize.args.args[0].arg + ".lower")
        require(all(type(n) is str and n.lower() == n for n in settings["help_option_names"]))
    return settings


def contextual_help(text, item):
    """Isolate standard help formatting from an opaque command loader."""
    if not re.search(r"(?i)\b(?:help|option)\w*\b", text.partition("\n")[0]):
        return
    if not re.search(r"(?i)\b(?:order|listed|newlines?|carriage return|wrapping)\b", text):
        return
    page = _page(text)
    if not page:
        return
    label, usage, _ = page
    for stmt in item.tree.body:
        if not isinstance(stmt, ast.Assign) or not isinstance(stmt.value, ast.Call):
            continue
        call = stmt.value
        bases = [n for n in item.tree.body if isinstance(n, ast.ClassDef) and n.name == name(call.func)]
        if len(bases) != 1 or call.args:
            continue
        owner = bases[0]
        if len(owner.bases) != 1 or item.click_name(owner.bases[0]) not in ("Group", "MultiCommand"):
            continue
        if any(
            not isinstance(m, ast.FunctionDef) or m.name not in ("list_commands", "get_command")
            for m in owner.body
        ):
            continue
        fields = {k.arg: k.value for k in call.keywords}
        if len(fields) != len(call.keywords) or fields.keys() != {"help", "context_settings"}:
            continue
        key = name(fields["context_settings"])
        require(key in item.bindings)
        source, _ = item.bindings[key]
        require(source.end_lineno < stmt.lineno)
        settings = _public_settings(source.value)
        names = settings["help_option_names"]
        row = next(
            (
                line
                for line in text.splitlines()
                if line.strip().startswith("-") and all(n in line for n in names)
            ),
            None,
        )
        require(row and len(names) > 1)
        cmd = {
            "name": label,
            "commands": [],
            "params": [],
            "attrs": {"context_settings": settings, "help": literal(fields["help"])},
        }
        yield case(
            contract("help_layout", command=cmd),
            [item.lines_for(source), item.lines_for(stmt), usage, row],
            "Check short and long help flag order and description wrapping",
            "Measures short versus long alias order only. Equally short aliases can change places between processes. Custom loaders, child lists and normalization are omitted.",
        )


def omitted_defaults(text, item):
    """Bind a named omission to an unambiguous option with a literal default."""
    omission = re.search(
        r"(?i)\b(?:if|when|with)\s+(?:the\s+)?(?:option\s+|flag\s+)?[\x60'\"]?(--?[\w-]+)[\x60'\"]?\s+"
        r"(?:(?:option|flag)\s+)?(?:(?:is|was)\s+)?(?:not (?:supplied|passed|given|set|specified)|omitted|absent|missing)\b",
        text,
    )
    if not omission or "default" not in text.lower() or "default_map" in text or item.partial:
        return
    roots = list(item.commands())
    require(len(roots) == 1 and not item.variant)
    symbol, command, proof = roots[0]
    require("commands" not in command and not command["attrs"].get("context_settings"))
    require(not item.entrypoint(symbol)[1])
    params = command["params"]
    require(len(params) == 1 and params[0]["kind"] == "option" and omission[1] in params[0]["decls"])
    p = params[0]
    require("default" in p["attrs"] and not p["attrs"].keys() & {"envvar", "prompt", "required"})
    require(p.keys() == {"kind", "decls", "attrs"})
    yield case(
        {"action": "invoke", "command": command, "runner": {}, "invoke": {}, "argv": []},
        [*proof, omission[0]],
        "Read the default when " + omission[1] + " is omitted",
        "The only declared option is explicitly omitted. Captures its parsed value without running the application's callback.",
    )
