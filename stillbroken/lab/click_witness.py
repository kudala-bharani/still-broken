"""Match specific reported observations to a single declared parameter.

These checks use declaration metadata or a displayed option row. None
requires a successful launch or a guessed argument vector.
"""

from __future__ import annotations

import re

from .click_patterns import case, contract
from .click_schema import destination


def declaration(operation, **fields):
    return {"action": "declaration", "operation": operation, **fields}


_KEYWORD = re.compile(
    r"(?:(?:\b([A-Za-z]\w{0,62})\(\) )?got an )?unexpected keyword argument ['\"]([A-Za-z]\w{0,62})['\"]"
)
_NO_NAME = re.compile(
    r"(?i)(?:could not|cannot|unable to) (?:determine|infer|derive) (?:the )?name for (?:the )?(option|argument)"
)
_NAMES = re.compile(
    r"(?i)\b(?:name[sd]?|naming|destination|keyword|spelling|camelcase|casing|case.sensitive)\b"
)
_COMMAND_NAME = re.compile(
    r"(?i)\b(?:command|subcommand|group|function) (?:name|naming)|\b(?:rename[sd]?|suffix|prefix)\b"
)
_MISMATCH = re.compile(
    r"(?i)\b(?:wrong|changed|incorrect|unexpected|instead|stopped|fails?|broke[n]?|inconsistent|ignored?|error|crash\w*)\b"
)
_OPTIONAL = re.compile(r"(?m)^(?:Attribute|Type|Value)Error: [^\n\r]{1,195}")
_OMITTED = re.compile(
    r"(?i)\b(?:without (?:any |the )?(?:arguments?|options?|flags?)|"
    r"(?:option|argument|flag) (?:is )?(?:omitted|absent|missing|not (?:supplied|passed|given|specified))|"
    r"(?:no|zero) (?:arguments|options|flags) (?:are )?(?:supplied|passed|given|specified))\b"
)


def _variants(p):
    return {
        d.lstrip("-+/").split("/", 1)[0].split(";", 1)[0].replace("-", "_").casefold() for d in p["decls"]
    }


def _name_check(h, p, proof):
    spec = {"action": "parameter", "operation": "name", "param": p}
    keys = [k for k in h.keys or () if k.casefold() in _variants(p)]
    if len(keys) == 1:
        spec["callback_key"] = keys[0]
    limit = "Checks the destination selected by Click. No callback is invoked and no argument vector is inferred."
    if h.paths:
        limit += " Path and file converters are excluded."
    yield case(spec, [*h.proof, *proof], "Check the parameter name for " + ", ".join(p["decls"]), limit)


def _descriptions(doc):
    for h in doc.headers:
        for i, p in enumerate(h.command["params"]):
            if not h.markers.get(i) and p["attrs"].get("expose_value", True):
                yield h, p


def names(text, doc):
    entries = list(_descriptions(doc))
    matched = False
    for err in _KEYWORD.finditer(text):
        possible = [
            (h, p)
            for h, p in entries
            if (not err[1] or err[1] == h.symbol) and err[2].casefold() in _variants(p)
        ]
        if len(possible) == 1:
            matched = True
            yield from _name_check(*possible[0], [err[0]])
    for error in _NO_NAME.finditer(text):
        possible = [(h, p) for h, p in entries if p["kind"] == error[1].lower()]
        if len(possible) == 1:
            matched = True
            yield from _name_check(*possible[0], [error[0]])

    if matched:
        return
    subject = text.strip().partition("\n")[0][:450]
    if not (_NAMES.search(subject) and _MISMATCH.search(text)):
        return
    for h, p in entries:
        # Comparing alternative names is grounded when the report names
        # both alternatives or a signature names one of the choices.
        aliases = [d for d in p["decls"] if d.startswith("--")]
        if len(aliases) < 2 or any(d.isidentifier() for d in p["decls"]):
            continue
        words = _variants(p)
        mentioned = [x for x in words if chr(96) + x + chr(96) in text.casefold()]
        if len(mentioned) >= 2 or any(k.casefold() in words for k in h.keys or ()):
            yield from _name_check(h, p, [subject])

    if not _COMMAND_NAME.search(subject) or not _MISMATCH.search(subject):
        return
    for h in doc.headers:
        if not (
            h.symbol and h.automatic and ("_" in h.symbol or h.symbol.lower() != h.symbol) and not h.markers
        ):
            continue
        # Require an actual spelling in the report, independent of the
        # function definition. A product idea alone is insufficient.
        spellings = {
            h.symbol.lower().replace("_", "-"),
            h.symbol.lower().rsplit("_", 1)[0].replace("_", "-"),
        }
        shown = next(
            (
                m[0]
                for m in re.finditer(r"[\x60'\"]([a-z][a-z0-9-]{0,68})[\x60'\"]", text)
                if m[1] in spellings
            ),
            None,
        )
        if not shown:
            continue
        kind = "group" if "commands" in h.command else "command"
        spec = declaration(
            "command_name", symbol=h.symbol, kind=kind, child=h.parent is not None, bare=h.bare
        )
        yield case(
            spec,
            [*h.proof, shown, subject],
            "Read Click’s generated " + kind + " name for " + h.symbol,
            "Uses the declaration’s naming form on an inert function. Options, command bodies and application registration are excluded.",
        )


def setup(text, doc):
    """Allowlisted invalid syntax shapes need the matching setup error."""
    failures = [
        (h, p)
        for h in doc.headers
        for i, p in enumerate(h.command["params"])
        if h.markers.get(i) == "invalid"
    ]
    if len(failures) != 1 or doc.rejected:
        return
    h, p = failures[0]
    for error in re.finditer(
        r"(?m)^(?:ValueError|TypeError|AttributeError|AssertionError): ([^\n\r]{1,195})", text
    ):
        diagnostic = error[1].casefold()
        if p["kind"] == "argument":
            supported = (
                len(p["decls"]) > 1
                and "parameter declaration" in diagnostic
                or "help" in p["attrs"]
                and "keyword argument" in diagnostic
                and "help" in diagnostic
            )
        else:
            supported = (
                "nargs" in p["attrs"]
                and "nargs" in diagnostic
                or any(type(d) in (int, float) for d in p["decls"])
                and "attribute" in diagnostic
            )
        if supported:
            yield case(
                contract("declaration", param=p, path=False),
                [*h.proof, error[0]],
                "Check how Click constructs the declared " + p["kind"],
                "The diagnostic is tested at declaration time. No converter is called and no application arguments are inferred.",
            )


def _help_row(text, p):
    aliases = {d for d in p["decls"] if d.startswith("-")}
    for line in text.splitlines():
        row = line.strip()
        if not row.startswith("-") or len(row) > 340:
            continue
        left, sep, _ = row.partition("  ")
        if not sep:
            continue
        tokens = left.replace(",", " ").split()
        flags = {t for t in tokens if t.startswith("-")}
        if flags == aliases:
            return line, tokens[-1]


def formatting(text, doc):
    for h in doc.headers:
        for i, p in enumerate(h.command["params"]):
            if p["kind"] != "option" or h.markers.get(i) == "invalid":
                continue
            marker = h.markers.get(i, "literal")
            if marker.startswith("optional_"):
                err = _OPTIONAL.search(text)
                if err and re.search(r"\btyping(?:\.Optional|\.py| import Optional)\b", text):
                    yield case(
                        declaration("option_type", param=p, marker=marker),
                        [*h.proof, err[0]],
                        "Construct " + p["decls"][0] + " with its Optional type",
                        "Checks declaration only with the corresponding standard typing.Optional on this interpreter. No value is converted.",
                    )
                continue
            attrs = p["attrs"].copy()
            visible = _help_row(text, p)
            if not visible or "--help" not in text:
                continue
            row, metavar = visible
            if marker == "lambda":
                if not (attrs.get("show_default") is True and "default:" in text and "<lambda>" in text):
                    continue
                if any(x in str(attrs) for x in ("<lambda>", "(dynamic)", "0x")):
                    continue
                note = "Uses an inert zero-argument lambda in place of the expression. Only markers in formatted help are checked. No supplied expression runs."
            else:
                if "\n" not in attrs.get("help", "") or not re.search(
                    r"(?i)wrapp|newline|line break|indent", text
                ):
                    continue
                note = "Formats only this option’s original description under a neutral command. Other options and terminal customizations are excluded."
            if i in h.paths:
                if metavar not in ("PATH", "FILE", "DIRECTORY", "FILENAME") or "metavar" in attrs:
                    continue
                attrs["metavar"] = metavar
                note += " Uses the displayed metavar in place of filesystem conversion."
            if i in h.translations:
                note += " Uses the original string without translation."
            if "envvar" in attrs and not attrs.get("show_envvar"):
                attrs.pop("envvar")
                note += " No environment is read."
            param = {**p, "attrs": attrs}
            yield case(
                declaration("option_help", param=param, marker=marker),
                [*h.proof, row, "--help"],
                "Check how Click formats help for " + p["decls"][0],
                note,
            )


def defaults(text, doc):
    if doc.rejected or len(doc.headers) != 1:
        return
    h = doc.headers[0]
    params = h.command["params"]
    if len(params) != 1 or h.paths or h.markers or h.translations or "commands" in h.command:
        return
    p = params[0]
    attrs = p["attrs"]
    if "default" not in attrs or {"envvar", "prompt", "is_eager"} & attrs.keys():
        return
    if not (_MISMATCH.search(text) and re.search(r"(?i)\bdefault\w*\b", text)):
        return
    missing = _OMITTED.search(text)
    if missing and "default_map" not in text and destination(p):
        spec = {"action": "invoke", "command": h.command, "runner": {}, "argv": [], "invoke": {}}
        yield case(
            spec,
            [*h.proof, missing[0]],
            "Check the omitted default for " + p["decls"][0],
            "Checks the named parameter with no arguments. Other command settings and all callback behavior are excluded.",
        )
