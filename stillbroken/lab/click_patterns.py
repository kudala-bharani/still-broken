"""Read Click declaration contracts without evaluating any report expressions."""

from __future__ import annotations

import ast
from copy import copy
import re

from .click_schema import destination
from .click_syntax import Snippet, literal, name, parse, require


def case(spec, proof, summary, limit):
    return {"spec": spec, "evidence": list(dict.fromkeys(proof)), "summary": summary, "limit": limit}


def contract(operation, **fields):
    return {"action": "contract", "operation": operation, **fields}


def _replaced(node, **attrs):
    # Alter only local AST nodes used as syntax records. They never reach
    # the worker. Evidence always comes from the original report.
    result = copy(node)
    if "keywords" in attrs:
        result.keywords = attrs["keywords"]
    if "decorator_list" in attrs:
        result.decorator_list = attrs["decorator_list"]
    if "body" in attrs:
        result.body = attrs["body"]
    return result


def _head(node):
    return node.func if isinstance(node, ast.Call) else node


def _index(node, symbol, index):
    return (
        isinstance(node, ast.Subscript)
        and name(node.value) == symbol
        and isinstance(node.slice, ast.Constant)
        and type(node.slice.value) is int
        and node.slice.value == index
    )


def _choices(source, node):
    """Finite, one-use input data, including mapping keys in value order.

    An identity generator or a projection from a literal mapping is enough
    to distinguish a generator consumed once from a sequence. No callable
    from the report runs, including the lambda used as a sort key.
    """
    require(len(node.generators) == 1)
    loop = node.generators[0]
    require(not loop.ifs and not loop.is_async and isinstance(loop.target, ast.Name))
    symbol = loop.target.id
    values = loop.iter
    order = None
    if isinstance(values, ast.Call) and name(values.func) == "sorted":
        require(len(values.args) == 1 and len(values.keywords) == 1 and values.keywords[0].arg == "key")
        fn = values.keywords[0].value
        require(isinstance(fn, ast.Lambda) and len(fn.args.args) == 1)
        require(
            not (
                fn.args.posonlyargs
                or fn.args.kwonlyargs
                or fn.args.defaults
                or fn.args.vararg
                or fn.args.kwarg
            )
        )
        require(_index(fn.body, fn.args.args[0].arg, 1))
        order = "value"
        values = values.args[0]
    pairs = (
        isinstance(values, ast.Call)
        and isinstance(values.func, ast.Attribute)
        and values.func.attr == "items"
        and not values.args
        and not values.keywords
    )
    if pairs:
        values = values.func.value
    if isinstance(values, ast.Name):
        require(values.id in source.bindings)
        binding, _ = source.bindings[values.id]
        require(binding.end_lineno < node.lineno)
        source.proof.append(source.lines_for(binding))
        values = binding.value
    collection = literal(values)
    if pairs:
        require(_index(node.elt, symbol, 0) and type(collection) is dict)
        if order:
            require(all(type(v) is int for v in collection.values()))
            return sorted(collection, key=lambda key: collection[key])
        return list(collection)
    require(not order and name(node.elt) == symbol and type(collection) in (list, tuple))
    return list(collection)


class Declaration(Snippet):
    """Recognize a single extension to an otherwise ordinary declaration."""

    def __post_init__(self):
        super().__post_init__()
        self.proof = []
        self.legacy_print = False
        self.scalar_obj = False
        self.partial = False
        self.py2 = False
        self.special = []
        self.variant = None
        self.truncated = False

    def _display_state(self, stmt, ctx):
        if (
            ctx
            and isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and name(stmt.targets[0]) == ctx + ".obj"
            and isinstance(stmt.value, ast.Constant)
        ):
            self.scalar_obj = True
            return True
        return super()._display_state(stmt, ctx)

    def _metavar(self, node):
        require(isinstance(node, ast.Call) and not node.args and not node.keywords)
        types = [t for t in self.tree.body if isinstance(t, ast.ClassDef) and t.name == name(node.func)]
        require(len(types) == 1)
        cls = types[0]
        require(cls.end_lineno < node.lineno and not cls.decorator_list and not cls.keywords)
        require(len(cls.bases) == 1 and self.click_name(cls.bases[0]) == "ParamType" and len(cls.body) == 1)
        fn = cls.body[0]
        require(isinstance(fn, ast.FunctionDef) and fn.name == "get_metavar" and not fn.decorator_list)
        require(
            len(fn.args.args) == 2
            and not (
                fn.args.defaults
                or fn.args.posonlyargs
                or fn.args.kwonlyargs
                or fn.args.vararg
                or fn.args.kwarg
            )
        )
        require(len(fn.body) == 1 and isinstance(fn.body[0], ast.Return))
        self.proof.append(self.lines_for(cls))
        return literal(fn.body[0].value)

    def _special_type(self, node, key):
        if self.py2 and isinstance(node, ast.Tuple) and any(name(t) == "unicode" for t in node.elts):
            require(all(name(t) in ("unicode", "str", "int", "float", "bool") for t in node.elts))
            kinds = ["str" if name(t) == "unicode" else name(t) for t in node.elts]
            return {"operation": "tuple"}, {"kind": "Tuple", "types": kinds}
        if not isinstance(node, ast.Call):
            return None, None
        if self.click_name(node.func) == "DateTime":
            require(len(node.args) + len(node.keywords) <= 1)
            formats = None
            if node.args:
                formats = literal(node.args[0])
            elif node.keywords:
                require(node.keywords[0].arg == "formats")
                formats = literal(node.keywords[0].value)
            return {"operation": "datetime", "formats": formats}, None
        if (
            self.click_name(node.func) == "Choice"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.GeneratorExp)
        ):
            require(len(node.keywords) <= 1 and all(k.arg == "case_sensitive" for k in node.keywords))
            typ = {"kind": "Choice", "choices": _choices(self, node.args[0])}
            typ.update((k.arg, literal(k.value)) for k in node.keywords)
            return {"operation": "iterator"}, typ
        if key == "argument" and name(node.func) in self.classes:
            return {"operation": "metavar", "label": self._metavar(node)}, None
        return None, None

    def parameter(self, node, **options):
        if not isinstance(node, ast.Call) or options:
            return super().parameter(node, **options)
        special = typ = None
        keywords = []
        require(len({k.arg for k in node.keywords}) == len(node.keywords))
        for kw in node.keywords:
            if kw.arg == "type":
                variant, typ = self._special_type(kw.value, self.click_name(node.func))
                if variant:
                    require(special is None)
                    special = variant
                    continue
            if kw.arg == "callback" and isinstance(kw.value, ast.Name):
                defs = [
                    fn
                    for fn in self.tree.body
                    if isinstance(fn, ast.FunctionDef) and fn.name == kw.value.id
                ]
                if len(defs) == 1 and len(defs[0].args.args) == 2:
                    fn = defs[0]
                    require(fn.end_lineno < node.lineno and not fn.decorator_list and special is None)
                    require(
                        not (
                            fn.args.defaults
                            or fn.args.kwonlyargs
                            or fn.args.posonlyargs
                            or fn.args.vararg
                            or fn.args.kwarg
                        )
                    )
                    self.proof.append(self.lines[fn.lineno - 1].strip())
                    special = {"operation": "legacy_callback"}
                    continue
            keywords.append(kw)
        p = super().parameter(_replaced(node, keywords=keywords))
        if special:
            if typ:
                p["attrs"]["type"] = typ
            self.special.append((p, special))
        return p

    def declaration(self, func, parent=None, *, declaration_only=False):
        first = func.decorator_list[0]
        retained = []
        help_option = False
        for d in func.decorator_list:
            label = self.click_name(_head(d))
            if label == "help_option":
                require(not help_option and isinstance(d, ast.Call) and not d.args and not d.keywords)
                help_option = True
            elif label == "version_option":
                require(parent is None and isinstance(d, ast.Call) and self.variant is None)
                if len(d.args) == 1 and not d.keywords:
                    value = d.args[0]
                else:
                    require(not d.args and len(d.keywords) == 1 and d.keywords[0].arg == "version")
                    value = d.keywords[0].value
                self.variant = {"operation": "version_option", "version": literal(value)}
            else:
                retained.append(d)
        fn = _replaced(func, decorator_list=retained)
        if parent:
            # A direct call to another declared command consults argv again.
            # Only one unconditional call, to a different sibling, is eligible.
            body = func.body
            head = body[0]
            if isinstance(head, (ast.Expr, ast.Return)) and isinstance(head.value, ast.Call):
                call = head.value
                if (
                    isinstance(call.func, ast.Name)
                    and not call.args
                    and not call.keywords
                    and call.func.id != func.name
                ):
                    siblings = [
                        f
                        for f in self.tree.body
                        if isinstance(f, ast.FunctionDef)
                        and f.name == call.func.id
                        and any(name(_head(d)) == parent + ".command" for d in f.decorator_list)
                    ]
                    if len(siblings) == 1:
                        require(self.variant is None)
                        self.variant = {
                            "operation": "nested_main",
                            "target_fn": call.func.id,
                            "caller_fn": func.name,
                        }
                        self.proof.append(self.lines_for(head))
                        fn = _replaced(fn, body=body[1:] or [ast.copy_location(ast.Pass(), head)])
        if self.legacy_warning:
            require(not parent)
            declaration_only = True
        cmd, proof = super().declaration(fn, parent, declaration_only=declaration_only)
        for i, param in enumerate(cmd["params"]):
            special = next((shape for ref, shape in self.special if ref is param), None)
            if special:
                require(parent is None and self.variant is None)
                self.variant = {"index": i, **special}
                if self.variant["operation"] == "metavar":
                    self.variant["help_option"] = help_option
        if help_option:
            require(self.variant and self.variant["operation"] == "metavar")
        if first is not retained[0]:
            self.proof.append(self.lines_for(first))
        return cmd, proof


_PRINT = re.compile(r"(?m)^([ \t]+)print[ \t]+(?![>(])([^;\r\n]{1,250})(?=\r?$)")
_HEADER = re.compile(r"(?m)^([ \t]*)def [A-Za-z]\w*\([^\n]{0,240}\)[ \t]*:[ \t]*\r?$")


def _shadowed(item):
    """Do not treat a replacement object as an original Click API."""
    reserved = item.click_aliases | set(item.imports)
    for statement in item.tree.body:
        if isinstance(statement, (ast.FunctionDef, ast.ClassDef)) and statement.name in reserved:
            return True
        if isinstance(statement, ast.ImportFrom) and statement.module not in (
            "click",
            "click.types",
            "click.testing",
        ):
            if any((a.asname or a.name) in reserved for a in statement.names):
                return True
        if isinstance(statement, ast.Import) and any(
            a.name != "click" and (a.asname or a.name) in reserved for a in statement.names
        ):
            return True
    return any(
        isinstance(n, (ast.Name, ast.Attribute))
        and isinstance(n.ctx, ast.Store)
        and name(n).partition(".")[0] in reserved
        for n in ast.walk(item.tree)
    )


def source(code, text):
    """Salvage declaration data when a Python 2 print or missing body prevents parsing."""
    if len(code) > 7000:
        return None
    parsed = parse(code)
    legacy = truncated = partial = False
    if parsed is None:
        simplified, count = _PRINT.subn(r"\1pass", code)
        if 0 < count <= 12 and all(
            parse("print(" + match[2] + ")") is not None for match in _PRINT.finditer(code)
        ):
            parsed = parse(simplified)
            legacy = parsed is not None
    if parsed is None:
        defs = list(_HEADER.finditer(code))
        if len(defs) != 1:
            return None
        header = defs[0]
        tail = code[header.end() :].strip()
        # A malformed body is relevant only for isolated, pre-callback checks.
        if tail and not all(
            not line.strip() or line.startswith((" ", "\t")) for line in code[header.end() :].splitlines()
        ):
            return None
        partial = True
        truncated = bool(tail)
        parsed = parse(code[: header.end()].rstrip() + "\n" + header[1] + "    pass\n")
    if parsed is None:
        return None
    item = Declaration(code, parsed.tree)
    if _shadowed(item):
        return None
    item.legacy_warning = "legacy parameter callback" in text.lower()
    item.legacy_print = legacy
    item.partial = partial
    item.truncated = truncated
    item.py2 = bool(re.search(r"(?i)\bpython\s*2(?:\.|\b)", text)) and not any(
        isinstance(n, (ast.FunctionDef, ast.ClassDef))
        and n.name == "unicode"
        or isinstance(n, ast.Name)
        and n.id == "unicode"
        and isinstance(n.ctx, ast.Store)
        for n in ast.walk(item.tree)
    )
    return item


_BIND = re.compile(
    r"\b([A-Za-z]\w{0,62})\(\) (?:got an unexpected keyword argument ['\"](\w+)['\"]|"
    r"missing 1 required (?:keyword-only |positional )?argument: ['\"](\w+)['\"])"
)


def _binding(text, item, fn, proof):
    messages = [m for m in _BIND.finditer(text) if m[1] == fn.name]
    require(len(messages) == 1)
    msg = messages[0]
    args = fn.args
    require(not (args.kwarg or args.vararg or args.posonlyargs or args.kwonlyargs))
    require(not any(isinstance(n, ast.Call) for n in args.defaults))
    names = [arg.arg for arg in args.args]
    params = []
    passed = False
    for d in fn.decorator_list:
        key = item.click_name(_head(d))
        if (
            key in ("command", "group")
            or isinstance(_head(d), ast.Attribute)
            and _head(d).attr == "command"
        ):
            continue
        if key in ("pass_context", "pass_obj"):
            require(not passed and names)
            passed = True
            names = names[1:]
            continue
        if key == "version_option":
            require(isinstance(d, ast.Call) and not d.keywords and d.args)
            continue
        params.append(item.parameter(d))
    require(params and not item.special)
    required = names[: len(names) - len(args.defaults)]
    keys = {destination(p) for p in params}
    if msg[2]:
        require(msg[2] not in names)
        aliases = {d.lstrip("-+/").lower().replace("-", "_") for p in params for d in p["decls"]}
        require(msg[2] in aliases)
        if msg[2] not in keys:
            require(re.search(r"(?i)\b(?:works|working|success|first|instead|second)\b", text))
    else:
        require(msg[3] in required and msg[3] not in keys)
    return case(
        contract("binding", params=params, required=required, optional=names[len(required) :]),
        [proof, msg[0]],
        "Compare Click parameter names with the " + fn.name + " signature",
        "Compares exposed Click keywords with required callback names. Context decorators are accounted for. No handler, application object or version lookup runs.",
    )


def _path(item, node):
    return (
        isinstance(node, ast.Call)
        and item.click_name(node.func) == "Path"
        and len(node.args) <= 1
        and all(isinstance(arg, ast.Constant) for arg in node.args)
        and len({k.arg for k in node.keywords}) == len(node.keywords)
        and all(
            k.arg in {"exists", "writable", "readable", "file_okay", "dir_okay", "resolve_path"}
            and isinstance(k.value, ast.Constant)
            and type(k.value.value) is bool
            for k in node.keywords
        )
    )


def _parameter_claim(text, item, d):
    label = item.click_name(d.func)
    require(label in ("option", "argument", "version_option"))
    proof = item.lines_for(d)
    fields = {k.arg: k.value for k in d.keywords}
    require(None not in fields and len(fields) == len(d.keywords))
    if label == "version_option":
        require(not d.args and fields.keys() == {"version", "param_decls"})
        error = re.search(r"\b(?:TypeError|ValueError)\b", text)
        require(error)
        return case(
            contract(
                "version_declaration",
                version=literal(fields["version"]),
                param_decls=literal(fields["param_decls"]),
            ),
            [proof, error[0]],
            "Check version_option keyword handling",
            "Only the literal version decorator is applied to a fixed callback. No distribution lookup or application invocation runs.",
        )
    if label == "option" and _path(item, fields.get("default")) and _path(item, fields.get("type")):
        stack = re.search(r"(?m)^.*(?:in get_default|self\.default\(\)).{0,60}$", text)
        error = re.search(
            r"(?m)^TypeError: .*?(?:required positional argument|missing).*?['\"]value['\"]", text
        )
        require(stack and error and fields.keys() == {"type", "default"})
        return case(
            contract("callable_default", decls=[literal(a) for a in d.args]),
            [proof, stack[0].strip(), error[0]],
            "Check a Click Path object used as an option default",
            "Calls get_default with inert Path objects. Constructor flags and filenames are omitted. No value is converted and no path is accessed.",
        )
    if (
        label == "option"
        and fields.get("prompt")
        and fields.get("hide_input")
        and literal(fields["hide_input"]) is True
    ):
        empty = re.search(
            r"(?i)\b(?:enter(?:s|ing)?|accept(?:s|ing)?|typ(?:e|es|ing)) (?:an? )?empty (?:string|line|input)\b",
            text,
        )
        require(
            empty
            and re.search(
                r"(?i)(?:keep\w* (?:ask|request)|reprompt|re-prompt|repeated|again|won.t accept)", text
            )
        )
        p = item.parameter(_replaced(d, keywords=[k for k in d.keywords if k.arg != "hide_input"]))
        return case(
            contract("hidden_empty", param=p),
            [proof, empty[0]],
            "Send an empty line to the hidden option prompt",
            "Only the option prompt is tested, using one blank reply followed by EOF. No secret, application body or command-line arguments are required."
            + (" The example's callback body does not parse." if item.truncated else ""),
        )
    if label == "argument":
        require(len(d.args) > 1 or "help" in fields)
        evidence = re.search(
            r"(?i)\b(?:parameter name|argument name|metavar|help text|TypeError|ValueError)\b", text
        )
    else:
        require(
            "nargs" in fields
            and literal(fields["nargs"]) in (0, -1)
            or any(isinstance(a, ast.Constant) and type(a.value) in (int, float) for a in d.args)
        )
        evidence = re.search(
            r"(?i)\b(?:AttributeError|TypeError|ValueError|raises?|unexpected|error|fails?)\b", text
        )
    require(evidence)
    # Multiple failing decorators can be present. A traceback identifying
    # one specific declaration should take precedence over the others.
    if re.search(r"(?m)^[ \t]*File [^\r\n]*, line \d+[^\r\n]*\r?\n[ \t]+@\w+\.(?:option|argument)\(", text):
        require(text.count(proof) >= 2)
    path = _path(item, fields.get("type"))
    p = item.parameter(_replaced(d, keywords=[k for k in d.keywords if not (path and k.arg == "type")]))
    return case(
        contract("declaration", param=p, path=path),
        [proof, evidence[0]],
        "Check whether Click accepts the " + label + " declaration",
        "Constructs the decorator and reads the resulting name and usage if accepted. No arguments are parsed."
        + (" A plain Path preserves the type while omitting filesystem settings." if path else ""),
    )


def declarations(text, item):
    for fn in item.tree.body:
        if not isinstance(fn, ast.FunctionDef) or not fn.decorator_list:
            continue
        proof = "".join(item.lines[fn.decorator_list[0].lineno - 1 : fn.lineno]).strip()
        try:
            yield _binding(text, item, fn, proof)
        except ValueError:
            pass
        for d in fn.decorator_list:
            if isinstance(d, ast.Call):
                try:
                    yield _parameter_claim(text, item, d)
                except ValueError:
                    continue
