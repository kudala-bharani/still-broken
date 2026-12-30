"""Freeze explicitly selected local wheels for the existing isolated worker."""

from __future__ import annotations

import base64
from collections.abc import Iterable, Mapping
from copy import copy
import csv
from dataclasses import dataclass, field, replace
from email.parser import HeaderParser
import hashlib
import io
from itertools import islice
import keyword
import operator
import os
from pathlib import Path
import re
import stat
import struct
import sys
from types import MappingProxyType
import unicodedata
import zipfile
import zlib

from . import index, isolate

MAX_WHEELS = 8
MAX_ARCHIVE_BYTES = 4 * 1024 * 1024
MAX_EXPANDED_BYTES = 8 * 1024 * 1024
MAX_MEMBERS = 1_024
_REGRESSION_BYTES = 256 * 1024
_OMISSIONS = ("entry_points", "authors", "package_main", "script")
_PACKAGE_DOCUMENTS = frozenset({"CHANGES", "LICENSE", "README"})
# Exactly one ASCII console entry. Only a module shipped in the same wheel
# can be named. Do not load the target or feed these bytes to a plugin parser.
_ENTRY = re.compile(
    rb"\[console_scripts\]\r?\n"
    rb"[A-Za-z][A-Za-z0-9_-]{0,63}[ \t]*=[ \t]*"
    rb"([A-Za-z][A-Za-z0-9_]{0,63}(?:\.[A-Za-z_][A-Za-z0-9_]{0,63}){0,8})"
    rb":[A-Za-z][A-Za-z0-9_]{0,63}(?:\r?\n){0,2}"
)
_DIST_INFO = {
    "METADATA",
    "RECORD",
    "WHEEL",
    "top_level.txt",
    "pbr.json",
    "metadata.json",
    "DESCRIPTION.rst",
}
_FILENAME = re.compile(
    r"(?P<name>[A-Za-z0-9]+(?:[_.][A-Za-z0-9]+)*)-"
    r"(?P<version>(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?"
    r"(?:\.post[0-9]+)?(?:\.dev[0-9]+)?(?:\+[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)?)"
    r"(?:-[0-9][A-Za-z0-9_]*)?-(?P<tag>(?:py2\.)?py3-none-any)\.whl"
)
_RESERVED = {name.casefold() for name in sys.stdlib_module_names} | {
    "__init__",
    "__main__",
    "sitecustomize",
    "usercustomize",
    "probe_worker",
    "workbench",
    "stillbroken",
}
_INVALID = "Choose valid local pure Python 3 wheels with matching WHEEL, METADATA and RECORD files."
_SIZE = "Dependency wheels exceed the local file or byte limit."
_PATH = "Choose small, readable local .whl files without symbolic or hard links."
_UNSUPPORTED = "A wheel contains an unsupported path, script, binary or data file."
_COLLISION = "A dependency conflicts with another import, the checkout, or a reserved module."
_RECORD = "A wheel's RECORD does not match its contents."


class _InvalidWheel(ValueError):
    """Only fixed, local diagnostics may reach the CLI."""


def _require(condition, message=_INVALID):
    if not condition:
        raise _InvalidWheel(message)


@dataclass(frozen=True, slots=True)
class _Wheel:
    filename: str
    sha256: str
    files: Mapping[str, bytes] = field(repr=False)
    omitted: tuple[str, ...] | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Bundle:
    """Reusable across both snapshots. Keep paths and bytes out of reports."""

    _wheels: tuple[_Wheel, ...] = field(default=(), repr=False)
    modules_only: bool = field(default=False, repr=False)

    def __bool__(self):
        return bool(self._wheels)

    def info(self) -> list[dict]:
        rows = []
        for wheel in self._wheels:
            row = {
                "filename": wheel.filename,
                "sha256": wheel.sha256,
                "files": len(wheel.files),
                "bytes": sum(map(len, wheel.files.values())),
            }
            if wheel.omitted is not None:
                row.update(
                    modules_only=True,
                    omitted=len(wheel.omitted),
                    omissions={kind: wheel.omitted.count(kind) for kind in _OMISSIONS},
                )
                for kind in ("documentation", "legacy_command"):
                    if count := wheel.omitted.count(kind):
                        row["omissions"][kind] = count
            rows.append(row)
        return rows


def _contents(path: Path) -> bytes:
    # Open each component relative to a pinned parent. macOS's standard
    # temporary directory spellings have literal counterparts under /private.
    if sys.platform == "darwin" and path.parts[:2] in (("/", "var"), ("/", "tmp")):
        path = Path("/private", *path.parts[1:])
    _require(path.anchor != "//" and hasattr(os, "O_NOFOLLOW") and os.open in os.supports_dir_fd, _PATH)
    flags = os.O_RDONLY | os.O_NOFOLLOW
    folder = os.open(path.anchor or ".", flags | os.O_DIRECTORY)
    try:
        for part in path.parent.parts[1:] if path.anchor else path.parent.parts:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=folder)
            os.close(folder)
            folder = child
        meta = os.stat(path.name, dir_fd=folder, follow_symlinks=False)
        _require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1, _PATH)
        _require(meta.st_size <= MAX_ARCHIVE_BYTES, _SIZE)
        handle = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=folder)
        with os.fdopen(handle, "rb") as stream:
            _require(os.path.samestat(meta, os.fstat(handle)), _PATH)
            data = stream.read(MAX_ARCHIVE_BYTES + 1)
            after = os.fstat(handle)
            _require(
                meta.st_size == len(data) == after.st_size
                and meta.st_mtime_ns == after.st_mtime_ns
                and meta.st_ctime_ns == after.st_ctime_ns
                and after.st_nlink == 1,
                _PATH,
            )
            return data
    finally:
        os.close(folder)


def _compatible(requirements: str) -> bool:
    """Conservative subset of Requires-Python for the host interpreter."""
    python = sys.version_info[:3]
    comparisons = {
        "<": operator.lt,
        "<=": operator.le,
        ">": operator.gt,
        ">=": operator.ge,
        "==": operator.eq,
        "!=": operator.ne,
    }
    if requirements.startswith("(") and requirements.endswith(")"):
        requirements = requirements[1:-1]
    for item in requirements.split(","):
        match = re.fullmatch(
            r"(<=|>=|==|!=|~=|<|>)\s*([0-9]{1,4}(?:\.[0-9]{1,4}){0,2})(\.\*)?", item.strip()
        )
        if not match:
            return False
        op, version, wildcard = match.groups()
        parts = tuple(map(int, version.split(".")))
        bound = parts + (0,) * (3 - len(parts))
        if wildcard:
            if op not in ("==", "!=") or not comparisons[op](python[: len(parts)], parts):
                return False
        elif op == "~=":
            if len(parts) < 2 or python < bound or python[: len(parts) - 1] != parts[:-1]:
                return False
        elif not comparisons[op](python, bound):
            return False
    return True


def _distribution(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _metadata(members, prefix, filename):
    def headers(name):
        message = HeaderParser().parsestr(members[prefix + name].decode())
        _require(not message.defects)
        return message

    wheel = headers("WHEEL")
    _require(wheel.get_all("Wheel-Version") == ["1.0"])
    _require([v.lower() for v in wheel.get_all("Root-Is-Purelib", [])] == ["true"])
    tags = sorted(wheel.get_all("Tag", []))
    _require(
        tags == [filename["tag"]]
        or (filename["tag"] == "py2.py3-none-any" and tags == ["py2-none-any", "py3-none-any"])
    )
    metadata = headers("METADATA")
    versions = metadata.get_all("Metadata-Version", [])
    _require(len(versions) == 1 and re.fullmatch(r"1\.[012]|2\.[0-5]", versions[0]))
    names = metadata.get_all("Name", [])
    _require(
        len(names) == 1
        and names[0].isascii()
        and _distribution(names[0]) == _distribution(filename["name"])
    )
    _require(metadata.get_all("Version") == [filename["version"]])
    requires = metadata.get_all("Requires-Python", [])
    _require(
        not requires or len(requires) == 1 and _compatible(requires[0]),
        "A dependency requires a different or unsupported Python version.",
    )

    record = prefix + "RECORD"
    pending = set(members)
    for row in csv.reader(io.StringIO(members[record].decode(), newline=""), strict=True):
        _require(len(row) == 3 and row[0] in pending, _RECORD)
        name, checksum, size = row
        pending.remove(name)
        if name == record:
            _require(not checksum and not size, _RECORD)
        else:
            data = members[name]
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            _require(checksum == "sha256=" + digest and size == str(len(data)), _RECORD)
    _require(not pending, _RECORD)


def _source(name, data, prefix, providers, *, omit_main=False):
    if name.startswith(prefix):
        relative = name.removeprefix(prefix)
        _require(
            relative in _DIST_INFO
            or re.fullmatch(
                r"(?:licenses/)?(?:LICENSE|NOTICE|COPYING|AUTHORS)(?:\.(?:txt|md|rst))?", relative, re.I
            ),
            _UNSUPPORTED,
        )
        data.decode()
        return False
    *folders, leaf = name.split("/")
    _require(
        len(folders) <= index.MAX_DEPTH
        and all(
            part.isidentifier()
            and not keyword.iskeyword(part)
            and not index._exclusion(part, directory=True)
            for part in folders
        ),
        _UNSUPPORTED,
    )
    if leaf == "py.typed" or leaf.endswith(".pyi"):
        data.decode()
        return False
    launcher = omit_main and len(folders) == 1 and leaf == "__main__.py"
    _require(
        leaf.endswith(".py") and (launcher or not index._exclusion(leaf, top=not folders)), _UNSUPPORTED
    )
    stem = leaf[:-3]
    _require(
        stem.isidentifier() and not keyword.iskeyword(stem) and len(index._module(name)) <= 512,
        _UNSUPPORTED,
    )
    _require(not re.search(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]", data), _UNSUPPORTED)
    _require(not index._SECRET.search(data), "A dependency contains potentially sensitive source.")
    text = index._decode(data)
    if launcher:
        _require(text.strip() and _text_only(text), _UNSUPPORTED)
        if text.lstrip().startswith("#!"):
            line, _, body = text.partition("\n")
            # Only a discarded package __main__ may carry this exact env
            # spelling. Do not interpret arguments or change .data/scripts.
            env_python = data.startswith((b"#!/usr/bin/env python\n", b"#!/usr/bin/env python\r\n"))
            _require((line == "#!python" or env_python) and body.strip(), _UNSUPPORTED)
    # An import prefix must have a single spelling and be either a directory
    # or a module. This catches foo.py alongside Foo/bar.py on every platform.
    if stem != "__init__":
        folders.append(stem)
    _require(
        folders
        and folders[0].lower() not in _RESERVED
        and not folders[0].lower().startswith("test_regression_"),
        _COLLISION,
    )
    for i, part in enumerate(folders, 1):
        _require(part.lower() != "__init__", _COLLISION)
        key = "/".join(folders[:i]).lower()
        provider = (part, i == len(folders) and stem != "__init__")
        _require(providers.setdefault(key, provider) == provider, _COLLISION)
    return not launcher


def _text_only(text):
    return all(c.isprintable() or c in "\r\n\t" for c in text)


def _cli_alias(root, data):
    """Recognize a passive re-export, never evaluate or stage it.

    Some packages retain a module in the old scripts namespace for callers
    who imported their command. Only a single flat list of imports may follow
    an optional docstring, comments and matching __all__ declaration.
    """
    _require(0 < len(data) <= 4096, _SIZE)
    text = data.decode("ascii")
    _require(
        _text_only(text) and not index._SECRET.search(data) and not text.lstrip().startswith("#!"),
        _UNSUPPORTED,
    )
    text = text.replace("\r\n", "\n").strip()
    if text.startswith('"""'):
        doc, closing, rest = text[3:].partition('"""')
        _require(closing and "\\" not in doc and rest.startswith("\n"), _UNSUPPORTED)
        text = rest
    lines = [line for line in text.split("\n") if line.strip() and not line.startswith("#")]
    _require(len(lines) in (1, 2), _UNSUPPORTED)
    match = re.fullmatch(r"from ([a-zA-Z_][a-zA-Z_0-9.]{0,150}) import ([a-zA-Z0-9_, ]+)", lines[-1])
    _require(match and match[1].startswith(root + "."), _UNSUPPORTED)
    names = [s.strip() for s in match[2].split(",")]
    _require(
        1 <= len(names) <= 32
        and len(set(names)) == len(names)
        and all(
            re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}", key) and not keyword.iskeyword(key) for key in names
        ),
        _UNSUPPORTED,
    )
    if len(lines) == 2:
        declared = re.fullmatch(r"__all__ *= *\[(.+)\]", lines[0])
        _require(declared, _UNSUPPORTED)
        values = [s.strip() for s in declared[1].split(",")]
        _require(
            len(values) == len(names)
            and all(
                value in (repr(name), '"' + name + '"') for name, value in zip(names, values, strict=True)
            ),
            _UNSUPPORTED,
        )
    return root, match[1].replace(".", "/"), names


def _omission(name, data, prefix, providers):
    """Identify one non-staged member. It still belongs in the verified RECORD."""
    root, slash, leaf = name.partition("/")
    if slash and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", root):
        if leaf == "scripts/__init__.py":
            _require(not data, _UNSUPPORTED)
            return "legacy_init", root
        if leaf == "scripts/" + root + ".py":
            return "legacy_export", _cli_alias(root, data)
    if slash and leaf in _PACKAGE_DOCUMENTS and not name.startswith(prefix):
        # These names are permitted only immediately inside one real
        # package. Check its initializer after all ZIP entries are known.
        _require(0 < len(data) <= 16 * 1024, _SIZE)
        text = data.decode("utf-8")
        _require(
            _text_only(text)
            and any(c.isalpha() for c in text)
            and not text.lstrip().startswith(("#!", "%PDF-", "%!PS", "GIF87a", "GIF89a", "{\\rtf"))
            and not index._SECRET.search(data),
            _UNSUPPORTED,
        )
        return leaf, root
    if name == prefix + "entry_points.txt":
        _require(len(data) <= 4096, _SIZE)
        match = _ENTRY.fullmatch(data)
        _require(match and not index._SECRET.search(data), _UNSUPPORTED)
        return "entry_points", match[1].decode("ascii").replace(".", "/")
    if name == prefix + "AUTHORS":
        # Some historical credits are ISO-8859-1. Never relax decoding for
        # any other metadata file, or for a single byte of staged source.
        _require(len(data) <= 16 * 1024, _SIZE)
        try:
            text = data.decode("utf8")
        except UnicodeError:
            text = data.decode("latin1")
        _require(
            re.search(rb"[A-Za-z]", data)
            and _text_only(text)
            and not data.startswith((b"#!", b"\xff\xfe", b"\xfe\xff"))
            and not index._SECRET.search(data),
            _UNSUPPORTED,
        )
        return "authors", None
    if name.count("/") == 1 and name.endswith("/__main__.py"):
        _require(len(data) <= 16 * 1024, _SIZE)
        # Keep the normal source checks, including import-prefix collisions,
        # even though this member is never supplied to the interpreter.
        _require(not _source(name, data, prefix, providers, omit_main=True), _UNSUPPORTED)
        return "package_main", name.partition("/")[0]
    scripts = prefix.removesuffix(".dist-info/") + ".data/scripts/"
    if name.startswith(scripts):
        # A single Python launcher named exactly like the distribution.
        # No aliases, extensions, subdirectories or other .data schemes.
        stem = name.removeprefix(scripts)
        _require(
            re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", stem) and stem == prefix.partition("-")[0],
            _UNSUPPORTED,
        )
        _require(len(data) <= 8192, _SIZE)
        line, _, rest = data.partition(b"\n")
        _require(
            line in (b"#!python", b"#!python\r")
            and rest.strip()
            and not re.search(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]", data)
            and not index._SECRET.search(data),
            _UNSUPPORTED,
        )
        _require(_text_only(index._decode(data)), _UNSUPPORTED)
        return "script", stem
    return None


def _validate_omissions(omitted, sources, members):
    """No orphan launchers. A console entry may refer to the omitted main."""
    for leaf in _PACKAGE_DOCUMENTS.intersection(omitted):
        root = omitted[leaf]
        _require(root + "/__init__.py" in sources and len(_roots(sources)) == 1, _UNSUPPORTED)
        # An implicit ZIP directory or a module cannot share the name.
        stem = (root + "/" + leaf).lower()
        _require(
            not any(
                path.lower().startswith(stem + "/") or path.lower() == stem + ".py" for path in members
            ),
            _COLLISION,
        )
    if "legacy_init" in omitted or "legacy_export" in omitted:
        _require("legacy_export" in omitted and "entry_points" in omitted, _UNSUPPORTED)
        root, target, names = omitted["legacy_export"]
        entry = next(data for path, data in members.items() if path.endswith(".dist-info/entry_points.txt"))
        command = entry.rpartition(b":")[2].strip().decode("ascii")
        _require(
            omitted.get("legacy_init") == root
            and target == omitted["entry_points"]
            and command in names
            and root + "/__init__.py" in sources
            and len(_roots(sources)) == 1
            and (target + ".py" in sources or target + "/__init__.py" in sources),
            _UNSUPPORTED,
        )
        stem = root.lower() + "/scripts"
        _require(
            {
                p
                for p in members
                if p.lower().startswith(stem + "/") or p.lower() in (stem, stem + ".py", stem + ".pyi")
            }
            == {root + "/scripts/__init__.py", root + "/scripts/" + root + ".py"},
            _COLLISION,
        )
    # Two independent mechanisms for installing commands are ambiguous.
    _require(not ("script" in omitted and "entry_points" in omitted), _UNSUPPORTED)
    package = omitted.get("package_main")
    if package:
        _require(package + "/__init__.py" in sources, _UNSUPPORTED)
    for kind in ("entry_points", "script"):
        target = omitted.get(kind)
        if target:
            _require(
                target + ".py" in sources
                or target + "/__init__.py" in sources
                or (package and target == package + "/__main__"),
                _UNSUPPORTED,
            )


@dataclass
class _Budget:
    entries: int = 0
    expanded: int = 0


def _member(archive, raw, entry):
    # Reject local headers that disagree with the central directory. A data
    # descriptor (bit 3) allows the writer to fill in sizes after the data.
    flags, method, crc, packed, size = struct.unpack_from("<HH4xIII", raw, entry.header_offset + 6)
    _require((flags, method) == (entry.flag_bits, entry.compress_type))
    if not flags & 8:
        _require((crc, packed, size) == (entry.CRC, entry.compress_size, entry.file_size))
    # ZipExtFile normally clips decompressed data at the claimed length. Let
    # one excess byte through that cap so a forged short length fails closed.
    bounded = copy(entry)
    bounded.file_size += 1
    with archive.open(bounded) as stream:
        data = stream.read(bounded.file_size)
    _require(len(data) == entry.file_size and b"\x00" not in data, _UNSUPPORTED)
    return data


def _unpack(raw, filename, budget, *, omitted=None):
    # Reject spliced, multipart or oversized archives. ZipFile constructs all
    # entries eagerly, so check the central records before it starts parsing.
    end = raw.rfind(b"PK\x05\x06", -65_557)
    _require(raw.startswith(b"PK\x03\x04") and end >= 0)
    disk, first, count, total, size, offset, comment = struct.unpack_from("<4H2IH", raw, end + 4)
    _require(
        disk == first == 0
        and 0 < count == total
        and offset + size == end
        and end + 22 + comment == len(raw)
        and raw[end - 20 : end - 16] != b"PK\x06\x07"
    )
    _require(
        total <= MAX_MEMBERS - budget.entries and raw.count(b"PK\x01\x02", offset, end) == total, _SIZE
    )
    budget.entries += total
    prefix = f"{filename['name']}-{filename['version']}.dist-info/"
    members, providers, sources, seen = {}, {}, {}, set()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        offsets = {entry.header_offset for entry in entries}
        _require(len(entries) == len(offsets) == total and min(offsets) == 0)
        for entry in entries:
            budget.expanded += entry.file_size
            _require(
                budget.expanded <= MAX_EXPANDED_BYTES and entry.file_size <= index.MAX_FILE_BYTES,
                _SIZE,
            )
            name = entry.filename
            path = name.removesuffix("/")
            _require(
                entry.orig_filename == name
                and len(name) <= 768
                and all(
                    re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_!.+-]{0,254}", part) for part in path.split("/")
                ),
                _UNSUPPORTED,
            )
            _require(path.lower() not in seen, _COLLISION)
            seen.add(path.lower())
            kind = stat.S_IFMT(entry.external_attr >> 16)
            _require(
                kind in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)
                and entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                and not entry.flag_bits & ~0x80E,
                _UNSUPPORTED,
            )
            data = _member(archive, raw, entry)
            if entry.is_dir():
                _require(not data, _UNSUPPORTED)
                continue
            if omitted is not None and (skip := _omission(name, data, prefix, providers)):
                kind, target = skip
                _require(kind not in omitted, _UNSUPPORTED)
                if kind in _PACKAGE_DOCUMENTS or kind in ("legacy_init", "legacy_export"):
                    _require(not (entry.external_attr & ((0o7111 << 16) | 0x10)), _UNSUPPORTED)
                omitted[kind] = target
            elif _source(name, data, prefix, providers):
                sources[name] = data
            members[name] = data
        _require(
            all(
                not entry.is_dir() or any(name.startswith(entry.filename) for name in members)
                for entry in entries
            ),
            _UNSUPPORTED,
        )
    _metadata(members, prefix, filename)
    if omitted:
        _validate_omissions(omitted, sources, members)
    _require(sources, "A dependency wheel must include Python source.")
    isolate._source_files(sources, index._module(next(iter(sources))))
    return MappingProxyType(sources)


def _roots(files):
    return {
        unicodedata.normalize("NFKC", name.partition("/")[0].removesuffix(".py")).casefold()
        for name in files
    }


def read(paths: Iterable[str | Path], *, modules_only: bool = False) -> Bundle:
    """Only an explicit choice can omit recognized launchers or package documentation."""
    _require(type(modules_only) is bool, "Choose module-only wheel support explicitly.")
    budget = _Budget()
    wheels, roots, distributions = [], set(), set()
    try:
        _require(not isinstance(paths, (str, bytes, os.PathLike)), _PATH)
        selected = tuple(islice(paths, MAX_WHEELS + 1))
        _require(len(selected) <= MAX_WHEELS, _SIZE)
        for value in selected:
            path = Path(value).expanduser()
            filename = _FILENAME.fullmatch(path.name)
            _require(filename, "Choose a local py3-none-any or py2.py3-none-any .whl file.")
            distribution = _distribution(filename["name"])
            _require(distribution not in distributions, "Choose only one wheel per distribution.")
            distributions.add(distribution)
            raw = _contents(path)
            omitted = {} if modules_only else None
            files = _unpack(raw, filename, budget, omitted=omitted)
            offered = _roots(files)
            _require(roots.isdisjoint(offered), _COLLISION)
            roots.update(offered)
            kinds = None
            if omitted is not None:
                kinds = tuple(
                    sorted(
                        "documentation"
                        if k in _PACKAGE_DOCUMENTS
                        else "legacy_command"
                        if k in ("legacy_init", "legacy_export")
                        else k
                        for k in omitted
                    )
                )
            wheels.append(_Wheel(path.name, hashlib.sha256(raw).hexdigest(), files, kinds))
    except _InvalidWheel:
        raise
    except OSError:
        raise ValueError(_PATH) from None
    except (
        KeyError,
        ValueError,
        TypeError,
        RuntimeError,
        EOFError,
        OverflowError,
        csv.Error,
        struct.error,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
    ):
        raise ValueError(_INVALID) from None
    return Bundle(tuple(sorted(wheels, key=lambda wheel: wheel.filename)), modules_only)


def prepare(snapshot: index.Snapshot, bundle: Bundle) -> index.Snapshot:
    """Apply once, after any version file support. Keep the checkout index untouched."""
    _require(isinstance(bundle, Bundle), "Choose an explicit dependency bundle.")
    if not bundle:
        return snapshot
    stats = snapshot._stats
    _require("dependency_wheels" not in stats, "Start with a snapshot without dependency wheels.")
    files = dict(snapshot.files)
    _require(all((w.omitted is not None) is bundle.modules_only for w in bundle._wheels))
    domain = (
        b"still-broken/module-wheels/v1\0"
        if bundle.modules_only
        else b"still-broken/dependency-wheels/v1\0"
    )
    digest = hashlib.sha256(domain)
    digest.update(bytes.fromhex(snapshot.digest))
    for wheel in bundle._wheels:
        _require(_roots(files).isdisjoint(_roots(wheel.files)), _COLLISION)
        files.update(wheel.files)
        digest.update(wheel.filename.encode() + b"\0")
        digest.update(bytes.fromhex(wheel.sha256))
    size = sum(map(len, files.values()))
    _require(
        len(files) + stats["test_files"] <= index.MAX_FILES
        and size + stats["test_bytes"] <= index.MAX_BYTES
        and len(files) + 1 <= isolate.MAX_FILES
        and size + _REGRESSION_BYTES <= isolate.MAX_BYTES,
        _SIZE,
    )
    try:
        isolate._source_files(files, index._module(next(iter(files))))
    except ValueError:
        raise ValueError("The combined source cannot be staged in the isolated worker.") from None
    updated = MappingProxyType(
        {
            **stats,
            "files": len(files),
            "bytes": size,
            "dependency_wheels": len(bundle._wheels),
            "original_digest": stats.get("original_digest", snapshot.digest),
        }
    )
    return replace(snapshot, digest=digest.hexdigest(), files=MappingProxyType(files), _stats=updated)
