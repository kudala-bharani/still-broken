"""Recover small, literal Python-Markdown calls and clearly labelled source documents."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import re
from textwrap import dedent
import tokenize
import warnings

from .jsonpath_extract import _fragment
from .literals import literal
from .markdown_cases import EXTENSIONS, validate
from . import markdown_options as options_reader

_BAD = (ValueError, TypeError, RecursionError, OverflowError, SyntaxError, tokenize.TokenError)
_NAME = r"[A-Za-z_]\w{0,63}"
_PREFIX = r"^[ \t]*(?:(?:>>>|\.\.\.|>)\s+|In \[\d+\]:[ \t]+|`)?"
_IMPORT = re.compile(
    _PREFIX + rf"(?:(?:from[ \t]+markdown[ \t]+import[ \t]+(?P<item>markdown|Markdown))"
    rf"|(?:import[ \t]+(?P<module>markdown)))\b(?:[ \t]+as[ \t]+(?P<alias>{_NAME}))?",
    re.M,
)
_ASSIGN = re.compile(_PREFIX + rf"(?P<name>{_NAME})[ \t]*(?::[ \t]*str[ \t]*)?=(?!=)[ \t]*", re.M)
_CALL = re.compile(rf"(?<![\w.])(?P<name>(?:{_NAME}\.)?{_NAME})[ \t]*\(")
_OPEN = re.compile(r"(?m)^[ ]{0,3}(?P<ticks>`{3,64}|~{3,64})(?P<tag>[^`\r\n]{0,90})\r?\n")
_CLOSE = re.compile(r"(?m)^[ ]{0,3}(?P<ticks>`{3,64}|~{3,64})[ \t]*\r?$")
_INDENTED = re.compile(r"(?m)^(?: {4}|\t)[^\n]{1,1250}(?:\n(?:(?: {4}|\t)[^\n]{1,1250}|\r?(?=\n))){0,45}")
_SOURCE = re.compile(
    r"\b(?:example|input|source|markdown|document|snippet|repro(?:duce|duction)?|sample|given|writing|write|following text|original text)\b",
    re.I,
)
_PROBLEM = re.compile(
    r"\b(?:fails?|expected|actual|wrong|broken|doesn.t|not work\w*|unexpected\w*|problem|bug|issue|renders?|converts?|instead|produces|error|results?|incorrect\w*|outputs?|generated|missing|cannot|does not)\b",
    re.I,
)
_PASS = re.compile(
    r"\b(?:works(?: fine)?|working (?:example|version)|workaround|correct(?:ly)?|as expected|no problem)\b",
    re.I,
)
_FAIL = re.compile(
    r"\b(?:fails?|breaks?|does(?:n.t| not) work|broken|incorrect(?:ly)?|unexpected|problem(?:atic)?|not work\w*|error)\b",
    re.I,
)
_OUTPUT = re.compile(
    r"\b(?:expected|actual|desired|result(?:ing)?|generated|produced|renders? (?:as|to)|output|converted|should (?:be|give)|want (?:it )?to|instead of|workaround)\b",
    re.I,
)
_MARKUP = re.compile(
    r"(?:^|\n)[ ]{0,3}(?:#{1,6}\s|[-*+]\s|\d+\.\s|>\s?|\|.+\||\[.+\]:|!!! |:{1,3}\s|~{3,}|`{3,})"
    r"|\[[^\n]*?\]\(|\[\^.{1,12}\]|\*\*.+\*\*|__.+__|`[^`\n]+`| \{[:.#]|<[^>\n]+ markdown=",
)
_FOREIGN = re.compile(
    r"\b(?:pymdownx(?:\.\w+)?|mdx_[\w_]+|markdown2|markdown[_-]it(?:-py)?|mistune)\b", re.I
)
_HEADING = re.compile(
    r"^(?:\[?(?:feature(?: request)?|suggestion|proposal|enhancement|docs?)\b|add (?:an? |support)|please (?:add|support)|support for|how (?:to|do|can)|could (?:you|we))",
    re.I,
)


@dataclass
class Setup:
    options: dict
    evidence: list[str]
    last: tuple[str, list[str]] | None = None
    unknown_state: bool = False


def _expr(raw):
    if len(raw) > 4096 or len(re.findall(r"[-+~*&|/]", raw)) > 200:
        raise ValueError("Reduce the example.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        return ast.parse(raw, mode="eval").body


def _call(text, start):
    raw = _fragment(text, start)
    node = _expr("f" + raw)
    if not isinstance(node, ast.Call):
        raise ValueError("Missing call.")
    return node, start + len(raw)


def _literal(node, bindings):
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "textwrap"
            and node.func.attr == "dedent"
            and len(node.args) == 1
            and not node.keywords
        )
    ):
        value, sources = _literal(node.args[0], bindings)
        if type(value) is not str:
            raise ValueError("Expected literal text.")
        return dedent(value), sources
    refs = sorted({n.id for n in ast.walk(node) if isinstance(n, ast.Name)})
    value = literal(node, {name: bindings[name][0] for name in refs if name in bindings})
    evidence = [source for name in refs if name in bindings for source in bindings[name][1]]
    return value, evidence


def _settings(options):
    options = options.copy()
    extensions = options.pop("extensions", [])
    if type(extensions) not in (list, tuple) or not all(
        type(e) is str or isinstance(e, options_reader.Extension) for e in extensions
    ):
        raise ValueError("Use a list of bundled extensions.")
    names = [e.removeprefix("markdown.extensions.") if type(e) is str else e.name for e in extensions]
    settings_by_object = {
        e.name: e.options for e in extensions if isinstance(e, options_reader.Extension) and e.options
    }
    if settings_by_object:
        if "extension_configs" in options:
            raise ValueError("Mixed extension and object configurations.")
        options["extension_configs"] = settings_by_object
    if "extension_configs" in options:
        settings = options["extension_configs"]
        if type(settings) is not dict or any(type(key) is not str for key in settings):
            raise ValueError("Use explicit settings.")
        options["extension_configs"] = {
            key.removeprefix("markdown.extensions."): val for key, val in settings.items()
        }
        if len(options["extension_configs"]) != len(settings):
            raise ValueError("Ambiguous extension settings.")
    return {"extensions": names, **({"options": options} if options else {})}


def _item(op, source, settings, proof, prior=None, *, from_document=False):
    spec = {"operation": op, "source": source, **settings}
    if prior:
        spec["prior"] = prior[0]
        proof = [*prior[1], *proof]
    validate(spec)
    proof = list(dict.fromkeys(x for x in proof if x and x.strip()))
    if not proof or sum(map(len, proof)) > 1536:
        raise ValueError("Use a smaller source document.")
    label = "Render Markdown" if op == "render" else "Convert on one Markdown instance"
    if spec["extensions"]:
        label += " with " + ", ".join(spec["extensions"][:3])
    limit = "Compares the literal HTML as text. This does not measure browser appearance."
    if op == "convert":
        limit = "Compares the HTML and any available table of contents or metadata on this converter."
    if prior:
        limit += " It converts the first document on the same instance before the second."
    if from_document:
        limit += " Check the source block and extension choices below before running."
    if "codehilite" in spec["extensions"]:
        limit += " Pygments is absent."
    return {"spec": spec, "summary": label, "evidence": proof, "limit": limit}


def _assign_event(text, event, names, constructors):
    name = event["name"]
    old = names.copy()
    names.pop(name, None)
    constructors.pop(name, None)
    try:
        pos = event.end()
        fragment = _fragment(text, pos)
        suffix = text[pos + len(fragment) : pos + len(fragment) + 60].partition("\n")[0].strip()
        if suffix and not suffix.startswith(("#", ";", "`")):
            return
        value, provenance = _literal(_expr(fragment), old)
        proof = [*provenance, text[event.start() : pos + len(fragment)].strip()]
        if len(proof) <= 8 and sum(map(len, proof)) <= 1536:
            names[name] = value, proof
    except _BAD:
        return


def _arguments(node, names, accept=None, registered=None):
    if len(node.args) > (1 if accept else 0) or len(node.keywords) > 5:
        raise ValueError("Unexpected arguments.")
    kwargs = {}
    evidence = []
    if node.args:
        kwargs[accept], evidence = _literal(node.args[0], names)
    for keyword in node.keywords:
        if not keyword.arg or keyword.arg in kwargs:
            raise ValueError("Duplicate setting.")
        if (
            keyword.arg == "extensions"
            and isinstance(keyword.value, (ast.Tuple, ast.List))
            and any(isinstance(e, ast.Call) for e in keyword.value.elts)
        ):
            value, proof = options_reader.extension_list(keyword.value, registered or {}, names)
        else:
            value, proof = _literal(keyword.value, names)
        kwargs[keyword.arg] = value
        evidence.extend(proof)
    return kwargs, evidence


def _with_document(node, keyword, names, text, written):
    """Resolve a single named argument against a single, labelled input block."""
    target = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == keyword), None)
    if not isinstance(target, ast.Name) or target.id in names or target.id in written:
        return names
    if not re.fullmatch(
        r"(?:src|source|text|doc(?:ument)?|input|md|markdown|s)(?:_\w{1,16})?", target.id, re.I
    ):
        return names
    choices = []
    for start, _end, raw, explicit, proof in _blocks(text):
        before = text[max(0, start - 140) : start].strip().rsplit("\n", 1)[-1]
        if _OUTPUT.search(before) or not _SOURCE.search(before):
            continue
        if not 0 < len(raw) <= 1280 or not (explicit or _MARKUP.search(raw)):
            continue
        if re.search(r"(?im)^(?:import |from |>>>|def |class |traceback|[a-z_]+\s*=)", raw):
            continue
        choices.append((raw, [before, *proof]))
    if len(choices) == 1:
        return {**names, target.id: choices[0]}
    return names


def _python(text):
    imports = options_reader.imports(text)
    methods = {
        "markdown.markdown": ("render", []),
        "markdown.Markdown": ("convert", []),
        "Markdown": ("convert", []),
        "markdown": ("render", []),
    }
    names = {}
    converters = {}
    written = set()
    results = []
    mentions = False
    events = sorted(
        (
            (m.start(), kind, m)
            for kind, pattern in enumerate((_IMPORT, _ASSIGN, _CALL))
            for m in pattern.finditer(text)
        ),
        key=lambda e: e[:2],
    )
    for start, kind, m in events[:380]:
        if kind == 0:
            name = m["alias"] or m["module"] or m["item"]
            if m["module"]:
                methods[name + ".markdown"] = ("render", [m[0].strip()])
                methods[name + ".Markdown"] = ("convert", [m[0].strip()])
            else:
                methods[name] = ("render" if m["item"] == "markdown" else "convert", [m[0].strip()])
            continue
        name = m["name"]
        if kind == 1:
            written.add(name)
            for target in (name, name + ".markdown", name + ".Markdown"):
                methods.pop(target, None)
            _assign_event(text, m, names, converters)
            continue
        context = text[max(0, start - 300) : start].rsplit("\n", 1)[-1]
        if context.strip().startswith(("def ", "class ", "#", "//")):
            continue
        owner, _, method = name.partition(".")
        direct = name in methods
        if owner in converters and method == "reset":
            setup = converters[owner]
            suffix = text[m.end() : m.end() + 40]
            if re.match(r"[ \t]*\)[ \t]*(?:$|[#\n\r`])", suffix):
                setup.last = None
                setup.unknown_state = False
            else:
                setup.unknown_state = True
            continue
        if owner in converters and method in {"registerExtensions", "set_output_format", "convertFile"}:
            converters[owner].unknown_state = True
            continue
        if not direct and (owner not in converters or method != "convert"):
            continue
        if (
            name == "markdown"
            and not methods[name][1]
            and not re.match(
                r"[\s'\"`]|text\s*=|(?:text|doc|md|source|src|input|s)\b", text[m.end() : m.end() + 12]
            )
        ):
            continue
        mentions = True
        try:
            node, end = _call(text, m.end() - 1)
            if direct:
                op, proof = methods[name]
                resolved = _with_document(node, "text", names, text, written) if op == "render" else names
                registered = {
                    key: (name, evidence)
                    for key, (name, evidence, pos) in imports.items()
                    if pos < start and key not in written
                }
                kwargs, extra = _arguments(node, resolved, "text" if op == "render" else None, registered)
                source = kwargs.pop("text", None) if op == "render" else None
                config = _settings(kwargs)
                proof = [*proof, *extra, text[start:end]]
                if op == "render":
                    candidate = _item(op, source, config, proof)
                else:
                    setup = Setup(config, proof)
                    assignment = _ASSIGN.fullmatch(context)
                    suffix = re.match(r"\.convert[ \t]*\(", text[end : end + 30])
                    if not suffix:
                        if assignment:
                            setup.evidence[-1] = context + text[start:end]
                            converters[assignment["name"]] = setup
                        continue
                    node, end = _call(text, end + suffix.end() - 1)
            else:
                setup = converters[owner]
                op = "convert"
            if op == "convert":
                if setup.unknown_state:
                    continue
                resolved = _with_document(node, "source", names, text, written)
                kwargs, proof = _arguments(node, resolved, "source")
                if set(kwargs) != {"source"}:
                    raise ValueError("Expected a single source argument.")
                source = kwargs["source"]
                proof = [*setup.evidence, *proof, text[start:end]]
                candidate = _item("convert", source, setup.options, proof, setup.last)
                setup.unknown_state = setup.last is not None
                setup.last = (source, proof)
            line = text[end : end + 120].partition("\n")[0]
            priority = (
                14
                if _FAIL.search(line)
                else 4
                if _PASS.search(line)
                else 11
                if "prior" in candidate["spec"]
                else 9
            )
            results.append((priority, -start, candidate))
        except _BAD:
            if not direct:
                converters[owner].unknown_state = True
            continue
    return results, mentions


def _blocks(text):
    pos = 0
    covered = []
    for _ in range(24):
        start = _OPEN.search(text, pos)
        if not start:
            break
        marker = start["ticks"]
        end = next(
            (
                match
                for match in _CLOSE.finditer(text, start.end())
                if match["ticks"][0] == marker[0] and len(match["ticks"]) >= len(marker)
            ),
            None,
        )
        if not end:
            break
        raw = text[start.end() : end.start()].removesuffix("\n").removesuffix("\r")
        tag = start["tag"].strip().lower().strip("{}.")
        pos = end.end()
        covered.append((start.start(), pos))
        if tag in ("markdown", "md", "mdown", "mkd", "text", "txt", "plain", "plaintext", ""):
            yield start.start(), pos, raw, tag in ("markdown", "md", "mkd", "mdown"), [raw]
    for m in list(_INDENTED.finditer(text))[:12]:
        if any(start <= m.start() < end for start, end in covered):
            continue
        lines = m[0].splitlines(keepends=True)
        if lines and any(line.strip() for line in lines):
            value = "".join(
                line[4:] if line.startswith("    ") else line.removeprefix("\t") for line in lines
            )
            yield m.start(), m.end(), value, False, [m[0]]


def _functions(text):
    # Explicit built-in extension mentions are useful in prose. Ordinary
    # words like "extra" or "meta" alone do not identify an extension.
    hints = {}
    for name in EXTENSIONS:
        match = re.search(
            rf"(?i)(?:markdown\.extensions\.{name}\b|['\"`]{name}['\"`]|\b{EXTENSIONS[name]}\b|"
            rf"\b{name.replace('_', '[ _-]')}\s+extension\b|(?:-x |extension[s]?[: =]+){name}\b)",
            text,
        )
        if match and not re.search(
            r"(?i)(?:no|without|disabled?|remov\w*)\s+(?:the\s+)?$", text[: match.start()][-40:]
        ):
            hints[name] = match
    if not hints:
        for name, pattern in [
            ("abbr", r"\babbreviations?\b"),
            ("footnotes", r"\bfootnotes?\b"),
            ("tables", r"\btables?\b"),
            ("toc", r"\b(?:toc|table of contents)\b"),
            ("fenced_code", r"\bfenced[ _-]code(?: blocks?)?\b"),
            ("md_in_html", r"\b(?:md_in_html|markdown in HTML)\b"),
            ("attr_list", r"\battr(?:ibute)?[ _-]lists?\b"),
            ("admonition", r"\badmonitions?\b"),
            ("def_list", r"\bdefinition lists?\b"),
            ("codehilite", r"\bcodehilite\b"),
            ("smarty", r"\bsmarty\b"),
        ]:
            match = re.search(pattern, text, re.I)
            if match and not re.search(
                r"(?i)\b(?:no|without|disabled?)\s+(?:the\s+)?$", text[: match.start()][-40:]
            ):
                hints[name] = match
    return [key for key in sorted(hints, key=lambda k: hints[k].start())], [m[0] for m in hints.values()]


def _documents(text):
    output = []
    if (
        _FOREIGN.search(text)
        or not _PROBLEM.search(text)
        or re.search(r"\b(?:markdownFromFile|convertFile|Markdown|markdown\.markdown)\s*\(", text)
    ):
        return []
    spans = list(_blocks(text))
    fragments = list(text)
    for start, end, *_ in spans:
        fragments[start:end] = " " * (end - start)
    prose = "".join(fragments)
    names, notes = _functions(prose)
    setup = {"extensions": names}
    try:
        configured = options_reader.from_lines(text) or options_reader.from_cli(prose)
    except _BAD:
        return []
    if configured:
        setup, notes = configured
    # Only take complete literal settings, and preserve the author's order.
    configurations = list(re.finditer(r"(?i)\bextensions\s*[:=]\s*(?=\[|\()", prose))
    if len(configurations) > 1 or configured and configurations:
        return []
    for m in configurations:
        try:
            raw = _fragment(text, m.end())
            values = literal(_expr(raw))
            setup = _settings({"extensions": values})
            notes = [text[m.start() : m.end() + len(raw)]]
        except _BAD:
            return []
    configs = list(re.finditer(r"(?i)\bextension_configs\s*[:=]\s*", prose))
    if len(configs) > 1:
        return []
    for m in configs:
        try:
            raw = _fragment(text, m.end())
            values = literal(_expr(raw))
            setup = _settings({"extensions": setup["extensions"], "extension_configs": values})
            notes.append(text[m.start() : m.end() + len(raw)])
        except _BAD:
            return []
    op = "convert" if re.search(r"\b(?:toc_tokens|Meta\b)|\.(?:convert|toc)\b", prose) else "render"
    if "toc" in setup["extensions"] and re.search(
        r"\b(?:permalink|toc_tokens|table of contents link)\b", prose, re.I
    ):
        op = "convert"
    if not spans:
        for m in re.finditer(
            r"(?m)^(?:[ \t]*)(?P<input>`(?P<src>[^`\n\r]{1,200})`)[ \t]+(?:renders?|converts?|becomes|produces|gives|is parsed)\b",
            text,
            re.I,
        ):
            if _MARKUP.search(m["src"]) or re.search(r"\\[\\_*~`<>#]", m["src"]):
                spans.append((m.start(), m.end(), m["src"], True, [m["input"]]))
    if not spans:
        # In prose, require an explicit input cue rather than trying every
        # backtick-enclosed word as a possible piece of source.
        pattern = re.compile(
            r"(?i)(?:^|[ \t])(?:input|source|example|markdown(?: text)?|i (?:type|write|enter)|rendering|given)\b[^\n`]{0,25}`(?P<src>[^`\r\n]{1,200})`"
        )
        for m in list(pattern.finditer(text))[:5]:
            if _MARKUP.search(m["src"]):
                spans.append((m.start(), m.end(), m["src"], True, [m[0]]))
    definitions = [
        (start, raw)
        for start, end, raw, explicit, proof in spans
        if re.fullmatch(r"\s*\*\[[^]\n]{1,64}\]:[^\n]{1,160}\s*", raw)
    ]
    for start, end, raw, explicit, proof in spans:
        if not 0 < len(raw) <= 1280:
            continue
        if re.search(r"(?im)^\s*\\`\\`\\`", raw):
            # A GitHub-escaped fence is not the input the author ran.
            continue
        before = text[max(0, start - 220) : start].strip()
        after = text[end : end + 160].strip()
        intro = before.rsplit("\n", 1)[-1]
        if _OUTPUT.search(intro) and not re.search(r"\b(?:input|source|example)\s*[:.]*$", intro, re.I):
            continue
        if re.search(
            r"(?im)^(?:>>>|\$ |from \w+ import |import \w+|traceback|file \".+\", line \d|(?:class|def) \w+|pip install)",
            raw,
        ):
            continue
        html = bool(
            re.search(r"(?i)^\s*<(?:p|h[1-6]|div|ul|ol|li|table|code|pre|a|blockquote|strong|em)\b", raw)
        )
        if (
            html
            and not explicit
            and not ("markdown=" in raw or re.search(r"\b(?:input|source)\s*[:.]*$", intro, re.I))
        ):
            continue
        if not (explicit or _MARKUP.search(raw) or _SOURCE.search(intro)):
            continue
        if not explicit and re.match(r"\s*(?:\{[^}]*\}|[a-z_.]+ ?=|[a-zA-Z]+Error:)", raw):
            continue
        priority = 3 + 2 * explicit + 3 * bool(_SOURCE.search(intro))
        if _FAIL.search(intro) or _FAIL.search(after[:75]):
            priority += 4
        if _PASS.search(intro):
            priority -= 6
        if _OUTPUT.search(after[:80]):
            priority += 2
        try:
            if "abbr" in setup["extensions"] and len(definitions) == 1 and definitions[0][0] < start:
                definition = definitions[0][1]
                match = re.search(r"\*\[([^]]+)\]", definition)
                if match and match[1] in raw and "*[" not in raw:
                    raw = definition + "\n\n" + raw
                    proof = [definition, *proof]
                    priority += 3
            candidate = _item(op, raw, setup, [*notes, *proof], from_document=True)
            output.append((priority, -start, candidate))
        except _BAD:
            continue
    return output


def _headings(text):
    # This is a direct call to a specific library helper. It cannot supply a
    # callback to Markdown's extension registry.
    imports = re.search(r"(?m)^[> \t]*from markdown\.extensions\.toc import (slugify(?:_unicode)?)\b", text)
    for m in list(
        re.finditer(
            r"(?<![\w.])(?P<path>markdown\.extensions\.toc\.)?(?P<func>slugify(?:_unicode)?)\s*\(", text
        )
    )[:8]:
        if not m["path"] and not (imports and imports[1] == m["func"] and imports.end() <= m.start()):
            continue
        try:
            call, end = _call(text, m.end() - 1)
            if len(call.args) != 2 or call.keywords:
                continue
            spec = {
                "operation": m["func"],
                "source": literal(call.args[0]),
                "separator": literal(call.args[1]),
            }
            validate(spec)
            original = [text[m.start() : end]]
            if not m["path"]:
                original.insert(0, imports[0].strip())
            yield (
                10,
                -m.start(),
                {
                    "spec": spec,
                    "summary": "Create the heading identifier with " + m["func"],
                    "limit": "Compares the identifier returned by the bundled table of contents helper.",
                    "evidence": original,
                },
            )
        except _BAD:
            continue


def _expected(text):
    candidates = []
    for m in re.finditer(
        r"(?im)^[ \t#*]*(?:expected|desired)(?:[ \t]+(?:output|result|html)){0,2}[ \t:*]*\r?\n(?:[ \t]*\r?\n)?[ \t]*(?P<f>`{3,6}|~{3,6})(?:html)?[ \t]*\r?\n(?P<html><[^\r\n]{0,512}(?:\r?\n[^\r\n]{0,510}){0,10}?)\r?\n[ \t]*(?P=f)[ \t]*\r?$",
        text,
    ):
        # GitHub and editors may store CRLF. The checked renderer writes LF.
        html = m["html"].replace("\r\n", "\n")
        if (
            0 < len(html) <= 900
            and html.endswith(">")
            and not re.search(r"\.{3}|<script\b|on[a-z]+\s*=", html, re.I)
        ):
            candidates.append({"value": {"html": html}, "evidence": m[0]})
    return candidates[0] if len(candidates) == 1 else None


def extract(text: str) -> list[dict]:
    title = text.strip().partition("\n")[0][:512].strip(" #")
    if _HEADING.search(title) and not _FAIL.search(title):
        return []
    if re.search(
        r"(?i)\b(?:add (?:an? )?option|extension to support|feature request|how (?:can|do) (?:i|we)|accessibility (?:request|enhancement))\b",
        title,
    ) and not _FAIL.search(title):
        return []
    if re.search(
        r"(?i)\b(?:would (?:very much )?like to|any way to|will be (?:a )?nice|would be nice|would like to request)\b",
        text[:500],
    ) and not _FAIL.search(text[:500]):
        return []
    results, explicit = _python(text)
    results.extend(_headings(text))
    if not results and not explicit:
        results = _documents(text)
    distinct = []
    for _, _, candidate in sorted(results, key=lambda item: item[:2], reverse=True):
        if all(item["spec"] != candidate["spec"] for item in distinct):
            distinct.append(candidate)
            if len(distinct) == 4:
                break
    if (
        len(distinct) == 1
        and distinct[0]["spec"]["operation"] == "render"
        and (expected := _expected(text))
    ):
        distinct[0]["expected"] = expected
    return distinct
