"""Read literal operations, scopes and public API transcripts without running Python."""

from __future__ import annotations

import ast
import re
import textwrap

from . import click_progress, click_public_read as public
from .click_public import _ERRORS, validate as validate_public
from .click_rank import feature_only
from .click_syntax import require

_FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})[ \t]*([\w+-]*)[ \t]*")
_PROMPT = re.compile(r"^[ \t]*(>>>|In \[\d{1,5}\]:|\.{3}:?)(?: |$)(.*)$")
_SYSTEM = {"sys": {"stdout", "stderr"}, "logging": {"StreamHandler"}, "csv": {"writer"}, "time": {"sleep"}}
_CONVERTERS = {"boolean": "BOOL", "integer": "INT", "float": "FLOAT", "uuid": "UUID"}


def _blocks(text):
    """Normalize Markdown headers and interactive prompts, keeping the original proof."""
    lines, marker, language, fenced = [], "", "", False
    for row in text.splitlines(keepends=True):
        if marker:
            if row.strip() == marker:
                if language in ("", "python", "py", "python3", "py3", "pycon", "ipython"):
                    yield "".join(lines)
                marker = ""
            else:
                lines.append(row)
        elif match := _FENCE.fullmatch(row.rstrip("\r\n")):
            marker, language = match[1], match[2].lower()
            lines, fenced = [], True
    if not fenced:
        yield from public._blocks(text)


def _python(block):
    source = textwrap.dedent(block.strip("\r\n"))
    rows = source.splitlines()
    if rows and (first := _PROMPT.match(rows[0])) and not first[1].startswith("..."):
        source = "\n".join(match[2] for row in rows if (match := _PROMPT.match(row)))
    return re.sub(r"(?m)^([ \t]*)…[ \t]*$", r"\1...", source)


def _case(function, summary, limit, evidence, **data):
    return {
        "spec": {"action": "observation", "function": function, **data},
        "summary": summary,
        "limit": limit,
        "evidence": list(dict.fromkeys(evidence)),
    }


def _conversion(text):
    # The separator after the option and the separator before "is" are
    # syntax. Additional whitespace between them belongs to the input.
    for row in text.splitlines():
        match = re.fullmatch(
            r"[ \t]*(?:Error: )?Invalid value(?: for [^:\r\n]{1,96})?: "
            r"(.{1,132}) is not a valid (boolean|integer|float|UUID)\.?[ \t]*",
            row,
        )
        if not match:
            continue
        value, kind = match.groups()
        if value.startswith(("'", '"')):
            try:
                parsed = public._parse(value).body
                require(len(parsed) == 1 and isinstance(parsed[0], ast.Expr))
                expr = parsed[0].value
                require(isinstance(expr, ast.Constant) and type(expr.value) is str)
                value = expr.value
            except public._BAD:
                continue
        elif not re.fullmatch(r"[ \t]*[A-Za-z0-9._+-]+[ \t]*", value):
            continue
        # A converter diagnosis alone is not enough when the problem is
        # parsing a command, printing a message or a platform interaction.
        if not re.search(
            r"(?i)\b(?:convert\w*|accept\w*|reject\w*|valid values?|trailing|leading|whitespace)\b", text
        ):
            continue
        if re.search(r"(?i)\b(?:windows|powershell|cygwin)\b", text) and value.strip() == value:
            continue
        symbol = _CONVERTERS[kind.lower()]
        yield public._case(
            "type_method",
            f"Convert the exact value rejected by click.{symbol}",
            "Uses only the value in the typed diagnostic, preserving blanks. Does not set environment variables, parse command options or simulate the host shell.",
            [row.strip()],
            symbol=symbol,
            args=[],
            kwargs={},
            method="convert",
            arguments=[value, None, None],
            named={},
        )


def _missing_message(text):
    title = text.strip().partition("\n")[0]
    names = set(re.findall(r"\b[A-Z]\w+\b", title)) & _ERRORS.keys()
    if len(names) != 1:
        return
    name = next(iter(names))
    if _ERRORS[name][0] != "message":
        return
    omission = re.search(
        r"(?i)\b(?:no|without|missing|omitted) `?message`?(?: (?:argument|passed|supplied))?\b", text
    )
    failure = re.search(
        r"(?i)\b(?:unprintable|stringif(?:y|ying|ication)|__str__ returned non-string)\b", text
    )
    empty = re.search(r"(?i)\bmessage`?[^.\n]{1,44}\bNone\b", text)
    if not (omission and failure and empty and ("str(" in text or "__str__" in text)):
        return
    if re.search(r"\b" + name + r"\(\s*[^)\s]", text):
        return
    yield public._case(
        "exception",
        "Stringify " + name + " without a message",
        "Calls str on the named exception with the reported omitted message. Does not run the command that originally raised it.",
        [title, omission[0], empty[0], failure[0]],
        symbol="exceptions." + name,
        args=[],
        kwargs={},
        display="str",
    )


class Example(public.Reader):
    """One namespace for literal bindings and closed, named library operations."""

    def __init__(self, block):
        source = _python(block)
        super().__init__(source, public._parse(source))
        self.original = block.strip()
        for name in _SYSTEM:
            if name not in self.names:
                self.modules.setdefault(name, name)

    def _imports(self, stmt):
        require(
            all(
                (item.asname or item.name) not in ("print", "str", "repr", "next", "range")
                for item in stmt.names
            )
        )
        if isinstance(stmt, ast.ImportFrom) and stmt.module == "click.formatting":
            require(not stmt.level)
            for item in stmt.names:
                alias = item.asname or item.name
                require(item.name == "HelpFormatter" and self.unbound(alias))
                self.names[alias] = "formatting.HelpFormatter"
        elif isinstance(stmt, ast.ImportFrom) and stmt.module in _SYSTEM:
            require(not stmt.level)
            for item in stmt.names:
                alias = item.asname or item.name
                require(item.name in _SYSTEM[stmt.module] and self.unbound(alias))
                self.names[alias] = stmt.module + "." + item.name
        elif isinstance(stmt, ast.Import):
            for item in stmt.names:
                if item.name == "click.formatting":
                    if item.asname:
                        require(self.unbound(item.asname))
                        self.modules[item.asname] = "formatting"
                elif item.name in _SYSTEM:
                    alias = item.asname or item.name
                    require(self.unbound(alias))
                    self.modules[alias] = item.name
                else:
                    super()._imports(ast.Import(names=[item]))
        else:
            super()._imports(stmt)

    def unbound(self, key):
        return all(key not in names for names in (self.names, self.modules, self.values, self.objects))

    def case(self, function, summary, limit, **data):
        return _case(function, summary, limit, [self.original], **data)

    def observations(self):
        """Re-use the public grammar for ordered reads of one or more immutable bindings."""
        body = self.body
        readings = []
        for stmt in body:
            if isinstance(stmt, ast.Assign):
                self.bind(stmt)
                continue
            require(isinstance(stmt, ast.Expr))
            expression = stmt.value
            if (
                isinstance(expression, ast.Call)
                and isinstance(expression.func, ast.Name)
                and expression.func.id == "print"
                and len(expression.args) == 1
                and not expression.keywords
                and isinstance(expression.args[0], ast.Call)
            ):
                inner = expression.args[0]
                if isinstance(inner.func, ast.Name) and inner.func.id in ("repr", "str"):
                    stmt = ast.copy_location(ast.Expr(value=inner), inner)
            self.body = [stmt]
            try:
                case = self.simple()
            finally:
                self.body = body
            spec = case["spec"]
            require(spec["function"] in ("exception", "member", "type_method"))
            validate_public(spec)
            case["evidence"] = [self.original]
            readings.append(case)
        # Reject a partial interpretation if a later operation is unsupported.
        return readings

    def formatter(self):
        require(len(self.body) >= 3)
        first, *body, last = self.body
        require(
            isinstance(first, ast.Assign)
            and len(first.targets) == 1
            and isinstance(first.targets[0], ast.Name)
        )
        key = first.targets[0].id
        require(self.unbound(key) and isinstance(first.value, ast.Call))
        require(self.symbol(first.value.func) in ("HelpFormatter", "formatting.HelpFormatter"))
        args, opts = self.arguments(first.value)
        require(not args and opts.keys() <= {"width", "indent_increment"} and "width" in opts)
        require(isinstance(last, (ast.Expr, ast.Assign)))
        end = last.value
        if isinstance(end, ast.Call) and isinstance(end.func, ast.Name) and end.func.id == "print":
            require(len(end.args) == 1 and not end.keywords)
            end = end.args[0]

        def operation(call):
            require(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute))
            require(isinstance(call.func.value, ast.Name) and call.func.value.id == key)
            method = call.func.attr
            args, kwargs = self.arguments(call)
            fields = {
                "write_dl": ("rows", "col_max", "col_spacing"),
                "write_usage": ("prog", "args", "prefix"),
            }
            for field in fields.get(method, ())[len(args) :]:
                if field not in kwargs:
                    break
                args.append(kwargs.pop(field))
            require(not kwargs)
            if method == "write_dl" and args:
                require(type(args[0]) in (tuple, list) and all(type(pair) is tuple for pair in args[0]))
                args[0] = [list(pair) for pair in args[0]]
            return [method, *args]

        def read(stmts):
            for statement in stmts:
                if isinstance(statement, ast.With):
                    require(len(statement.items) == 1 and statement.items[0].optional_vars is None)
                    context = operation(statement.items[0].context_expr)
                    require(context[0] in ("section", "indentation"))
                    yield context
                    yield from read(statement.body)
                    yield ["end"]
                else:
                    require(isinstance(statement, ast.Expr))
                    call = operation(statement.value)
                    require(call[0] not in ("section", "indentation", "end"))
                    yield call

        require(operation(end) == ["getvalue"])
        return self.case(
            "help_format",
            "Render the stated HelpFormatter writes",
            "Uses the specified width and records getvalue() in memory. No terminal or application command is involved.",
            width=opts["width"],
            indent=opts.get("indent_increment", 2),
            writes=list(read(body)),
        )

    def _command(self):
        defs = [stmt for stmt in self.body if isinstance(stmt, ast.FunctionDef)]
        require(len(defs) == 1 and len(self.body) <= 2)
        command = defs[0]
        args = command.args
        require(
            not args.posonlyargs
            and not args.kwonlyargs
            and not args.defaults
            and args.vararg is None
            and args.kwarg is None
        )
        require(self.body[0] is command and command.decorator_list)
        if len(self.body) == 2:
            guard = self.body[1]
            require(isinstance(guard, ast.If) and len(guard.body) == 1 and not guard.orelse)
            require(isinstance(guard.test, ast.Compare) and isinstance(guard.test.left, ast.Name))
            require(
                guard.test.left.id == "__name__"
                and len(guard.test.ops) == 1
                and isinstance(guard.test.ops[0], ast.Eq)
            )
            require(self.data(guard.test.comparators[0]) == "__main__")
            expr = guard.body[0]
            require(isinstance(expr, ast.Expr) and isinstance(expr.value, ast.Call))
            require(isinstance(expr.value.func, ast.Name) and expr.value.func.id == command.name)
            require(not expr.value.args and not expr.value.keywords)
        decorator = command.decorator_list[0]
        if isinstance(decorator, ast.Call):
            require(not decorator.args and not decorator.keywords)
            decorator = decorator.func
        require(self.symbol(decorator) in ("group", "command"))
        return command

    def context(self):
        if self.body and isinstance(self.body[0], ast.FunctionDef):
            cmd = self._command()
            require(len(cmd.decorator_list) == 2 and self.symbol(cmd.decorator_list[1]) == "pass_context")
            require(len(cmd.args.args) == 1 and len(cmd.body) == 1)
            stmt, key = cmd.body[0], cmd.args.args[0].arg
        else:
            require(len(self.body) == 2)
            self.bind(self.body[0])
            require(len(self.objects) == 1)
            key = next(iter(self.objects))
            require(self.objects[key]["symbol"] in ("Context", "core.Context"))
            stmt = self.body[1]
        require(isinstance(stmt, ast.Assign) and len(stmt.targets) == 1)
        target = stmt.targets[0]
        require(isinstance(target, ast.Attribute) and target.attr == "command_path")
        require(isinstance(target.value, ast.Name) and target.value.id == key)
        return self.case(
            "set_command_path",
            "Assign the reported Context.command_path",
            "Checks assignment on a fresh Context around an inert command. It does not launch a script or render help.",
            value=self.data(stmt.value),
        )

    def raised(self):
        cmd = self._command()
        decorator = cmd.decorator_list[0]
        require(self.symbol(decorator.func if isinstance(decorator, ast.Call) else decorator) == "command")
        require(len(cmd.decorator_list) == 1 and not cmd.args.args)
        *setup, last = cmd.body
        require(isinstance(last, ast.Raise) and last.cause is None)
        notes = []
        if setup:
            self.bind(setup[0])
            require(isinstance(last.exc, ast.Name) and last.exc.id in self.objects)
            for stmt in setup[1:]:
                require(isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call))
                call = stmt.value
                require(isinstance(call.func, ast.Attribute) and call.func.attr == "add_note")
                require(isinstance(call.func.value, ast.Name) and call.func.value.id == last.exc.id)
                require(len(call.args) == 1 and not call.keywords)
                notes.append(self.data(call.args[0]))
        error = self.instance(last.exc)
        require(error["symbol"].rpartition(".")[2] in _ERRORS)
        return self.case(
            "raise_error",
            "Observe CLI output when raising " + error["symbol"],
            "An inert command raises the named Click error with the stated arguments and any literal notes. Captures the runner's output and exit status.",
            error=error,
            notes=notes,
        )


def _method(call, name):
    return isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == name


def _invocations(reader, title):
    # Only inspect direct calls in test or launch functions. A test fixture
    # argument needs an independent CliRunner witness in the heading.
    scopes = [(reader.body, set())] + [
        (n.body, {arg.arg for arg in n.args.args}) for n in reader.body if isinstance(n, ast.FunctionDef)
    ]
    for body, params in scopes:
        aliases = {}
        for stmt in body:
            if not isinstance(stmt, (ast.Expr, ast.Assign)) or not isinstance(stmt.value, ast.Call):
                continue
            call = stmt.value
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                aliases[stmt.targets[0].id] = call
            if not _method(call, "invoke") or not call.args:
                continue
            owner = call.func.value
            if isinstance(owner, ast.Name):
                owner = aliases.get(owner.id)
            if owner is None:
                if call.func.value.id not in params or "clirunner" not in title.lower():
                    continue
            elif not (
                isinstance(owner, ast.Call)
                and reader.symbol(owner.func) == "testing.CliRunner"
                and not owner.args
                and not owner.keywords
            ):
                continue
            if any(k.arg not in ("color", "mix_stderr", "args") for k in call.keywords):
                continue
            flags = {k.arg: reader.data(k.value) for k in call.keywords if k.arg != "args"}
            proof = [reader.span(call)]
            if owner is not None:
                proof.insert(0, reader.span(owner))
            else:
                proof.insert(0, title)
            yield call.args[0], flags, proof


def _log_targets(examples):
    result = {}
    for reader in examples:
        for stmt in reader.body:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                op = stmt.value.func
                if (
                    isinstance(op, ast.Attribute)
                    and isinstance(op.value, ast.Name)
                    and op.attr
                    in ("log", "info", "warn", "warning", "debug", "error", "critical", "exception")
                ):
                    result[op.value.id] = reader.span(op)
    return result


def _stream_writer(reader, log_targets):
    bindings = {
        key: (value[4:], []) for key, value in reader.names.items() if value in ("sys.stdout", "sys.stderr")
    }
    for stmt in reader.body:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            key = stmt.targets[0].id
            require(key not in bindings and key not in reader.modules)
            symbol = reader.symbol(stmt.value)
            if symbol in ("sys.stdout", "sys.stderr"):
                bindings[key] = symbol[4:], [reader.span(stmt)]
        if isinstance(stmt, ast.Expr) and _method(stmt.value, "addHandler") and len(stmt.value.args) == 1:
            handler = stmt.value.args[0]
            if isinstance(handler, ast.Call) and reader.symbol(handler.func) == "logging.StreamHandler":
                require(len(handler.args) == 1 and not handler.keywords)
                stream = reader.symbol(handler.args[0])
                require(stream in ("sys.stdout", "sys.stderr"))
                owner = stmt.value.func.value
                require(isinstance(owner, ast.Name) and owner.id in log_targets)
                yield None, stream[4:], {"kind": "handler"}, [reader.span(stmt), log_targets[owner.id]]
    for command in reader.body:
        if not isinstance(command, ast.FunctionDef) or len(command.decorator_list) != 1:
            continue
        decorator = command.decorator_list[0]
        if isinstance(decorator, ast.Call):
            if decorator.args or decorator.keywords:
                continue
            decorator = decorator.func
        if reader.symbol(decorator) != "command" or command.args.args:
            continue
        if len(command.body) == 1:
            stmt = command.body[0]
            if not isinstance(stmt, ast.Expr) or not _method(stmt.value, "write"):
                continue
            ref = stmt.value.func.value
            require(isinstance(ref, ast.Name) and ref.id in bindings)
            require(len(stmt.value.args) == 1 and not stmt.value.keywords)
            require(type(reader.data(stmt.value.args[0])) is str)
            channel, proof = bindings[ref.id]
            yield command.name, channel, {"kind": "stream"}, [*proof, reader.span(command)]
        elif len(command.body) == 2:
            first, second = command.body
            if not (
                isinstance(first, ast.Assign)
                and isinstance(first.value, ast.Call)
                and reader.symbol(first.value.func) == "csv.writer"
            ):
                continue
            require(len(first.targets) == 1 and isinstance(first.targets[0], ast.Name))
            writer = first.value
            require(len(writer.args) == 1 and isinstance(writer.args[0], ast.Name))
            channel, proof = bindings[writer.args[0].id]
            require(all(k.arg == "delimiter" for k in writer.keywords) and len(writer.keywords) <= 1)
            delimiter = reader.data(writer.keywords[0].value) if writer.keywords else ","
            require(isinstance(second, ast.Expr) and _method(second.value, "writerow"))
            call = second.value
            require(isinstance(call.func.value, ast.Name) and call.func.value.id == first.targets[0].id)
            require(not call.keywords and len(call.args) == 1)
            row = reader.data(call.args[0])
            require(type(row) in (list, tuple))
            yield (
                command.name,
                channel,
                {"kind": "csv", "delimiter": delimiter, "row": list(row)},
                [*proof, reader.span(command)],
            )


def _dispatch(reader, target, flags, proof):
    require(isinstance(target, ast.Name) and not flags)
    (command,) = [n for n in reader.body if isinstance(n, ast.FunctionDef) and n.name == target.id]
    (decorator,) = command.decorator_list
    require(isinstance(decorator, ast.Call) and not decorator.args and len(decorator.keywords) == 1)
    cls = decorator.keywords[0]
    require(cls.arg == "cls" and isinstance(cls.value, ast.Name))
    (owner,) = [n for n in reader.body if isinstance(n, ast.ClassDef) and n.name == cls.value.id]
    require(len(owner.bases) == 1)
    base = {"group": "Group", "command": "Command"}[reader.symbol(decorator.func)]
    require(reader.symbol(owner.bases[0]) in (base, "core." + base))
    (method,) = [n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == "__call__"]
    (guard,) = method.body
    require(
        isinstance(guard, ast.Try) and len(guard.handlers) == 1 and not guard.orelse and not guard.finalbody
    )
    (call,) = guard.body
    require(isinstance(call, (ast.Return, ast.Expr)) and _method(call.value, "main"))
    require(
        isinstance(call.value.func.value, ast.Name) and call.value.func.value.id == method.args.args[0].arg
    )
    error = guard.handlers[0].type
    require(isinstance(error, ast.Name))
    raised = []
    for fn in reader.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        if base == "Group":
            if not any(
                _method(d, "command")
                and isinstance(d.func.value, ast.Name)
                and d.func.value.id == target.id
                for d in fn.decorator_list
            ):
                continue
        elif fn is not command:
            continue
        for stmt in fn.body:
            if (
                isinstance(stmt, ast.Raise)
                and isinstance(stmt.exc, ast.Call)
                and isinstance(stmt.exc.func, ast.Name)
            ):
                if stmt.exc.func.id == error.id:
                    raised.append(reader.span(stmt))
    require(raised)
    return _case(
        "runner_dispatch",
        f"Compare {base}.__call__ and CliRunner.invoke exception routing",
        "A fixed subclass catches a neutral exception around main(). Records the entry points used during direct and runner invocation. No application classes or callbacks run.",
        [reader.span(owner), reader.span(decorator), *raised, *proof],
        base=base,
    )


def _capture(examples, title, text):
    # Both the writer and the runner require AST evidence. For a separately
    # configured StreamHandler tie the fragments to an explicit capture claim.
    invocations, writers = [], []
    log_targets = _log_targets(examples)
    for reader in examples:
        try:
            for target, flags, proof in _invocations(reader, title):
                invocations.append((reader, target, flags, proof))
                if "__call__" in reader.source:
                    try:
                        yield _dispatch(reader, target, flags, proof)
                    except public._BAD:
                        pass
            writers.extend((reader, *writer) for writer in _stream_writer(reader, log_targets))
        except public._BAD:
            continue
    if not re.search(r"(?i)\b(?:captur\w*|output|stdout|stderr)\b", title):
        return
    for reader, target, flags, proof in invocations[:6]:
        for owner, name, channel, writer, source in writers[:6]:
            if name is None:
                if (
                    "logging" not in text
                    or channel not in title.lower()
                    or "clirunner" not in title.lower()
                ):
                    continue
            elif owner is not reader or not isinstance(target, ast.Name) or target.id != name:
                continue
            description = {
                "handler": "Writes a neutral line to a StreamHandler's bound stream without logger configuration or formatting.",
                "stream": "Writes one neutral line to the specified stream.",
                "csv": "Writes the literal CSV row and delimiter in memory.",
            }[writer["kind"]]
            yield _case(
                "runner_stream",
                f"Compare {channel} capture before and during CliRunner.invoke",
                description
                + " Compares stream binding times using an inert command. No pytest, files or application callbacks run.",
                [title, *owner.proof, *source, *proof],
                channel=channel,
                writer=writer,
                invoke=flags,
            )


def candidates(text):
    if "<!--" in text:
        parts = text.split("<!--")
        text = parts[0] + "\n" + "\n".join(p.partition("-->")[2] for p in parts[1:])
    title = text.strip().partition("\n")[0]
    if feature_only(text) or public._REQUEST.search(title):
        return
    yield from _conversion(text)
    environment = text.replace("<ipython-input-", "<input-")
    if "progressbar" in text:
        # This observation explicitly controls isatty on both memory streams.
        environment = re.sub(r"(?i)\bisatty\b", "", environment)
    if public._SKIP.search(environment):
        return
    yield from _missing_message(text)
    examples = []
    for block in list(_blocks(text))[:20]:
        if len(block) > 5200:
            continue
        try:
            reader = Example(block)
        except public._BAD:
            continue
        examples.append(reader)
        try:
            if "progressbar" in block:
                yield click_progress.read(reader, text)
            elif "HelpFormatter" in block:
                yield reader.formatter()
            elif "command_path" in block:
                yield reader.context()
            elif "raise" in block and any(name in block for name in _ERRORS):
                yield reader.raised()
            elif "click" in block and any(
                word in block for word in (*_ERRORS, ".convert(", "get_metavar(", "get_missing_message(")
            ):
                yield from reader.observations()
        except public._BAD:
            continue
    if "invoke" in text:
        yield from _capture(examples, title, text)
