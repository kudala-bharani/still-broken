#!/usr/bin/env python3
"""Verify the local test index offline. Only --refresh reads the pinned public archives."""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import re
import tarfile
import urllib.request
from pathlib import Path
from typing import NamedTuple


ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "stillbroken" / "test-index.json"
NOTICES = ROOT / "docs" / "test-notices.txt"
INDEX_DIGEST = "671b3a931c43d2baee540c9e298f1accda4d7231d0e2a6b0b1445c2dfa403ccc"
NOTICES_DIGEST = "2b43bbce3b474aa6a9b4238c11c876f7f81b1ee9e8a6eb8183ec952e6cb66b1b"


class Release(NamedTuple):
    package: str
    repo: str
    tag: str
    ref: str
    sha256: str
    license_file: str

    @property
    def version(self) -> str:
        return self.tag.removeprefix("v")

    @property
    def url(self) -> str:
        return f"https://codeload.github.com/{self.repo}/tar.gz/refs/tags/{self.tag}"


RELEASES = (
    Release(
        "click", "pallets/click", "8.5.1", "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1",
        "a555e4e099a2f24086a8ffe57016cd16610e1a9525d9cbcaeb8d084496ddba20", "LICENSE.txt",
    ),
    Release(
        "click", "pallets/click", "8.1.8", "934813e4d421071a1b3db3973c02fe2721359a6e",
        "33b16b4899d3deda7be154c0be415d898511abf928c988972cd97c4d90444a18", "LICENSE.txt",
    ),
    Release(
        "pydash", "dgilland/pydash", "v8.1.0", "f46de3669742c075e5379c1e193c86c1c2c70dc2",
        "af657d37fdec77df85dc9976884add9412ba47a157da50edc083e0a839ced3e3", "LICENSE.rst",
    ),
    Release(
        "jsonpath-ng", "jsonpath-ng/jsonpath-ng", "v1.18.0", "e760034c45d564c656ce050eed3dedf61efdd36f",
        "e30899579077e14b1c74cb360f570fb82bebcb4684e06bf59191ff8931f5774f", "LICENSE",
    ),
)

# Exclude type-checking, microbenchmarks and executable builds. Keep ordinary
# test definitions including marked tests. Parameter sets share a row.
EXCLUDED = ("tests/pytest_mypy_testing/", "tests/benchmarks/", "tests/pyinstaller/")
TEST_PATH = re.compile(r"tests/(?:\w+/)*(?:test_\w+|\w+_test)\.py", re.ASCII)
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
NOISE = set("""
    actual args case cli cls cmd expect expected foo function id ids kwargs mark monkeypatch param
    parametrize pytest raises reason result runner self skipif tmp_path usefixtures warns xfail
    append assert_called_once deepcopy encode decode getvalue join readouterr setattr setitem splitlines
    bool bytearray bytes dict enumerate float frozenset getattr hasattr int isinstance issubclass iter
    len list object range repr reversed set sorted str super tuple zip
""".split())
BUILTIN_CALLS = set("all any callable dir exec hash map max min next print round sum type vars".split())


def imports(scope) -> dict[str, str]:
    """Map bound names to their original imports, including 'import pydash as _'."""
    names = {}
    for node in scope.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                names[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module or ''}.{alias.name}"
    return names


def symbols(nodes, bound: dict[str, str], package: str) -> tuple[set[str], set[str]]:
    """Keep identifier spelling and API aliases. Never read literals, comments or docstrings."""
    calls, terms = set(), set()
    for root in nodes:
        for item in ast.walk(root):
            expr = item.func if isinstance(item, ast.Call) else item
            if isinstance(expr, (ast.keyword, ast.arg)):
                name = expr.arg
            elif isinstance(expr, (ast.Name, ast.Attribute)):
                base = expr
                while isinstance(base, ast.Attribute):
                    base = base.value
                imported = bound.get(base.id) if isinstance(base, ast.Name) else None
                # With no package hint, preserve imported names so a local checkout
                # doesn't depend on its folder matching an import path.
                if imported and package and imported.split(".")[0] != package:
                    continue  # e.g. pathlib.Path is unrelated to click.Path
                if isinstance(expr, ast.Name):
                    name = (imported or expr.id).split(".")[-1]
                else:
                    name = expr.attr
                if imported:
                    if name != package and len(name) > 1 and not name.startswith("__"):
                        (calls if isinstance(item, ast.Call) else terms).add(name)
                    continue
                if isinstance(expr, ast.Name) and name in BUILTIN_CALLS:
                    continue
            else:
                continue
            if name and len(name) > 1 and name not in NOISE and not name.startswith("__"):
                (calls if isinstance(item, ast.Call) else terms).add(name)
    return calls, terms


def disabled(scope) -> bool:
    return any(
        isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value is False
        and any(isinstance(t, ast.Name) and t.id == "__test__" for t in node.targets)
        for node in scope.body
    )


def fixture(decorator, bound: dict[str, str]) -> bool:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Name):
        return bound.get(target.id) == "pytest.fixture"
    return isinstance(target, ast.Attribute) and target.attr == "fixture"


def definitions(source: bytes, path: str, package: str) -> list[dict]:
    module = ast.parse(source.decode("utf-8"), filename=path)
    bound = imports(module)
    package = package.replace("-", "_")
    # Several suites reuse a module-level parametrization or a named table.
    tables = {
        target.id: stmt.value
        for stmt in module.body if isinstance(stmt, ast.Assign)
        for target in stmt.targets if isinstance(target, ast.Name)
    }
    rows = []

    def visit(scope, parents=(), marks=()):
        if disabled(scope):
            return
        for node in scope.body:
            if isinstance(node, ast.ClassDef):
                is_case = any(
                    (isinstance(b, ast.Attribute) and b.attr == "TestCase")
                    or (isinstance(b, ast.Name) and bound.get(b.id) == "unittest.TestCase")
                    for b in node.bases
                )
                has_init = any(
                    isinstance(n, FUNCTION) and n.name in {"__init__", "__new__"} for n in node.body
                )
                if is_case or (node.name.startswith("Test") and not has_init):
                    visit(node, (*parents, node.name), (*marks, *node.decorator_list))
                continue
            if not isinstance(node, FUNCTION) or not node.name.startswith("test"):
                continue
            decorators = [*marks, *node.decorator_list]
            if any(fixture(dec, bound) for dec in decorators):
                continue
            # Count call sites inside the function. Parameter data and class
            # decorators contribute additional search terms.
            calls, terms = symbols([node.args, *node.body], bound | imports(node), package)
            referenced = {
                expr.id for dec in decorators for expr in ast.walk(dec)
                if isinstance(expr, ast.Name) and expr.id in tables
            }
            decorators.extend(tables[key] for key in sorted(referenced))
            _, extra = symbols(decorators, bound, package)
            rows.append(dict(
                path=path, line=node.lineno, end=node.end_lineno,
                name="::".join((*parents, node.name)), calls=sorted(calls),
                terms=sorted((terms | extra | set(parents)) - calls),
            ))

    visit(module)
    return rows


def snapshot(pin: Release, data: bytes) -> tuple[dict, str]:
    if hashlib.sha256(data).hexdigest() != pin.sha256:
        raise ValueError(f"Unexpected archive digest for {pin.url}")
    tests = []
    prefix = f"{pin.package}-{pin.version}/"
    # No extraction to disk, imports, pytest collection or execution.
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        if archive.pax_headers.get("comment") != pin.ref:
            raise ValueError(f"Archive commit differs for {pin.url}")
        license_text = archive.extractfile(prefix + pin.license_file).read().decode("utf-8")
        for member in sorted(archive.getmembers(), key=lambda m: m.name):
            if not member.isfile() or not member.name.startswith(prefix):
                continue
            path = member.name[len(prefix):]
            if TEST_PATH.fullmatch(path) and not path.startswith(EXCLUDED):
                tests.extend(definitions(archive.extractfile(member).read(), path, pin.package))
    if not tests or len({(t["path"], t["name"]) for t in tests}) != len(tests):
        raise ValueError(f"Missing or duplicate test definitions in {pin.url}")
    return dict(
        package=pin.package, repo=pin.repo, version=pin.version, ref=pin.ref,
        source_url=pin.url, sha256=pin.sha256, tests=tests,
    ), license_text


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Archive redirects are not permitted.")


def fetch(pin: Release) -> bytes:
    with urllib.request.build_opener(NoRedirect).open(pin.url, timeout=30) as source:
        return source.read(2_000_000)


def build() -> tuple[bytes, bytes]:
    snapshots = []
    licenses = {}
    for pin in RELEASES:
        entry, notice = snapshot(pin, fetch(pin))
        snapshots.append(entry)
        label = f"{pin.package} {pin.version}  https://github.com/{pin.repo}/tree/{pin.ref}"
        licenses.setdefault(notice, []).append(label)
    sections = [
        "Upstream test index notices\n===========================",
        "Still Broken derives names, identifiers and line locations from public test\n"
        "modules at the revisions below. The index contains no test bodies or inputs.\n"
        "Matching license texts are included once.",
    ]
    for notice, labels in licenses.items():
        sections.append("-" * 72 + "\n" + "\n".join(labels) + "\n\n" + notice.rstrip("\n"))
    content = json.dumps(dict(schema=1, snapshots=snapshots), separators=(",", ":"))
    return (content + "\n").encode(), ("\n\n".join(sections) + "\n").encode()


def verify(index: bytes, notices: bytes) -> None:
    if hashlib.sha256(index).hexdigest() != INDEX_DIGEST:
        raise ValueError("Test index differs from the reviewed snapshot.")
    if hashlib.sha256(notices).hexdigest() != NOTICES_DIGEST:
        raise ValueError("Test notices differ from the reviewed snapshot.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Rebuild from hash-pinned public archives.")
    parser.add_argument("--check", action="store_true", help="Compare without writing, even on refresh.")
    args = parser.parse_args()
    try:
        index, notices = build() if args.refresh else (INDEX.read_bytes(), NOTICES.read_bytes())
        verify(index, notices)
        if args.refresh and args.check:
            if (index, notices) != (INDEX.read_bytes(), NOTICES.read_bytes()):
                raise ValueError("Test index or notices differ from verified sources.")
        elif args.refresh:
            INDEX.write_bytes(index)
            NOTICES.write_bytes(notices)
    except (OSError, ValueError, tarfile.TarError) as error:
        parser.error(str(error))
    total = sum(len(s["tests"]) for s in json.loads(index)["snapshots"])
    print(f"Checked {total} upstream test definitions and notices across {len(RELEASES)} releases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
