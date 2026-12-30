"""Lower a small, typed expression to a reviewable call and trusted Python templates.

The parser is untrusted. Only verified source identifiers, constants selected
below and repr() of validated primitive data can enter the generated module.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

from . import contract, probe_worker, regression
from .contract import Catalog, fingerprint, qualified, wire

PARSER = Path(__file__).with_name("notation.py")
SUPPORTED = frozenset(
    {"len", "str", "list", "tuple", "sorted", "bool", "sum", "any", "all", "hash", "next"}
)
ERROR = "Use a small expression with public indexed methods and literal inputs."
MAX_BYTES = 16_384
MAX_CALLS = 6


def _parse(text, *, report=False):
    if type(text) is not str or len(text) > (32000 if report else 8192):
        raise ValueError(ERROR)
    try:
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(PARSER), "report" if report else "call"],
            input=text.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
            timeout=3,
            check=True,
        )
        if len(proc.stdout) > 2_500_000:
            raise ValueError
        if report:
            return [json.loads(line) for line in proc.stdout.splitlines()]
        return json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(ERROR) from None


def _require(ok, message=ERROR):
    if not ok:
        raise ValueError(message)


@dataclass(frozen=True)
class Step:
    display: str
    value: str
    symbol: dict | None = None
    owner: dict | None = None


@dataclass(frozen=True)
class Program:
    call: str
    symbol: dict
    steps: tuple[str, ...]
    imports: tuple[str, ...]
    result: str
    features: tuple[str, ...]
    calls: int

    @property
    def spec(self):
        return {"expression": self.call}

    def lines(self, expected=None):
        """Common setup. Only the final operation belongs in an expected exception context."""
        if expected is None:
            return [*self.steps, f"return {self.result}"]
        contract.validate_expected(expected, optional=False)
        if expected["status"] == "exception":
            return [
                *self.steps,
                "with self.assertRaises(Exception) as raised:",
                f"    {self.result}",
                f"self.assertEqual(type(raised.exception).__name__, {expected['exception']!r})",
            ]
        return [
            *self.steps,
            f"actual = {self.result}",
            *regression._typed_assertions(contract.decode(expected["value"])),
        ]

    def artifact(self, expected):
        def indent(line):
            return "        " + line if line else ""

        tag = fingerprint([self.spec, expected])[:16]
        source = "\n".join(
            [
                f'"""Regression check {tag}. Run with the intended package installed."""',
                "",
                "import inspect",
                "import unittest",
                "",
                *self.imports,
                "",
                "",
                "class RegressionTest(unittest.TestCase):",
                "    def test_reported_behavior(self):",
                *map(indent, self.lines(expected)),
                "",
                "",
                'if __name__ == "__main__":',
                "    unittest.main()",
                "",
            ]
        )
        sha = hashlib.sha256(source.encode()).hexdigest()
        return {"filename": "test_regression_" + sha[:12] + ".py", "sha256": sha, "source": source}

    def stage(self, files):
        # Failures in a binding, an intermediate operation or a constructor
        # cannot be counted as an exception from the final observation.
        prep = []
        if self.steps:
            prep = [
                "    try:",
                *("        " + s for s in self.steps),
                "    except Exception as error:",
                "        raise ImportError('Could not prepare the observation') from error",
            ]
        body = "\n".join(
            ["import inspect", *self.imports, "", "def observe():", *prep, f"    return {self.result}", ""]
        ).encode()
        module = "observation_" + hashlib.sha256(body).hexdigest()[:16]
        _require(
            module + ".py" not in files and module + "/__init__.py" not in files,
            "The temporary check name is already in use.",
        )
        return (
            {**files, module + ".py": body},
            {"module": module, "function": "observe", "args": [], "kwargs": {}},
        )


def _public(name):
    _require(probe_worker._public(name))
    return name


def _name(name):
    _require(type(name) is str and len(name) <= 512)
    parts = name.split(".")
    _public(parts[0])
    for part in parts[1:-1]:
        _require(probe_worker._public(part, nested=True))
    _public(parts[-1])
    return name


def _parent_rows(catalog, row):
    """Read a simple class header from the indexed snapshot, ignoring dynamic bases."""
    text = catalog.snapshot.source(row["path"], row["line"], row["line"] + 4)
    header = re.search(r"(?m)^class\s+" + re.escape(row["name"]) + r"\s*\(([^()\n]{1,240})\)\s*:", text)
    if not header:
        return
    for base in header[1].split(","):
        identifier = base.strip()
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.]{0,127}", identifier):
            continue
        try:
            parent = catalog.resolve(identifier, short=True)
        except ValueError:
            continue
        if parent["kind"] == "class" and row["module"].split(".")[0] == parent["module"].split(".")[0]:
            yield parent


def _method(catalog, owner, name):
    _require(owner and owner["kind"] == "class")
    layer = [owner]
    seen = set()
    for _ in range(5):
        matches = {}
        parents = []
        for cls in layer[:8]:
            label = qualified(cls)
            if label in seen:
                continue
            seen.add(label)
            matches.update(catalog.methods.get((cls["module"], cls["name"], name), {}))
            parents.extend(_parent_rows(catalog, cls))
        if matches:
            _require(len(matches) == 1, "Choose a method defined by one unambiguous class.")
            return next(iter(matches.values()))
        layer = parents
    raise ValueError("The method is absent from this indexed class.")


def _output_type(catalog, row, owner):
    signature = row["signature"]
    hint = signature.rsplit(" -> ", 1)[-1].strip(" '\"") if " -> " in signature else ""
    if hint in ("Self", "typing.Self", "T") or not hint and row.get("binding") == "class":
        return owner
    if hint and re.fullmatch("[A-Za-z][A-Za-z0-9_.]{0,127}", hint):
        try:
            possible = catalog.resolve(hint, short=True)
            if (
                possible["kind"] == "class"
                and row["module"].split(".")[0] == possible["module"].split(".")[0]
            ):
                return possible
        except ValueError:
            pass
    return None


class Builder:
    def __init__(self, catalog):
        self.catalog = catalog
        self.imports = {}
        self.setup = []
        self.features = []
        self.variables = 0
        self.calls = 0
        self.count = 0
        self.public_package = None

    def hold(self, step):
        self.variables += 1
        _require(self.variables <= 14)
        name = f"value_{self.variables}"
        self.setup.append(f"{name} = {step.value}")
        return name

    def ref(self, name, row):
        if name not in contract.names(row):
            name = qualified(row)
        _name(name)
        module, _, fn = name.rpartition(".")
        package = module.split(".")[0]
        _require(bool(module) and package not in sys.stdlib_module_names)
        path = module.replace(".", "/")
        _require(
            path + ".py" in self.catalog.snapshot.files
            or path + "/__init__.py" in self.catalog.snapshot.files
        )
        if not self.public_package:
            self.public_package = package
        _require(package == self.public_package, "Choose functions from a single local package.")
        if name not in self.imports:
            self.imports[name] = (f"api_{len(self.imports) + 1}", f"from {module} import {fn}")
        return name, self.imports[name][0]

    def inputs(self, values, kwargs, depth):
        _require(type(values) is list and type(kwargs) is dict and len(values) + len(kwargs) <= 48)
        display = []
        code = []
        for label, part in [
            *(("", v) for v in values),
            *[(f"{_public(k)}=", v) for k, v in kwargs.items()],
        ]:
            _require(type(part) is list and len(part) >= 2)
            tag = part[0]
            if tag in ("input", "number", "big", "range", "iter"):
                _require(len(part) == 2)
                val = part[1]
                if tag == "input":
                    rendered = repr(probe_worker._input(val))
                elif tag == "big":
                    _require(
                        type(val) is str
                        and re.fullmatch(r"-?[1-9][0-9]{0,77}", val)
                        and int(val).bit_length() <= 256
                    )
                    rendered = str(int(val))
                elif tag == "range":
                    _require(
                        type(val) is list
                        and 1 <= len(val) <= 3
                        and all(type(n) is int and n.bit_length() <= 53 for n in val)
                    )
                    _require(len(range(*val)) <= 8192)
                    rendered = "range(" + ", ".join(str(n) for n in val) + ")"
                elif tag == "number":
                    _require(type(val) is str and val in ("-inf", "inf", "nan"))
                    rendered = f"float({val!r})"
                else:
                    _require(type(val) in (str, dict, list))
                    rendered = f"iter({probe_worker._input(val)!r})"
                if tag != "input":
                    self.features.append(tag)
                display.append(label + rendered)
                code.append(label + rendered)
            else:
                nested = self.expr(part, depth + 1)
                display.append(label + nested.display)
                code.append(label + self.hold(nested))
                self.features.append("argument")
        return ", ".join(display), ", ".join(code)

    def invoke(self, tree, depth):
        self.calls += 1
        _require(self.calls <= MAX_CALLS)
        owner = None
        if tree[0] == "call":
            _, target, args, kw = tree
            _name(target)
            try:
                row = self.catalog.resolve(target, short=True)
            except ValueError:
                target, sep, attr = target.rpartition(".")
                _require(sep)
                owner = self.catalog.resolve(target, short=True)
                display, fn = self.ref(target, owner)
                row = _method(self.catalog, owner, _public(attr))
                _require(
                    row["binding"] in ("class", "static"),
                    "Instantiate this class before calling its method.",
                )
                self.features.append(row["binding"])
                display += "." + attr
                fn += "." + attr
            else:
                display, fn = self.ref(target, row)
                if row["kind"] == "class":
                    owner = row
        else:
            _, parent, attr, args, kw = tree
            name = _public(attr)
            base = self.expr(parent, depth + 1)
            owner = base.owner
            row = _method(self.catalog, owner, name)
            _require(row["binding"] == "instance")
            variable = self.hold(base)
            # A class factory may return an unrelated value. Check the runtime class.
            self.setup.extend(
                [
                    f"if not any(t.__name__ == {owner['name']!r} and t.__module__ == {owner['module']!r} for t in type({variable}).__mro__):",
                    "    raise TypeError('Unexpected receiver type')",
                ]
            )
            fn = f"{variable}.{name}"
            display = base.display + "." + name
            self.features.append("method")
        shown, actual = self.inputs(args, kw, depth)
        # Indexing has already removed a bound receiver from the parameter list.
        contract._bind({**row, "binding": "instance"}, args, kw)
        self.setup.append(f"inspect.signature({fn}).bind({actual})")
        inferred = owner if row["kind"] == "class" else _output_type(self.catalog, row, owner)
        return Step(f"{display}({shown})", f"{fn}({actual})", row, inferred)

    def expr(self, tree, depth=0, *, in_pair=False):
        self.count += 1
        _require(type(tree) is list and tree and type(tree[0]) is str and depth <= 8 and self.count <= 20)
        tag = tree[0]
        if tag in ("call", "method"):
            return self.invoke(tree, depth)
        self.features.append(tag)
        if tag == "compare":
            _, op, one, two = tree
            _require(depth == 0 and type(op) is str and op in ("==", "!=", "<", "<=", ">", ">="))
            left = self.expr(one, depth + 1, in_pair=True)
            a = self.hold(left)
            right = self.expr(two, depth + 1, in_pair=True)
            b = self.hold(right)
            return Step(f"{left.display} {op} {right.display}", f"{a} {op} {b}", left.symbol)
        if tag == "view":
            _, view, inner = tree
            _require(type(view) is str and view in SUPPORTED and (view != "hash" or in_pair))
            value = self.expr(inner, depth + 1)
            slot = self.hold(value)
            return Step(f"{view}({value.display})", f"{view}({slot})", value.symbol)
        _, inner, item = tree
        base = self.expr(inner, depth + 1)
        if tag == "index":
            _require(type(item) in (int, str) and len(repr(item)) <= 256)
            suffix = f"[{item!r}]"
        elif tag == "slice":
            _require(
                type(item) is list
                and len(item) == 3
                and all(n is None or type(n) is int and n.bit_length() <= 53 for n in item)
                and item[2] != 0
            )
            parts = ["" if n is None else str(n) for n in item]
            suffix = "[" + ":".join(parts if item[2] is not None else parts[:2]) + "]"
        else:
            _require(tag == "attribute")
            suffix = "." + _public(item)
        return Step(base.display + suffix, self.hold(base) + suffix, base.symbol)

    def lower(self, tree):
        try:
            _require(len(wire(tree)) <= MAX_BYTES)
            step = self.expr(tree)
            _require(step.symbol is not None and self.calls >= 1 and len(step.display) <= 8192)
            if tree[0] == "compare":
                _require(sum(int(v[0] == "view" and v[1] == "hash") for v in tree[2:]) in (0, 2))
            imports = tuple(src + " as " + name for name, src in self.imports.values())
            return Program(
                step.display,
                step.symbol,
                tuple(self.setup),
                imports,
                step.value,
                tuple(dict.fromkeys(self.features)),
                self.calls,
            )
        except (KeyError, IndexError, ValueError, TypeError, RecursionError, OverflowError, AttributeError):
            raise ValueError(ERROR) from None


def parse(expression, catalog: Catalog):
    return Builder(catalog).lower(_parse(expression))


def validate(spec, catalog: Catalog):
    _require(type(spec) is dict and set(spec) == {"expression"})
    program = parse(spec["expression"], catalog)
    _require(program.spec == spec)
    return program


def examples(text, catalog: Catalog):
    try:
        rows = _parse(text, report=True)
    except ValueError:
        return []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    found = []
    seen = set()
    for row in rows:
        try:
            p = Builder(catalog).lower(row["tree"])
            # The original parser handles single calls. Keep only new expression forms.
            if not p.features or p.features == ("method",):
                continue
            contract.validate_expected(row["expected"])
            start, end = row["line"], row["end"]
            _require(type(start) is int and type(end) is int and 1 <= start <= end <= len(lines))
            key = (p.call, fingerprint(row["expected"]))
            if key not in seen:
                seen.add(key)
                found.append(
                    {
                        "spec": p.spec,
                        "expected": row["expected"],
                        "evidence": "\n".join(lines[start - 1 : end])[:1200],
                        "basis": "\n".join(lines[start - 1 : end])[:600] if row["expected"] else "",
                        "origin": "literal",
                        "line": start,
                        "assigned": bool(row["assigned"]),
                        "features": p.features,
                        "name": qualified(p.symbol),
                    }
                )
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError):
            continue
    return found
