"""Read Click declarations as data. Syntax nodes are never compiled or executed."""

from __future__ import annotations

import ast
import shlex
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
        stores = Counter(
            n.id for n in ast.walk(self.tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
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
                if any(self.click_name(base) == "ParamType" for base in node.bases):
                    self.classes.add(node.name)
            elif isinstance(node, ast.FunctionDef):
                self.functions.add(node.name)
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
                if stores[target] == 1 and self.click_name(node.value.func) == "CliRunner":
                    self.runners[target] = (node.value, len(self.lines))
        # A runner inside a test function must be local to that function.
        for fn in self.tree.body:
            if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test"):
                for stmt in fn.body:
                    if (
                        isinstance(stmt, ast.Assign)
                        and len(stmt.targets) == 1
                        and isinstance(stmt.value, ast.Call)
                    ):
                        key = name(stmt.targets[0])
                        if stores[key] == 1 and self.click_name(stmt.value.func) == "CliRunner":
                            self.runners[key] = (stmt.value, fn.end_lineno)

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
        return [self.lines_for(assignment) for key, assignment in self.constants.items() if key in names]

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
            binding = self.constants.get(name(fields.get("choices")))
            if binding is not None:
                require(binding.lineno < node.lineno)
                fields["choices"] = binding.value
            opts = {key: literal(arg) for key, arg in fields.items()}
            require(type(opts.get("choices")) in (list, tuple) and "kind" not in opts)
            opts["choices"] = list(opts["choices"])
            return {"kind": key, "case_sensitive": True, **opts}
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
        for item in node.keywords:
            require(item.arg is not None and item.arg not in attrs)
            if item.arg == "type":
                attrs["type"] = self._converter(item.value) if count else self.kind(item.value)
            else:
                attrs[item.arg] = _data(item.value)
        return {"kind": key.lower(), "decls": decls, "attrs": attrs}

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

    def _static_echo(self, func):
        """Only literal echo lines can contribute to a stream measurement.

        Simple display-only callbacks are otherwise replaced with the capture
        callback. Reject application logic that could alter command behavior.
        """
        rows = []
        literal_only = True
        for stmt in func.body:
            if isinstance(stmt, ast.Pass):
                continue
            if isinstance(stmt, ast.Return) and (stmt.value is None or isinstance(stmt.value, ast.Name)):
                continue
            require(isinstance(stmt, ast.Expr))
            if isinstance(stmt.value, ast.Constant):
                continue
            call = stmt.value
            require(isinstance(call, ast.Call))
            if name(call.func) == "print":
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

    def declaration(self, func, parent=None):
        root, *decorators = func.decorator_list
        target = root.func if isinstance(root, ast.Call) else root
        if parent is not None:
            require(name(target) == parent + ".command")
            kind = "command"
        else:
            kind = self.click_name(target)
            require(kind in ("group", "command"))
        attrs = _keywords(root, ("name",)) if isinstance(root, ast.Call) else {}
        label = attrs.pop("name", func.name.lower().replace("_", "-"))
        doc = ast.get_docstring(func, clean=False)
        if doc and "help" not in attrs:
            attrs["help"] = doc
        params = [
            self.parameter(d) for d in decorators if self.click_name(d) not in ("pass_context", "pass_obj")
        ]
        command = {"name": label, "params": params, "attrs": attrs}
        if any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "get_parameter_source"
            for call in ast.walk(func)
        ):
            command["sources"] = True
        if kind == "group":
            command["commands"] = []
        echo = self._static_echo(func)
        if echo:
            command["echo"] = echo
        excerpt = self.lines_for(root, func if echo or command.get("sources") else func.body[0])
        return command, [*self.constants_for(*decorators), excerpt]

    def constructor(self, statement):
        require(len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name))
        node = statement.value
        require(isinstance(node, ast.Call) and self.click_name(node.func) == "Command")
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
        return statement.targets[0].id, command, [*self.constants_for(node), self.lines_for(statement)]

    def commands(self):
        for func in self.tree.body:
            try:
                if isinstance(func, ast.Assign):
                    yield self.constructor(func)
                    continue
                if not isinstance(func, ast.FunctionDef) or not func.decorator_list:
                    continue
                command, evidence = self.declaration(func)
                if "commands" in command:
                    for sub in self.tree.body:
                        if not isinstance(sub, ast.FunctionDef) or not sub.decorator_list:
                            continue
                        first = sub.decorator_list[0]
                        head = first.func if isinstance(first, ast.Call) else first
                        if name(head) == func.name + ".command":
                            child, excerpt = self.declaration(sub, func.name)
                            command["commands"].append(child)
                            evidence.extend(excerpt)
                yield func.name, command, evidence
            except ValueError:
                continue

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
            if isinstance(node, ast.Name) and node.id in self.runners:
                node, end = self.runners[node.id]
                require(node.lineno <= call.lineno <= end)
                evidence.append(self.lines_for(node))
            require(isinstance(node, ast.Call) and self.click_name(node.func) == "CliRunner")
            options = _keywords(node)
            fields = _fields(call, ("cli", "args", "input", "env"))
            require("cli" in fields and name(fields.pop("cli")) == func_name)
        argv = literal(fields.pop("args")) if "args" in fields else []
        if type(argv) is tuple:
            argv = list(argv)
        if type(argv) is str:
            require(not direct)
            argv = shlex.split(argv)
        kwargs = {key: literal(value) for key, value in fields.items()}
        return options, argv, kwargs, [*evidence, self.lines_for(call)]
