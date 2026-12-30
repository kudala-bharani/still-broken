"""Keep displayed output, local declarations and changed inputs out of report bindings.

Python syntax is inspected only by the resource-limited parser. The host blanks
lines while retaining their original numbers for review.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import sys

from . import expressions

PARSER = Path(__file__).with_name("patterns.py")
_PROMPT = re.compile(r"^\s*(?:>>>|In \[\d+\]:) ")
_CONTINUATION = re.compile(r"^\s*\.\.\. ")
_LOG = re.compile(
    r"^\s*(?:`{3,}|~{3,})(?:text|txt|plain(?:text)?|output|log|traceback|console-output)\s*$", re.I
)


def _lines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def outputs(text):
    """Mask REPL output before any of the parsers can mistake it for a name or value."""
    output = set()
    fence = ""
    prompted = log = False
    for i, raw in enumerate(_lines(text), 1):
        line = re.sub(r"^\s*> (?!>)", "", raw)
        if fence and line.lstrip().startswith(fence):
            fence = ""
            log = prompted = False
        elif not fence and (opening := re.match(r"^\s*(`{3,}|~{3,})[\w.+ -]*$", line)):
            fence = opening[1]
            log = bool(_LOG.fullmatch(line))
            prompted = False
        elif log:
            output.add(i)
        elif _PROMPT.match(line):
            prompted = True
        elif not line.strip() and not fence:
            prompted = False
        elif prompted and line.strip() and not _CONTINUATION.match(line):
            output.add(i)
    return output


def blank(text, positions):
    return "\n".join("" if n in positions else s for n, s in enumerate(_lines(text), 1))


@dataclass(frozen=True)
class Report:
    quoted: str
    typed: str
    blocked: bool


def inspect(text):
    """Fail closed on parser exhaustion. Never ask a model to reconstruct an unsafe input."""
    if not text or len(text) > 32000:
        return Report("", "", True)
    try:
        proc = subprocess.run(
            [sys.executable, "-IBS", "-X", "utf8", str(PARSER), "blocked"],
            input=text.encode(),
            capture_output=True,
            timeout=3,
            check=True,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        )
        blocked = {int(n) for n in proc.stdout.split()}
    except (OSError, subprocess.SubprocessError, ValueError):
        return Report("", "", True)
    quoted = blank(text, blocked)
    return Report(quoted, blank(quoted, outputs(text)), bool(blocked))


def _root(node):
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _assigned(statement):
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
        target = statement.targets[0]
    elif isinstance(statement, ast.AnnAssign):
        target = statement.target
    else:
        return None
    return target.id if isinstance(target, ast.Name) else None


def _loaded(stmt):
    return {
        node.id for node in ast.walk(stmt) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }


def _unsupported_method(stmt, shadows):
    """Substituting a value across arbitrary setup would change the test."""
    for method in stmt.body:
        if not isinstance(method, ast.FunctionDef):
            continue
        if _loaded(method).intersection(shadows):
            return True
        body = _Scope()
        for row in method.body:
            if _assigned(row) == "self" or body.unsafe(row):
                return True
    return False


class _Scope:
    def __init__(self):
        self.invalid = set()
        self.locals = {}
        self.mutable = set()
        self.wildcard = False

    def invalidate(self, name):
        if name in self.locals:
            self.invalid.update(self.locals[name])

    def unsafe(self, stmt):
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for part in stmt.names:
                if part.name == "*":
                    self.wildcard = True
                local = part.asname or part.name.split(".")[0]
                self.invalid.discard(local)
                self.locals.pop(local, None)
            return self.wildcard
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            self.invalid.add(stmt.name)
            return self.wildcard or (
                isinstance(stmt, ast.ClassDef) and _unsupported_method(stmt, self.invalid)
            )
        used = _loaded(stmt)
        blocked = self.wildcard or bool(self.invalid.intersection(used))
        assigned = _assigned(stmt)
        # Reusing the same literal after a receiver call can drop a mutation.
        # Retire aliases together, even when the return value was discarded.
        touched = set()
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    receiver = _root(node.func.value)
                    if receiver in self.locals:
                        touched.add(receiver)
                if not isinstance(node.func, ast.Name) or node.func.id not in (
                    "len",
                    "print",
                    "tuple",
                    "list",
                    "bool",
                    "str",
                    "reversed",
                    "sorted",
                    "hash",
                    "sum",
                    "all",
                    "any",
                ):
                    for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                        if isinstance(arg, ast.Name) and arg.id in self.locals and self.locals[arg.id]:
                            if self.locals[arg.id].intersection(self.mutable):
                                touched.add(arg.id)
            elif isinstance(node, (ast.Subscript, ast.Attribute)) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                touched.add(_root(node))
            elif isinstance(node, (ast.AugAssign, ast.NamedExpr)):
                touched.add(_root(node.target))
        for name in touched:
            self.invalidate(name)
        if assigned:
            prior = self.locals.pop(assigned, set())
            prior.discard(assigned)
            self.mutable.discard(assigned)
            value = stmt.value
            if isinstance(value, ast.Name) and value.id in self.locals:
                group = self.locals[value.id]
                group.add(assigned)
                if group.intersection(self.mutable):
                    self.mutable.add(assigned)
            else:
                group = {assigned}
                if isinstance(value, (ast.List, ast.Dict, ast.Set)):
                    self.mutable.add(assigned)
            self.locals[assigned] = group
            if blocked:
                self.invalid.add(assigned)
            else:
                self.invalid.discard(assigned)
        return blocked


def blocked_lines(text):
    """Track invalidated inputs per code block, preserving independent examples."""
    blocked = set()
    for lines in expressions._parts(blank(text, outputs(text))):
        if not lines:
            continue
        state = _Scope()
        for tree, offset in expressions._chunks(lines):
            for stmt in tree.body:
                if state.unsafe(stmt):
                    blocked.update(range(stmt.lineno + offset, stmt.end_lineno + offset + 1))
    return sorted(blocked)
