"""Read a bounded public API example without interpreting a user's Python."""

from __future__ import annotations

import ast
import re
import textwrap
import warnings

from .click_public import PUBLIC, _ATTRIBUTES, _CLASSES, _ERRORS, _NAMESPACES, _PARAMS
from .click_schema import SCALARS
from .click_rank import feature_only
from .click_syntax import literal, require

_BAD = (TypeError, ValueError, KeyError, IndexError, RecursionError, OverflowError, SyntaxError)
_SKIP = re.compile(
    r"(?i)\b(?:Windows|PowerShell|Cygwin|Jupyter|PyCharm|IPython|PyPy|"
    r"mypy|pyright|typeguard|readline|subprocess|monkeypatch|"
    r"PYTHONIOENCODING|isatty|UnicodeDecodeError|UnicodeEncodeError)\b"
)
_REQUEST = re.compile(
    r"(?i)^(?:\[?(?:feature|docs?|documentation|proposal|enhancement|request)\b|"
    r"(?:please |consider |deprecate |add |enable |support |make |allow |how (?:can|to|do) ))"
)


def _case(operation, summary, limit, proof, **spec):
    return {
        "spec": {"action": "public_api", "function": operation, **spec},
        "summary": summary,
        "limit": limit,
        "evidence": list(dict.fromkeys(proof)),
    }


def _signature(symbol, method, proof):
    target = symbol + ("." + method if method else "")
    return _case(
        "signature",
        "Inspect the signature of click." + target,
        "Shows parameter order, required arguments and literal defaults. Inspects the signature without invoking the constructor or application.",
        proof,
        symbol=symbol,
        **({"method": method} if method else {}),
    )


def _member(obj, attribute, proof):
    name = obj["symbol"].rpartition(".")[2]
    limit = "Checks this public member on a freshly constructed instance. No command or conversion runs."
    if name == "Path":
        limit = "Inspects Path metadata immediately after construction. It never opens, resolves or validates a filesystem path."
    if name == "Context":
        limit = "Inspects a fresh Context around an inert command. This only checks member availability and the initial value. No arguments are parsed."
    return _case("member", f"Read {name}.{attribute}", limit, proof, attribute=attribute, **obj)


def _claims(text):
    """Only direct statements about signatures and named public members."""
    lines = [s.strip() for s in text.splitlines()[:256] if 0 < len(s) <= 360]
    if not lines:
        return
    for line in lines:
        # A removed constructor parameter can be named without an invocation.
        match = re.search(
            r"(?<![\w.])(?:click\.)?((?:exceptions\.|types\.)?[A-Z]\w{1,46})(?:\.__init__)?[`']?"
            r"(?: (?:exception|constructor|class))? (?:no longer (?:takes?|accepts?)|"
            r"doesn.t (?:take|accept)|does not (?:take|accept)|lost|removed) (?:the )?"
            r"[`'\"]?([a-z]\w{0,48})[`'\"]? (?:argument|parameter|keyword)\b",
            line,
        )
        if match:
            name = match[1].rpartition(".")[2]
            if name in _ERRORS and match[2] in _ERRORS[name]:
                yield _signature(
                    match[1] if "click." in line or "." in match[1] else "exceptions." + name, None, [line]
                )
            elif name in _CLASSES and ("click." in line or "Click " in line):
                yield _signature(match[1], None, [line])
        error = re.search(
            r"(?<![\w.])(?:click\.)?((?:exceptions\.|types\.)?[A-Z]\w{1,46})"
            r"(?:\.(__init__|[a-z]\w{0,48}))?\(\) (?:got an unexpected keyword argument|"
            r"missing \d{1,2} required (?:positional|keyword-only) arguments?):? ['\"]\w{1,48}['\"]",
            line,
        )
        if error and (error[1] in _ERRORS or "click." in error[0]):
            yield _signature(error[1], None if error[2] == "__init__" else error[2], [line])

        missing = re.search(
            r"['\"]([A-Z]\w{1,40})['\"] object has no attribute ['\"]([a-z]\w{0,40})['\"]", line
        )
        if missing and missing[2] in _ATTRIBUTES.get(missing[1], ()):
            marker = "click." + missing[1] + "()"
            if marker in text:
                yield _member({"symbol": missing[1], "args": [], "kwargs": {}}, missing[2], [marker, line])
        member = re.search(r"(?<![\w.])click\.([A-Z]\w{1,40})\.([a-z]\w{0,40})(?![\w.(])", line)
        if not member or member[2] not in _ATTRIBUTES.get(member[1], ()):
            continue
        constructor = "click." + member[1] + "()"
        if constructor in text and re.search(
            r"(?i)\b(?:member|attribute|removed|missing|access(?:es|ing)?)\b", line
        ):
            yield _member({"symbol": member[1], "args": [], "kwargs": {}}, member[2], [constructor, line])

    # A claim about default rendering on entry needs no guessed workload.
    if (
        (bar := re.search(r"(?i)\bprogress ?bar\b", text))
        and not re.search(r"\bprogressbar\s*\(|\b(?:width|hidden|length)\s*=", text)
        and (
            entry := re.search(
                r"(?i)\b(?:context manager is entered|on enter(?:ing)?|upon entry)\b.{0,75}\b(?:displayed|visible|output|shows?)\b",
                text,
            )
        )
        and (
            empty := re.search(
                r"(?i)\b(?:nothing is (?:shown|displayed)|no (?:display|output)|does not (?:show|appear)|isn.t (?:visible|displayed))\b",
                text,
            )
        )
    ):
        yield _case(
            "progress",
            "Check initial progress output before any updates",
            "Starts a default one-step bar on an in-memory stream reporting isatty=True. Captures writes before any step, without timing delays or observing a real terminal.",
            [bar[0], entry[0], empty[0]],
            length=1,
            options={},
            updates=[],
        )

    # A quoted API declaration and explicit removal question support an
    # availability check only. Do not invent a command line to explain it.
    question = next(
        (
            s
            for s in lines
            if re.search(r"(?i)\bis (?:this|the) (?:API|member|attribute) (?:removed|gone)\b", s)
        ),
        None,
    )
    if question and re.search(r"\bContext\b", lines[0]):
        for line in lines:
            declaration = re.fullmatch(
                r">[ \t]*([a-z]\w{0,36})[ \t]*=[ \t]*(?:None|\[\]|\{\}|False|True)", line
            )
            if declaration and declaration[1] in _ATTRIBUTES["Context"]:
                yield _member(
                    {"symbol": "Context", "args": [None], "kwargs": {}},
                    declaration[1],
                    [lines[0], line, question],
                )


def _blocks(text):
    fence = ""
    parts = []
    found = False
    for line in text.splitlines(keepends=True):
        marker = re.fullmatch(r"[ \t]*(```+|~~~+)([\w+-]*)[ \t]*", line.rstrip("\r\n"))
        if not fence and marker:
            fence = marker[1]
            language = marker[2].lower()
            parts = []
            found = True
        elif fence and line.strip() == fence:
            if language in ("", "python", "py", "python3", "py3", "pycon"):
                yield "".join(parts)
            fence = ""
        elif fence:
            parts.append(line)
    if not found:
        yield text
        # A heading may precede an unfenced paste. Never split away a prior
        # declaration, mutation, import or control block from the example.
        title, _, body = text.lstrip().partition("\n")
        if (
            body
            and len(title) <= 180
            and " " in title
            and not re.search(r"(?:[=;@]|:\s*$|^(?:from|import|class|def|if|with|for|while)\s)", title)
        ):
            yield body
    # A complete constructor expression can be the subject of a sentence.
    for line in text.splitlines()[:160]:
        if len(line) > 480:
            continue
        literal_call = re.fullmatch(
            r"[` ]*(click\.(?:types\.)?[A-Z]\w{1,36}\([^\r\n]{1,320}\))[` ]*"
            r"(?:is (?:not allowed|rejected|invalid)|fails|raises (?:a )?\w+Error)[.! ]*",
            line.strip(),
        )
        if literal_call:
            yield literal_call[1]
        if not found and re.search(
            r"(?i)\b(?:fails?|broken|wrong|raises?|error|missing|typeerror|unexpected)\b", line
        ):
            for snippet in re.findall(r"(?<!`)`([^`\r\n]{1,360})`(?!`)", line)[:4]:
                if re.match(r"(?:print|repr|str|inspect\.signature)\(click\.", snippet) or re.search(
                    r"^click\..+\.(?:format_message|get_metavar|convert|to_info_dict|show)\(", snippet
                ):
                    yield snippet


def _parse(source):
    if not 1 <= len(source) <= 5200 or len(re.findall(r"[()[\]{}+\-*%/]", source)) > 320:
        raise ValueError("Keep the snippet small.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        tree = ast.parse(source)
    require(sum(1 for _ in ast.walk(tree)) <= 640)
    return tree


class Reader:
    """Resolve names in one isolated snippet, allowing no reassignment."""

    def __init__(self, source, tree):
        self.source = source
        self.modules = {"click": "", "inspect": "inspect"}
        self.names = {}
        self.values = {}
        self.objects = {}
        self.proof = []
        self.body = []
        for stmt in tree.body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                require(not self.body)
                self._imports(stmt)
                self.proof.append(self.span(stmt))
            else:
                self.body.append(stmt)
        require(len(self.body) <= 32)

    def _imports(self, stmt):
        for item in stmt.names:
            require(item.name != "*")
            alias = item.asname or item.name
            require(alias not in self.names and alias not in ("print", "str", "repr"))
            if isinstance(stmt, ast.Import):
                require(
                    item.name in ("click", "inspect")
                    or item.name
                    in {
                        "click.types",
                        "click.exceptions",
                        "click.core",
                        "click.termui",
                        "click.testing",
                        "click.utils",
                    }
                )
                if "." in item.name and not item.asname:
                    continue
                require(alias not in self.modules or alias == item.name and alias in {"click", "inspect"})
                self.modules[alias] = item.name.removeprefix("click").lstrip(".")
            else:
                require(
                    not stmt.level
                    and stmt.module is not None
                    and stmt.module
                    in (
                        "click",
                        "click.types",
                        "click.core",
                        "click.termui",
                        "click.utils",
                        "click.exceptions",
                        "click.testing",
                        "inspect",
                    )
                )
                require(alias not in self.modules)
                if stmt.module == "click" and item.name in _NAMESPACES:
                    self.modules[alias] = item.name
                    continue
                namespace = stmt.module.removeprefix("click").lstrip(".")
                self.names[alias] = (namespace + "." if namespace else "") + item.name

    def span(self, node):
        fragment = ast.get_source_segment(self.source, node)
        require(fragment is not None)
        return fragment.strip()

    def symbol(self, node):
        if isinstance(node, ast.Name):
            return self.names.get(node.id)
        if not isinstance(node, ast.Attribute):
            return None
        if isinstance(node.value, ast.Name) and node.value.id in self.modules:
            module = self.modules[node.value.id]
            return (module + "." if module else "") + node.attr
        if isinstance(node.value, ast.Attribute) and isinstance(node.value.value, ast.Name):
            if self.modules.get(node.value.value.id) == "":
                return node.value.attr + "." + node.attr
        return None

    def data(self, node):
        if isinstance(node, ast.Name) and node.id in self.values:
            return self.values[node.id]
        return literal(node)

    def method_field(self, node):
        if isinstance(node, ast.Call) or isinstance(node, ast.Name) and node.id in self.objects:
            obj = self.instance(node)
            require(obj["symbol"] in ("Context", "core.Context"))
            return {"command": obj["args"][0]}
        value = self.data(node)
        # Literal dictionaries never acquire the meaning of a Context.
        require(type(value) is not dict)
        return value

    def arguments(self, call, *, method=False):
        require(len(call.args) <= 6 and len(call.keywords) <= 10)
        read = self.method_field if method else self.data
        args = [read(arg) for arg in call.args]
        kwargs = {k.arg: read(k.value) for k in call.keywords}
        require(None not in kwargs and len(kwargs) == len(call.keywords))
        return args, kwargs

    def instance(self, node):
        symbol = self.symbol(node)
        if symbol in PUBLIC and symbol.rpartition(".")[2] in SCALARS:
            return {"symbol": symbol, "args": [], "kwargs": {}}
        if isinstance(node, ast.Name):
            return self.objects[node.id]
        require(isinstance(node, ast.Call))
        symbol = self.symbol(node.func)
        require(symbol in PUBLIC)
        name = symbol.rpartition(".")[2]
        require(name in _PARAMS or name in _ERRORS)
        if name == "Context":
            require(len(node.args) == 1 and not node.keywords)
            child = node.args[0]
            require(isinstance(child, ast.Call) and self.symbol(child.func) in ("Command", "core.Command"))
            args, kwargs = self.arguments(child)
            require(len(args) == 1 and not kwargs)
        else:
            args, kwargs = self.arguments(node)
        if name in ("Choice", "DateTime"):
            if args and type(args[0]) is tuple:
                args[0] = list(args[0])
            for key in ("choices", "formats"):
                if type(kwargs.get(key)) is tuple:
                    kwargs[key] = list(kwargs[key])
        return {"symbol": symbol, "args": args, "kwargs": kwargs}

    def bind(self, stmt):
        require(
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        )
        key = stmt.targets[0].id
        require(
            key not in self.objects
            and key not in self.values
            and key not in self.names
            and key not in self.modules
        )
        require(key not in {"str", "repr", "print"})
        if isinstance(stmt.value, ast.Call) or self.symbol(stmt.value) in PUBLIC:
            self.objects[key] = self.instance(stmt.value)
        else:
            self.values[key] = self.data(stmt.value)
        self.proof.append(self.span(stmt))

    def simple(self):
        require(self.body)
        for stmt in self.body[:-1]:
            self.bind(stmt)
        last = self.body[-1]
        if isinstance(last, ast.Assign):
            require(len(last.targets) == 1 and isinstance(last.targets[0], ast.Name))
            key = last.targets[0].id
            require(
                key not in self.modules
                and key not in self.names
                and key not in self.objects
                and key not in self.values
            )
        proof = [*self.proof, self.span(last)]
        if isinstance(last, ast.Assert):
            expr = last.test
            if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
                expr = expr.comparators[0] if isinstance(expr.left, ast.Constant) else expr.left
        else:
            require(isinstance(last, (ast.Expr, ast.Assign)))
            expr = last.value
        display = None
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id in ("print", "str", "repr")
        ):
            require(len(expr.args) == 1 and not expr.keywords)
            display = expr.func.id
            expr = expr.args[0]
        if isinstance(expr, ast.Attribute):
            return _member(self.instance(expr.value), expr.attr, proof)
        if isinstance(expr, ast.Call) and self.symbol(expr.func) == "inspect.signature":
            require(len(expr.args) == 1 and not expr.keywords)
            subject = expr.args[0]
            if self.symbol(subject) in PUBLIC:
                return _signature(self.symbol(subject), None, proof)
            require(isinstance(subject, ast.Attribute))
            owner = self.symbol(subject.value)
            require(owner in PUBLIC)
            return _signature(owner, subject.attr, proof)
        target = self.symbol(expr.func) if isinstance(expr, ast.Call) else None
        if isinstance(expr, ast.Call) and (target not in PUBLIC or target.rpartition(".")[2] in SCALARS):
            if isinstance(expr.func, ast.Attribute) and target not in PUBLIC:
                obj = self.instance(expr.func.value)
                method = expr.func.attr
                require(method != "call")
            else:
                obj = self.instance(expr.func)
                method = "call"
            args, kwargs = self.arguments(expr, method=True)
            if method in ("show", "format_message"):
                require(not args and not kwargs)
                display = method
            else:
                return _case(
                    "type_method",
                    f"Check {obj['symbol']}.{method}",
                    "Uses the literal converter inputs. Any supplied context contains only an inert command with the stated name. No application code runs.",
                    proof,
                    **obj,
                    method=method,
                    arguments=args,
                    named=kwargs,
                )
        else:
            obj = self.instance(expr)
        if display:
            return _case(
                "exception",
                f"Render {obj['symbol'].rpartition('.')[2]} using {display}",
                "Constructs the named Click error from literal arguments and records the requested rendering. Printed text goes to in-memory streams.",
                proof,
                **obj,
                display=display,
            )
        return _case(
            "constructor",
            f"Construct click.{obj['symbol']}",
            "Tests initialization using the listed arguments. Argument conversion and help rendering are outside this check.",
            proof,
            **obj,
        )

    def equality(self, case):
        """Attach an exact JSON target only for a direct, literal == assertion."""
        if not self.body or not isinstance(self.body[-1], ast.Assert):
            return
        assertion = self.body[-1]
        test = assertion.test
        if not isinstance(test, ast.Compare) or len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
            return
        observed, expected = test.left, test.comparators[0]
        if isinstance(observed, ast.Constant):
            observed, expected = expected, observed
        try:
            value = literal(expected)
        except _BAD:
            return
        if value is not None and type(value) not in (str, bool, int, float):
            return
        spec = case["spec"]
        if spec["function"] == "member" and isinstance(observed, ast.Attribute):
            target = {"present": True, "value": value}
        elif isinstance(observed, ast.Call):
            op = observed.func
            if spec["function"] == "exception":
                display = spec["display"]
                if type(value) is not str:
                    return
                if display in ("str", "repr") and isinstance(op, ast.Name) and op.id == display:
                    target = {"text": value}
                elif display == "format_message" and isinstance(op, ast.Attribute) and op.attr == display:
                    target = {"text": value}
                else:
                    return
            elif spec["function"] == "type_method":
                if isinstance(op, ast.Name) and op.id in ("str", "repr", "print"):
                    return
                if spec["method"] in ("get_metavar", "get_missing_message") and type(value) is str:
                    target = {"text": value}
                elif spec["method"] in ("call", "convert"):
                    target = {"type": type(value).__name__, "value": repr(value)}
                else:
                    return
            else:
                return
        else:
            return
        case["expected"] = {"value": target, "evidence": self.span(assertion)}

    def output(self, stmt):
        require(isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call))
        call = stmt.value
        symbol = self.symbol(call.func)
        if isinstance(call.func, ast.Name) and call.func.id == "print":
            kind = "print"
        else:
            require(symbol in {"echo", "secho", "utils.echo", "termui.secho"})
            kind = symbol.rpartition(".")[2]
        require(len(call.args) == 1)
        options = {item.arg: self.data(item.value) for item in call.keywords}
        require(None not in options and len(options) == len(call.keywords))
        node = call.args[0]
        style = None
        if kind == "secho":
            style = {key: options.pop(key) for key in list(options) if key not in {"nl", "err", "color"}}
        elif isinstance(node, ast.Call):
            require(self.symbol(node.func) in {"style", "termui.style"} and len(node.args) == 1)
            style = {item.arg: self.data(item.value) for item in node.keywords}
            require(None not in style and len(style) == len(node.keywords))
            node = node.args[0]
        if style:
            for color in ("fg", "bg"):
                require(type(style.get(color)) is not list)
                if type(style.get(color)) is tuple:
                    style[color] = list(style[color])
        if isinstance(node, ast.Constant) and type(node.value) is bytes:
            require(kind == "secho" or kind == "echo" and style is None)
            return {"kind": kind, "bytes_hex": node.value.hex(), "style": style, "options": options}
        return {"kind": kind, "text": self.data(node), "style": style, "options": options}

    def plain_outputs(self):
        require(1 <= len(self.body) <= 10)
        calls = [self.output(s) for s in self.body]
        binary = any("bytes_hex" in c for c in calls)
        require(binary or any(c["style"] is not None for c in calls))
        return _case(
            "output",
            "Capture literal Click output",
            "Captures the redirected byte buffers in hexadecimal, preserving any non-UTF-8 input."
            if binary
            else "Captures the stated output in redirected text streams. No terminal rendering is simulated.",
            [*self.proof, *[self.span(s) for s in self.body]],
            contexts=[],
            calls=calls,
        )

    def progress(self):
        require(len(self.body) == 1 and isinstance(self.body[0], ast.With))
        block = self.body[0]
        require(len(block.items) == 1)
        item = block.items[0]
        call = item.context_expr
        require(
            isinstance(call, ast.Call) and self.symbol(call.func) in ("progressbar", "termui.progressbar")
        )
        require(isinstance(item.optional_vars, ast.Name))
        key = item.optional_vars.id
        args, opts = self.arguments(call)
        require(not args and "length" in opts)
        length = opts.pop("length")
        steps = []
        for statement in block.body:
            repeat = 1
            if isinstance(statement, ast.Pass):
                continue
            if isinstance(statement, ast.For):
                loop = statement.iter
                require(
                    len(statement.body) == 1
                    and not statement.orelse
                    and isinstance(statement.target, ast.Name)
                )
                require(
                    statement.target.id != key
                    and isinstance(loop, ast.Call)
                    and isinstance(loop.func, ast.Name)
                    and loop.func.id == "range"
                )
                require(len(loop.args) == 1 and not loop.keywords)
                repeat = literal(loop.args[0])
                require(type(repeat) is int and 1 <= repeat <= 16)
                statement = statement.body[0]
            require(isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call))
            update = statement.value
            require(isinstance(update.func, ast.Attribute) and update.func.attr == "update")
            require(isinstance(update.func.value, ast.Name) and update.func.value.id == key)
            require(len(update.args) <= 1 and not update.keywords)
            step = literal(update.args[0]) if update.args else None
            require(not update.args or type(step) is int)
            steps.extend([step] * repeat)
        return _case(
            "progress",
            "Trace a progress bar from entry to exit",
            "An in-memory stream reports isatty=True. Records the text written on entry and position counters after the stated updates. Elapsed time and terminal rendering are outside this check.",
            [*self.proof, self.span(block)],
            length=length,
            options=opts,
            updates=steps,
        )

    def scoped_outputs(self):
        require(1 <= len(self.body) <= 3)
        groups = []
        for block in self.body:
            require(isinstance(block, ast.With) and len(block.items) == 1)
            item = block.items[0]
            context = item.context_expr
            require(
                isinstance(context, ast.Call) and self.symbol(context.func) in ("Context", "core.Context")
            )
            require(len(context.args) == 1 and len(context.keywords) <= 1)
            command = context.args[0]
            require(
                isinstance(command, ast.Call) and self.symbol(command.func) in ("Command", "core.Command")
            )
            require(
                len(command.args) == 1
                and not command.keywords
                and isinstance(literal(command.args[0]), str)
            )
            if context.keywords:
                require(context.keywords[0].arg == "color")
                groups.append((literal(context.keywords[0].value), []))
            else:
                require(block.body and isinstance(block.body[0], ast.Assign))
            for stmt in block.body:
                if isinstance(stmt, ast.Assign):
                    require(not context.keywords and isinstance(item.optional_vars, ast.Name))
                    groups.append((self.context_color(stmt, item.optional_vars.id), []))
                else:
                    require(groups)
                    groups[-1][1].append(self.output(stmt))
        return self.context_case(groups, [*self.proof, *[self.span(block) for block in self.body]])

    @staticmethod
    def context_color(stmt, ctx):
        require(len(stmt.targets) == 1)
        attr = stmt.targets[0]
        require(
            isinstance(attr, ast.Attribute)
            and attr.attr == "color"
            and isinstance(attr.value, ast.Name)
            and attr.value.id == ctx
        )
        return literal(stmt.value)

    @staticmethod
    def context_case(groups, proof):
        require(1 <= len(groups) <= 3 and all(calls == groups[0][1] for _, calls in groups))
        require(any(c["style"] is not None or "\x1b[" in c.get("text", "") for c in groups[0][1]))
        require(all("text" in c for c in groups[0][1]))
        return _case(
            "output",
            "Compare context color with explicit output colors",
            "Repeats the same literal output calls for each stated context color. Records redirected streams without terminal rendering, separator labels or application code.",
            proof,
            contexts=[color for color, _ in groups],
            calls=groups[0][1],
        )

    def context_outputs(self):
        # Expand at most one level of statically defined, parameterless
        # helpers containing nothing but approved literal output calls.
        functions = {fn.name: fn for fn in self.body if isinstance(fn, ast.FunctionDef)}
        require(functions and len(functions) == sum(isinstance(fn, ast.FunctionDef) for fn in self.body))
        require(not (set(functions) & (self.modules.keys() | self.names.keys() | {"print", "str", "repr"})))
        require(not any(isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)) for n in self.body))
        for fn in functions.values():
            decorators = [
                self.symbol(dec.func if isinstance(dec, ast.Call) else dec) for dec in fn.decorator_list
            ]
            if "pass_context" not in decorators or not set(decorators) <= {"pass_context", "command"}:
                continue
            require(len(fn.args.args) == 1)
            require(
                all(not isinstance(d, ast.Call) or not d.args and not d.keywords for d in fn.decorator_list)
            )
            ctx = fn.args.args[0].arg
            proof = [*self.proof, *[self.span(d) for d in fn.decorator_list]]
            groups = []
            for stmt in fn.body:
                if isinstance(stmt, ast.Assign):
                    groups.append((self.context_color(stmt, ctx), []))
                    proof.append(self.span(stmt))
                    continue
                require(isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call))
                call = stmt.value
                if (
                    isinstance(call.func, ast.Name)
                    and call.func.id == "print"
                    and len(call.args) == 1
                    and isinstance(call.args[0], ast.Constant)
                    and not call.keywords
                ):
                    continue
                require(groups)
                proof.append(self.span(stmt))
                if isinstance(call.func, ast.Name) and call.func.id in functions:
                    helper = functions[call.func.id]
                    require(
                        not call.args
                        and not call.keywords
                        and not helper.decorator_list
                        and not helper.args.args
                    )
                    require(1 <= len(helper.body) <= 10)
                    proof.append(self.source.splitlines()[helper.lineno - 1].strip())
                    for entry in helper.body:
                        groups[-1][1].append(self.output(entry))
                        proof.append(self.span(entry))
                else:
                    groups[-1][1].append(self.output(stmt))
            return self.context_case(groups, proof)
        raise ValueError("No context color comparison.")


def candidates(text):
    if "<!--" in text:
        parts = text.split("<!--")
        text = parts[0] + "\n" + "\n".join(p.partition("-->")[2] for p in parts[1:])
    title = text.strip().partition("\n")[0]
    if _REQUEST.search(title) or _SKIP.search(text) or feature_only(text):
        return
    yield from _claims(text)
    for block in list(_blocks(text))[:20]:
        if "click" not in block:
            continue
        if ">>>" in block:
            block = "\n".join(
                line.strip()[4:] for line in block.splitlines() if line.strip().startswith(">>> ")
            )
        source = textwrap.dedent(block.strip("\r\n"))
        try:
            reader = Reader(source, _parse(source))
        except _BAD:
            continue
        for read in (
            reader.progress,
            reader.scoped_outputs,
            reader.context_outputs,
            reader.plain_outputs,
            reader.simple,
        ):
            try:
                case = read()
                reader.equality(case)
                yield case
            except _BAD:
                continue
