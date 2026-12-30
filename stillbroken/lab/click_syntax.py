"""Read Click declarations as data. Syntax nodes are never compiled or executed."""

from __future__ import annotations

import ast
import shlex
import warnings
from collections import Counter
from dataclasses import dataclass

from .click_schema import BUILTINS, RANGES, SCALARS
from .literals import literal as read_literal


def require(ok):
    if not ok:
        raise ValueError("Incomplete or unsupported Click snippet.")


def literal(node):
    # This grammar describes Python. JSON's true, false and null would be
    # unresolved variables here, even though the shared data reader supports them.
    require(not any(isinstance(n, ast.Name) for n in ast.walk(node)))
    return read_literal(node)


def name(node):
    """Recognize only the name shapes used by our grammar."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.value.id + "." + node.attr
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute):
        module = node.value
        if isinstance(module.value, ast.Name) and module.value.id == "click":
            if module.attr == "testing" and node.attr == "CliRunner":
                return "click.CliRunner"
            if module.attr == "types" and node.attr in SCALARS | RANGES | {"Choice", "ParamType", "Tuple"}:
                return "click." + node.attr
    return ""


def _fields(call, positional=()):
    """Reject duplicate keywords, splats, and extra positional arguments."""
    require(len(call.args) <= len(positional))
    fields = dict(zip(positional, call.args))
    for item in call.keywords:
        require(item.arg is not None and item.arg not in fields)
        fields[item.arg] = item.value
    return fields


def _data(node):
    # Mark real tuple syntax explicitly. A dictionary shaped like our marker
    # in the report must never silently become a tuple in a reproduction.
    def encode(value):
        if type(value) is tuple:
            return {"tuple": [encode(x) for x in value]}
        if type(value) is list:
            return [encode(x) for x in value]
        require(type(value) is not dict)
        return value

    if isinstance(node, ast.Call) and name(node.func) in BUILTINS:
        # Permit a redundant type annotation such as int(0), with no cast.
        require(len(node.args) == 1 and not node.keywords)
        value = literal(node.args[0])
        require(type(value).__name__ == name(node.func))
        return value
    return encode(literal(node))


def _keywords(call, positional=()):
    kwargs = {}
    for key, node in _fields(call, positional).items():
        if key in ("default", "flag_value"):
            kwargs[key] = _data(node)
        else:
            kwargs[key] = literal(node)
    return kwargs


@dataclass
class Snippet:
    code: str
    tree: ast.Module

    def __post_init__(self):
        self.lines = self.code.splitlines(keepends=True)
        self.imports = {}
        self.click_aliases = {"click"}
        self.classes = set()
        self.functions = set()
        self.instances = set()
        self.modules = set()
        self.runners = {}
        self.constants = {}
        self.enums = {}
        self.flag_classes = {}
        self.name_observers = {}
        self.observers = {}
        self.bindings = {}
        self.fixture_calls = {}
        stores = Counter(
            n.id for n in ast.walk(self.tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
        )
        stores.update(n.arg for n in ast.walk(self.tree) if isinstance(n, ast.arg))
        reads = Counter(
            n.id for n in ast.walk(self.tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
        )
        for node in self.tree.body:
            if isinstance(node, ast.ImportFrom) and node.module in (
                "click",
                "click.types",
                "click.testing",
            ):
                self.imports.update((alias.asname or alias.name, alias.name) for alias in node.names)
            elif isinstance(node, ast.Import):
                self.modules.update(alias.asname or alias.name for alias in node.names)
                self.click_aliases.update(
                    alias.asname for alias in node.names if alias.name == "click" and alias.asname
                )
            elif isinstance(node, ast.ClassDef):
                if (
                    not node.bases
                    and not node.keywords
                    and not node.decorator_list
                    and len(node.body) == 1
                    and isinstance(node.body[0], ast.Pass)
                    and reads[node.name] == 1
                    and not stores[node.name]
                    and len(self.flag_classes) < 2
                    and sum(
                        isinstance(other, (ast.ClassDef, ast.FunctionDef)) and other.name == node.name
                        for other in self.tree.body
                    )
                    == 1
                ):
                    self.flag_classes[node.name] = node
                if any(self.click_name(base) == "ParamType" for base in node.bases):
                    self.classes.add(node.name)
                if (
                    (
                        [name(b) for b in node.bases]
                        in (["enum.StrEnum"], ["StrEnum"], ["str", "Enum"], ["str", "enum.Enum"])
                    )
                    and not node.decorator_list
                    and not node.keywords
                ):
                    self.enums[node.name] = node
            elif isinstance(node, ast.FunctionDef):
                self.functions.add(node.name)
                if len(node.args.args) == 3 and not node.decorator_list:
                    probe = node.args.args[1].arg + ".name"
                    read = next((item for item in ast.walk(node) if name(item) == probe), None)
                    if read is not None:
                        self.name_observers[node.name] = self.lines_for(read)
                    elif not stores[node.name] and (observer := self._observer(node)):
                        self.observers[node.name] = (observer, node)
            elif (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.value, ast.Tuple)
            ):
                key = name(node.targets[0])
                if key.isupper() and stores[key] == 1:
                    self.constants[key] = node
            elif (
                isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.value, ast.Call)
            ):
                target = name(node.targets[0])
                if name(node.value.func) in self.classes and not (node.value.args or node.value.keywords):
                    self.instances.add(target)
        # Only single-assignment data, with one read (no alias or mutation).
        # Variables inside a test must stay in the same function.
        scopes = [(self.tree.body, len(self.lines))]
        scopes.extend(
            (fn.body, fn.end_lineno)
            for fn in self.tree.body
            if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test")
        )
        for statements, end in scopes:
            for stmt in statements:
                if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
                    continue
                key = name(stmt.targets[0])
                if stores[key] != 1:
                    continue
                if isinstance(stmt.value, ast.Call) and self.click_name(stmt.value.func) == "CliRunner":
                    self.runners[key] = (stmt.value, end)
                elif reads[key] == 1:
                    self.bindings[key] = (stmt, end)

    def _observer(self, fn):
        """Read simple callback contracts, never the body as executable logic.

        A guard may inspect another parameter and raise BadParameter. In
        that case the probe records the context *before* the guard, without
        evaluating the predicate or attempting any custom validation.
        """
        ctx, _, value = (a.arg for a in fn.args.args)
        if fn.args.defaults or fn.args.kwonlyargs or fn.args.vararg or fn.args.kwarg:
            return None
        body = fn.body
        returns = "none"
        if isinstance(body[-1], ast.Return):
            if name(body[-1].value) != value:
                return None
            body = body[:-1]
            returns = "value"
        witnesses = {
            name(n)
            for n in ast.walk(fn)
            if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load)
        }
        for row in body:
            if (
                isinstance(row, ast.Expr)
                and isinstance(row.value, ast.Call)
                and (name(row.value.func) == "print" or self.click_name(row.value.func) == "echo")
            ):
                continue
            if (
                isinstance(row, ast.If)
                and not row.orelse
                and len(row.body) == 1
                and isinstance(row.body[0], ast.Raise)
                and isinstance(row.body[0].exc, ast.Call)
                and self.click_name(row.body[0].exc.func) == "BadParameter"
                and ctx + ".params" in witnesses
                and returns == "value"
                and all(
                    not isinstance(n, (ast.Call, ast.NamedExpr, ast.Lambda)) for n in ast.walk(row.test)
                )
            ):
                continue
            return None
        if ctx + ".invoked_subcommand" in witnesses:
            kind = "subcommand"
        elif ctx + ".params" in witnesses or not body and returns == "value":
            kind = "params"
        elif value in witnesses and body:
            kind = "value"
        else:
            return None
        return {"kind": kind, "returns": returns}

    def bind_fixtures(self, test, outer):
        """Read a simple CliRunner fixture only when the test asks for it."""
        args = {a.arg for a in test.args.args}
        shadows = {n.id for n in ast.walk(test) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        for fn in outer.tree.body:
            if not isinstance(fn, ast.FunctionDef) or fn.name not in args - shadows:
                continue
            if len(fn.decorator_list) != 1 or len(fn.body) != 1:
                continue
            decorator = fn.decorator_list[0]
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if name(target) not in ("pytest.fixture", "fixture"):
                continue
            if isinstance(decorator, ast.Call) and (
                decorator.args
                or any(
                    kw.arg != "scope" or not isinstance(kw.value, ast.Constant) for kw in decorator.keywords
                )
            ):
                continue
            stmt = fn.body[0]
            if isinstance(stmt, ast.Return):
                maker = stmt.value
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Yield):
                maker = stmt.value.value
            else:
                continue
            if not isinstance(maker, ast.Call) or outer.click_name(maker.func) != "CliRunner":
                continue
            if (
                sum(
                    isinstance(other, ast.FunctionDef) and other.name == fn.name
                    for other in outer.tree.body
                )
                != 1
            ):
                continue
            for node in ast.walk(test):
                if not isinstance(node, ast.Call) or name(node.func) != fn.name + ".invoke":
                    continue
                self.fixture_calls[node] = (maker, outer.lines_for(decorator, fn))

    def argument(self, node, evidence):
        if isinstance(node, ast.Name):
            require(node.id in self.bindings)
            assignment, end = self.bindings[node.id]
            require(assignment.end_lineno < node.lineno <= end)
            evidence.append(self.lines_for(assignment))
            node = assignment.value
        if isinstance(node, ast.Call) and name(node.func) == "dict":
            return _keywords(node)
        return literal(node)

    def click_name(self, node):
        key = name(node)
        module, _, attr = key.partition(".")
        if module in self.click_aliases:
            return attr
        return self.imports.get(key, key if key == "CliRunner" else "")

    def lines_for(self, first, last=None):
        return "".join(self.lines[first.lineno - 1 : (last or first).end_lineno]).strip()

    def constants_for(self, *nodes):
        names = {n.id for node in nodes for n in ast.walk(node) if isinstance(n, ast.Name)}
        constants = {**self.constants, **self.enums, **self.flag_classes}
        return [
            *(self.lines_for(value) for key, value in constants.items() if key in names),
            *(line for key, line in self.name_observers.items() if key in names),
            *(self.lines_for(fn) for key, (_, fn) in self.observers.items() if key in names),
        ]

    def _enum_choice(self, enum_def, fields):
        require(fields.keys() <= {"choices", "case_sensitive"})
        members = []
        legacy = len(enum_def.bases) == 2
        body = enum_def.body
        if legacy:
            # A plain string Enum with the exact value-returning string
            # method can be represented by stdlib StrEnum for this probe.
            method = body[-1]
            require(
                isinstance(method, ast.FunctionDef)
                and method.name == "__str__"
                and not method.decorator_list
                and len(method.args.args) == 1
                and not method.args.kwonlyargs
                and not method.args.defaults
                and not method.args.vararg
                and not method.args.kwarg
                and len(method.body) == 1
                and isinstance(method.body[0], ast.Return)
                and name(method.body[0].value) == method.args.args[0].arg + ".value"
            )
            body = body[:-1]
        for stmt in body:
            require(
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            )
            key = stmt.targets[0].id
            if isinstance(stmt.value, ast.Call):
                require(
                    not legacy
                    and name(stmt.value.func) in ("enum.auto", "auto")
                    and not stmt.value.args
                    and not stmt.value.keywords
                )
                value = key.lower()
            else:
                value = literal(stmt.value)
            members.append([key, value])
        choice = {"kind": "StrEnum", "name": enum_def.name, "members": members}
        if legacy:
            choice["value_string"] = True
        if "case_sensitive" in fields:
            choice["case_sensitive"] = literal(fields["case_sensitive"])
        return choice

    def kind(self, node, depth=0):
        require(depth <= 1)
        if name(node) in BUILTINS:
            return name(node)
        key = self.click_name(node)
        if key in SCALARS:
            return key
        if isinstance(node, ast.Tuple):
            return {"kind": "Tuple", "types": [self.kind(elt, depth + 1) for elt in node.elts]}
        require(isinstance(node, ast.Call))
        key = self.click_name(node.func)
        if key in RANGES:
            opts = _keywords(node, ("min", "max", "min_open", "max_open", "clamp"))
            require("kind" not in opts)
            return {"kind": key, **opts}
        if key == "Choice":
            fields = _fields(node, ("choices", "case_sensitive"))
            choices = fields.get("choices")
            if isinstance(choices, ast.Call) and name(choices.func) in ("list", "tuple"):
                require(len(choices.args) == 1 and not choices.keywords)
                choices = choices.args[0]
            if name(choices) in self.enums:
                return self._enum_choice(self.enums[name(choices)], fields)
            binding = self.constants.get(name(fields.get("choices")))
            if binding is not None:
                require(binding.lineno < node.lineno)
                fields["choices"] = binding.value
            opts = {key: literal(arg) for key, arg in fields.items()}
            require(type(opts.get("choices")) in (list, tuple) and "kind" not in opts)
            opts["choices"] = list(opts["choices"])
            return {"kind": key, **opts}
        if key == "Tuple" and len(node.args) == 1 and not node.keywords:
            require(isinstance(node.args[0], (ast.Tuple, ast.List)))
            return {"kind": key, "types": [self.kind(elt, depth + 1) for elt in node.args[0].elts]}
        raise ValueError("Unsupported Click type.")

    def conversion(self, call):
        method = isinstance(call.func, ast.Attribute) and call.func.attr == "convert"
        target = call.func.value if method else call.func
        kind = self.kind(target)
        require(type(kind) is dict or kind in SCALARS)
        fields = _fields(call, ("value", "param", "ctx"))
        require("value" in fields and fields.keys() <= {"value", "param", "ctx"})
        if method:
            require("param" in fields and "ctx" in fields)
        for key in ("param", "ctx"):
            if key in fields:
                require(literal(fields[key]) is None)
        return {"action": "convert" if method else "call", "type": kind, "value": _data(fields["value"])}

    def parameter(self, node, *, count=False, constructor=False):
        require(isinstance(node, ast.Call))
        key = self.click_name(node.func)
        if constructor:
            require(key in {"Option", "Argument"} and len(node.args) == 1)
            require(isinstance(node.args[0], (ast.List, ast.Tuple)))
            decls = [literal(arg) for arg in node.args[0].elts]
        else:
            require(key in {"option", "argument"})
            decls = [literal(arg) for arg in node.args]
        attrs = {}
        observe_name = False
        observer = None
        class_flag = None
        for item in node.keywords:
            require(item.arg is not None and item.arg not in attrs)
            if item.arg == "type":
                attrs["type"] = self._converter(item.value) if count else self.kind(item.value)
            elif item.arg == "flag_value" and name(item.value) in self.flag_classes:
                marker = name(item.value)
                require(
                    not count
                    and not constructor
                    and self.flag_classes[marker].lineno < node.lineno
                    and not class_flag
                )
                class_flag = ("first", "second")[list(self.flag_classes).index(marker)]
            elif item.arg == "callback":
                require(not count and not observe_name and observer is None)
                watch = name(item.value)
                if watch in self.name_observers:
                    observe_name = True
                else:
                    require(not constructor and watch in self.observers)
                    observer, fn = self.observers[watch]
                    require(fn.end_lineno < node.lineno)
            else:
                attrs[item.arg] = _data(item.value)
        param = {"kind": key.lower(), "decls": decls, "attrs": attrs}
        if class_flag:
            param["class_flag"] = class_flag
        if observer:
            param["observe"] = observer
        if observe_name:
            require(attrs.get("expose_value") is False)
            param["observe_name"] = True
        return param

    def _converter(self, node):
        if isinstance(node, ast.Call) and name(node.func) in self.classes:
            require(not node.args and not node.keywords)
            return "ParamType"
        key = name(node)
        if key and key in self.instances:
            return "ParamType"
        if key in self.functions:
            return "function"
        if isinstance(node, ast.Attribute) and name(node.value) in self.modules:
            require(name(node.value) not in self.click_aliases and not node.attr.startswith("_"))
            return "function"
        raise ValueError("Unknown converter.")

    def counter(self, decorator):
        param = self.parameter(decorator, count=True)
        require("type" in param["attrs"])
        converter = param["attrs"].pop("type")
        return {"action": "count", "param": param, "converter": converter}

    def _exception(self, body):
        last = body[-1]
        require(last.cause is None)
        if isinstance(last.exc, ast.Call):
            require(len(body) == 1)
            call, notes = last.exc, []
        else:
            first = body[0]
            require(
                isinstance(first, ast.Assign) and len(first.targets) == 1 and isinstance(last.exc, ast.Name)
            )
            require(name(first.targets[0]) == name(last.exc))
            call, notes = first.value, []
            for stmt in body[1:-1]:
                require(isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call))
                require(name(stmt.value.func) == last.exc.id + ".add_note")
                require(len(stmt.value.args) == 1 and not stmt.value.keywords)
                notes.append(literal(stmt.value.args[0]))
        require(isinstance(call, ast.Call) and self.click_name(call.func) == "ClickException")
        require(len(call.args) == 1 and not call.keywords)
        return {"message": literal(call.args[0]), "notes": notes}

    def _dispatch(self, func, terminal):
        if not isinstance(terminal, (ast.Expr, ast.Return)) or not isinstance(terminal.value, ast.Call):
            return None
        call = terminal.value
        if not isinstance(call.func, ast.Attribute) or call.func.attr not in ("invoke", "forward"):
            return None
        obj = call.func.value
        if isinstance(obj, ast.Call):
            require(
                self.click_name(obj.func) == "get_current_context" and not obj.args and not obj.keywords
            )
        else:
            require(any(self.click_name(d) == "pass_context" for d in func.decorator_list))
            require(func.args.args and name(obj) == func.args.args[0].arg)
        require(len(call.args) == 1 and isinstance(call.args[0], ast.Name))
        kwargs = _fields(call, ("target",))
        target = kwargs.pop("target")
        dispatch = {"target": target.id, "kwargs": {k: _data(v) for k, v in kwargs.items()}}
        if call.func.attr == "forward":
            matches = [f for f in self.tree.body if isinstance(f, ast.FunctionDef) and f.name == target.id]
            require(len(matches) == 1 and matches[0].args.kwarg and not kwargs)
            dispatch["forward"] = True
        return dispatch

    def _default_child(self, func, condition):
        """Only the explicit no-subcommand branch may invoke a child by label."""
        require(any(self.click_name(d) == "pass_context" for d in func.decorator_list))
        require(func.args.args and not condition.orelse and len(condition.body) == 1)
        ctx = func.args.args[0].arg
        test = condition.test
        require(
            isinstance(test, ast.Compare)
            and name(test.left) == ctx + ".invoked_subcommand"
            and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Is)
            and literal(test.comparators[0]) is None
        )
        stmt = condition.body[0]
        require(isinstance(stmt, (ast.Expr, ast.Return)) and isinstance(stmt.value, ast.Call))
        call = stmt.value
        require(name(call.func) == ctx + ".invoke" and len(call.args) == 1 and not call.keywords)
        source = call.args[0]
        require(
            isinstance(source, ast.Subscript)
            and isinstance(source.value, ast.Attribute)
            and source.value.attr == "commands"
            and name(source.value.value) == ctx + ".command"
        )
        return literal(source.slice)

    def _display_loop(self, stmt, parameters):
        if stmt.orelse:
            return False
        it = stmt.iter
        if isinstance(it, ast.Name):
            return it.id in parameters
        if not isinstance(it, ast.Call):
            return False
        if name(it.func) == "range":
            return True
        # A common type diagnostic prints the items of locals() or vars().
        if it.args or it.keywords or not isinstance(it.func, ast.Attribute) or it.func.attr != "items":
            return False
        mapping = it.func.value
        if isinstance(mapping, ast.Name):
            return mapping.id in parameters
        return (
            isinstance(mapping, ast.Call)
            and name(mapping.func) in ("locals", "vars")
            and not mapping.args
            and not mapping.keywords
        )

    def _display_state(self, stmt, ctx):
        """Recognise context object bookkeeping that the parser never reads."""
        if not ctx:
            return False
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            return (
                name(call.func) == ctx + ".ensure_object"
                and len(call.args) == 1
                and name(call.args[0]) == "dict"
                and not call.keywords
            )
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            return False
        target = stmt.targets[0]
        if isinstance(target, ast.Subscript):
            return (
                name(target.value) == ctx + ".obj"
                and isinstance(target.slice, ast.Constant)
                and type(target.slice.value) is str
                and isinstance(stmt.value, (ast.Name, ast.Constant))
            )
        if name(target) != ctx + ".obj":
            return False
        if isinstance(stmt.value, ast.Dict):
            return all(
                isinstance(node, (ast.Constant, ast.Name))
                for node in (*stmt.value.keys, *stmt.value.values)
            )
        return (
            isinstance(stmt.value, ast.Call)
            and name(stmt.value.func) == "SimpleNamespace"
            and not stmt.value.args
            and all(isinstance(kw.value, (ast.Name, ast.Constant)) for kw in stmt.value.keywords)
        )

    def _static_echo(self, body, parameters, ctx=None):
        """Only literal echo lines can contribute to a stream measurement.

        Simple display-only callbacks are otherwise replaced with the capture
        callback. Reject application logic that could alter command behavior.
        """
        rows = []
        literal_only = True
        for stmt in body:
            if isinstance(stmt, ast.Pass):
                continue
            if isinstance(stmt, ast.Assert):
                test = stmt.test
                require(isinstance(test, ast.Call) and name(test.func) == "isinstance")
                require(len(test.args) == 2 and isinstance(test.args[0], ast.Name))
                require(name(test.args[1]) in BUILTINS | {"tuple", "list", "dict"})
                continue
            if isinstance(stmt, ast.Return) and (stmt.value is None or isinstance(stmt.value, ast.Name)):
                continue
            if isinstance(stmt, ast.Return) and isinstance(
                stmt.value, (ast.Tuple, ast.List, ast.Dict, ast.Constant)
            ):
                require(
                    all(
                        isinstance(n, (ast.Tuple, ast.List, ast.Dict, ast.Constant, ast.Name, ast.Load))
                        for n in ast.walk(stmt.value)
                    )
                )
                continue
            if self._display_state(stmt, ctx):
                literal_only = False
                continue
            if (
                isinstance(stmt, ast.If)
                and ctx
                and isinstance(stmt.test, ast.Name)
                and stmt.test.id in parameters
            ):
                require(not stmt.orelse)
                require(
                    all(
                        self._display_state(row, ctx)
                        or (
                            isinstance(row, ast.Expr)
                            and isinstance(row.value, ast.Call)
                            and self.click_name(row.value.func) == "echo"
                        )
                        for row in stmt.body
                    )
                )
                literal_only = False
                continue
            if isinstance(stmt, ast.For):
                # A greeting repeated for each parsed value does not affect
                # parsing. Do not iterate, evaluate or copy its output.
                require(self._display_loop(stmt, parameters))
                require(
                    all(
                        isinstance(row, ast.Expr)
                        and isinstance(row.value, ast.Call)
                        and (name(row.value.func) == "print" or self.click_name(row.value.func) == "echo")
                        for row in stmt.body
                    )
                )
                literal_only = False
                continue
            require(isinstance(stmt, ast.Expr))
            if isinstance(stmt.value, ast.Constant):
                continue
            call = stmt.value
            require(isinstance(call, ast.Call))
            if (
                name(call.func) in ("print", "pprint", "logging.debug", "logging.info")
                or self.click_name(call.func) == "secho"
            ):
                literal_only = False
            else:
                require(self.click_name(call.func) == "echo")
                if not all(isinstance(arg, ast.Constant) for arg in call.args):
                    literal_only = False
                    continue
                args = _keywords(call, ("message",))
                require("message" in args and args.keys() <= {"message", "err", "nl"})
                if type(args["message"]) is str:
                    rows.append({"err": False, "nl": True, **args})
                else:
                    literal_only = False
        return rows if literal_only else []

    def declaration(self, func, parent=None, *, declaration_only=False):
        roots = []
        for index, d in enumerate(func.decorator_list):
            node = d.func if isinstance(d, ast.Call) else d
            anchor = self.click_name(node) if parent is None else name(node).removeprefix(parent + ".")
            if anchor in ("command", "group"):
                roots.append(index)
        require(len(roots) == 1)
        start = roots[0]
        root = func.decorator_list[start]
        # Options applied after the function became a Command are appended
        # in decorator application order, inside to outside.
        earlier = func.decorator_list[:start]
        require(
            all(
                isinstance(d, ast.Call) and self.click_name(d.func) in ("option", "argument")
                for d in earlier
            )
        )
        decorators = [*func.decorator_list[start + 1 :], *reversed(earlier)]
        target = root.func if isinstance(root, ast.Call) else root
        if parent is not None:
            require(name(target) in (parent + ".command", parent + ".group"))
            kind = target.attr
        else:
            kind = self.click_name(target)
            require(kind in ("group", "command"))
        proof = []
        attrs = {}
        if isinstance(root, ast.Call):
            attrs = {k: self.argument(n, proof) for k, n in _fields(root, ("name",)).items()}
        label = attrs.pop("name", func.name.lower().replace("_", "-"))
        doc = ast.get_docstring(func, clean=False)
        if doc and "help" not in attrs:
            attrs["help"] = doc
        params = [
            self.parameter(d) for d in decorators if self.click_name(d) not in ("pass_context", "pass_obj")
        ]
        command = {"name": label, "params": params, "attrs": attrs}
        if any("class_flag" in p for p in params):
            # The marker only answers a type question, never a business
            # logic question about a particular class or its instances.
            require(kind == "command" and parent is None and not declaration_only)
            require(all("class_flag" in p for p in params))
            require(
                any(
                    isinstance(c, ast.Call)
                    and name(c.func) == "type"
                    and len(c.args) == 1
                    and isinstance(c.args[0], ast.Name)
                    and c.args[0].id in {a.arg for a in func.args.args}
                    for c in ast.walk(func)
                )
            )
        if declaration_only:
            if kind == "group":
                command["commands"] = []
            excerpt = self.lines_for(func.decorator_list[0], func)
            return command, [*proof, *self.constants_for(*decorators), excerpt]
        if any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "get_parameter_source"
            for call in ast.walk(func)
        ):
            command["sources"] = True
        if kind == "group":
            command["commands"] = []
        body = func.body[1:] if doc is not None else func.body
        if body and isinstance(body[-1], ast.Return) and isinstance(body[-1].value, ast.Name):
            key = body[-1].value.id
            if key in {a.arg for a in func.args.args} and kind == "command" and not parent:
                command["returns"] = key
        if (
            kind == "group"
            and attrs.get("invoke_without_command") is True
            and len(body) == 1
            and isinstance(body[0], ast.If)
        ):
            command["default_child"] = self._default_child(func, body[0])
            body = []
        if body and isinstance(body[-1], ast.Raise):
            command["exception"] = self._exception(body)
            body = []
        elif parent and body and (dispatch := self._dispatch(func, body[-1])):
            command["dispatch"] = dispatch
            body = body[:-1]
        parameters = {a.arg for a in func.args.args}
        if func.args.kwarg:
            parameters.add(func.args.kwarg.arg)
        ctx = None
        if func.args.args and any(self.click_name(d) == "pass_context" for d in decorators):
            ctx = func.args.args[0].arg
            if any(name(n) in (ctx + ".show_default", ctx + ".help_option_names") for n in ast.walk(func)):
                command["show_settings"] = True
        echo = self._static_echo(body, parameters, ctx)
        if echo:
            command["echo"] = echo
        complete = (
            echo
            or command.keys()
            & {"sources", "dispatch", "default_child", "exception", "returns", "show_settings"}
            or any("class_flag" in p for p in params)
        )
        excerpt = self.lines_for(func.decorator_list[0], func if complete else func.body[0])
        return command, [*proof, *self.constants_for(*decorators), excerpt]

    def constructor(self, statement):
        require(len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name))
        node = statement.value
        require(isinstance(node, ast.Call) and self.click_name(node.func) in ("Command", "Group"))
        fields = _fields(node, ("name",))
        require("name" in fields)
        label = literal(fields.pop("name"))
        params = []
        if "params" in fields:
            items = fields.pop("params")
            require(isinstance(items, (ast.List, ast.Tuple)))
            params = [self.parameter(arg, constructor=True) for arg in items.elts]
        attrs = {key: literal(arg) for key, arg in fields.items()}
        command = {"name": label, "params": params, "attrs": attrs}
        if self.click_name(node.func) == "Group":
            command["commands"] = []
        return statement.targets[0].id, command, [*self.constants_for(node), self.lines_for(statement)]

    def _children(self, symbol, command, evidence, parents=()):
        """Bind only local child declarations. Reject cycles and dynamic registration."""
        if "commands" not in command:
            return
        require(symbol not in parents and len(parents) < 2)
        targets = {}
        for stmt in self.tree.body:
            if isinstance(stmt, ast.FunctionDef) and stmt.decorator_list:
                keys = {name(d.func if isinstance(d, ast.Call) else d) for d in stmt.decorator_list}
                if not keys & {symbol + ".command", symbol + ".group"}:
                    continue
                child_symbol = stmt.name
                child, lines = self.declaration(stmt, symbol)
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                call = stmt.value
                if name(call.func) != symbol + ".add_command":
                    continue
                require(call.args and isinstance(call.args[0], ast.Name))
                fields = _fields(call, ("cmd", "name"))
                require(fields.keys() <= {"cmd", "name"})
                child_symbol = call.args[0].id
                defs = [
                    fn
                    for fn in self.tree.body
                    if isinstance(fn, ast.FunctionDef) and fn.name == child_symbol
                ]
                require(len(defs) == 1 and defs[0].decorator_list and defs[0].lineno < stmt.lineno)
                child, lines = self.declaration(defs[0])
                if "name" in fields:
                    child["registered_as"] = literal(fields["name"])
                lines.append(self.lines_for(stmt))
            else:
                continue
            require(child_symbol not in targets and len(targets) < 8)
            targets[child_symbol] = child.get("registered_as", child["name"])
            command["commands"].append(child)
            evidence.extend(lines)
            self._children(child_symbol, child, evidence, (*parents, symbol))
        for child in command["commands"]:
            if "dispatch" in child:
                dispatch = child["dispatch"]
                require(dispatch["target"] in targets)
                dispatch["target"] = targets[dispatch["target"]]

    def commands(self):
        attached = {
            stmt.value.args[0].id
            for stmt in self.tree.body
            if isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Call)
            and name(stmt.value.func).endswith(".add_command")
            and stmt.value.args
            and isinstance(stmt.value.args[0], ast.Name)
        }
        for stmt in self.tree.body:
            try:
                if isinstance(stmt, ast.Assign):
                    symbol, command, evidence = self.constructor(stmt)
                elif isinstance(stmt, ast.FunctionDef) and stmt.decorator_list:
                    symbol = stmt.name
                    command, evidence = self.declaration(stmt)
                else:
                    continue
                if symbol not in attached:
                    self._children(symbol, command, evidence)
                    yield symbol, command, evidence
            except ValueError:
                continue

    def entry_blocks(self):
        """Only top-level statements and conventional executable guards."""
        yield self.tree.body
        for stmt in self.tree.body:
            if isinstance(stmt, ast.If):
                condition = stmt.test
                if not (
                    isinstance(condition, ast.Compare)
                    and name(condition.left) == "__name__"
                    and len(condition.ops) == 1
                    and isinstance(condition.ops[0], ast.Eq)
                    and isinstance(condition.comparators[0], ast.Constant)
                    and condition.comparators[0].value == "__main__"
                ):
                    continue
                yield stmt.body

    def entrypoint(self, symbol):
        """Read literal settings from a no-argv script entry point."""
        calls = []
        for body in self.entry_blocks():
            for part in body:
                if not isinstance(part, ast.Expr) or not isinstance(part.value, ast.Call):
                    continue
                call = part.value
                if name(call.func) in (symbol, symbol + ".main") and not call.args:
                    if all(kw.arg != "args" for kw in call.keywords):
                        calls.append(call)
        if not calls:
            return False, {}, []
        require(len(calls) == 1)
        call = calls[0]
        evidence = [self.lines_for(call)] if call.keywords else []
        settings = {key: self.argument(value, evidence) for key, value in _fields(call).items()}
        require(not settings.keys() & {"env", "input"})
        return True, settings, evidence

    def invocation(self, call, func_name):
        """Recognize an actual runner call or an explicit Command.main argv."""
        options = {}
        evidence = []
        direct = name(call.func) in (func_name, func_name + ".main")
        if direct:
            fields = _fields(call, ("args",))
            require("args" in fields and not fields.keys() & {"env", "input"})
        else:
            require(isinstance(call.func, ast.Attribute) and call.func.attr == "invoke")
            node = call.func.value
            if call in self.fixture_calls:
                node, source = self.fixture_calls[call]
                evidence.append(source)
            elif isinstance(node, ast.Name) and node.id in self.runners:
                node, end = self.runners[node.id]
                require(node.lineno <= call.lineno <= end)
                evidence.append(self.lines_for(node))
            require(isinstance(node, ast.Call) and self.click_name(node.func) == "CliRunner")
            options = {k: self.argument(n, evidence) for k, n in _fields(node).items()}
            fields = _fields(call, ("cli", "args", "input", "env"))
            require("cli" in fields and name(fields.pop("cli")) == func_name)
        argv = self.argument(fields.pop("args"), evidence) if "args" in fields else []
        if type(argv) is tuple:
            argv = list(argv)
        if type(argv) is str:
            require(not direct)
            argv = shlex.split(argv)
        kwargs = {key: self.argument(value, evidence) for key, value in fields.items()}
        return options, argv, kwargs, [*evidence, self.lines_for(call)]


def parse(code):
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
