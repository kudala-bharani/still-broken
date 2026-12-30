"""Render small Markdown inputs with a closed set of built-in options.

Returned markup is inert text. No paths, stream objects, callbacks, plugin
imports or third-party extensions can be supplied by a report or receipt.
"""

from __future__ import annotations

import re

from .unavailable import Unavailable

EXTENSIONS = {
    "abbr": "AbbrExtension",
    "admonition": "AdmonitionExtension",
    "attr_list": "AttrListExtension",
    "codehilite": "CodeHiliteExtension",
    "def_list": "DefListExtension",
    "extra": "ExtraExtension",
    "fenced_code": "FencedCodeExtension",
    "footnotes": "FootnoteExtension",
    "legacy_attrs": "LegacyAttrExtension",
    "legacy_em": "LegacyEmExtension",
    "md_in_html": "MarkdownInHtmlExtension",
    "meta": "MetaExtension",
    "nl2br": "Nl2BrExtension",
    "sane_lists": "SaneListExtension",
    "smarty": "SmartyExtension",
    "tables": "TableExtension",
    "toc": "TocExtension",
    "wikilinks": "WikiLinkExtension",
}
# Only literal display options. The extensions' slugify, substitutions,
# formatter, build_url and other callable or open-ended settings are absent.
_FIELDS = {
    "fenced_code": {"lang_prefix": "word"},
    "codehilite": {"css_class": "word", "lang_prefix": "word", "linenums": "bool", "use_pygments": "off"},
    "footnotes": {
        "UNIQUE_IDS": "bool",
        "USE_DEFINITION_ORDER": "bool",
        "BACKLINK_TEXT": "text",
        "SUPERSCRIPT_TEXT": "text",
        "BACKLINK_TITLE": "text",
        "SEPARATOR": "word",
        "PLACE_MARKER": "text",
    },
    "tables": {"use_align_attribute": "bool"},
    "toc": {
        "marker": "text",
        "title": "text",
        "title_class": "word",
        "toc_class": "word",
        "anchorlink": "bool",
        "anchorlink_class": "word",
        "permalink": "link",
        "permalink_class": "word",
        "permalink_title": "text",
        "permalink_leading": "bool",
        "baselevel": "level",
        "separator": "word",
        "toc_depth": "depth",
    },
    "smarty": dict.fromkeys(
        ("smart_quotes", "smart_angled_quotes", "smart_dashes", "smart_ellipses"), "bool"
    ),
    "wikilinks": {"base_url": "text", "end_url": "text", "html_class": "word"},
}
_DANGEROUS = re.compile(
    r"<\s*(?:script|iframe|object|embed|style|form|svg|math|link|meta|base|input|textarea)\b|"
    r"(?:javascript|vbscript|file|data)\s*:|\bon[a-z]{2,22}\s*=|"
    r"(?:^|\n)[ \t]*!(?:include|import)\b",
    re.I,
)


def _require(ok):
    if not ok:
        raise ValueError("Use a small Markdown document and supported built-in formatting options.")


def _source(text):
    _require(type(text) is str and 0 < len(text) <= 1280 and bool(text.strip()))
    text.encode("utf-8")
    _require(all(c.isprintable() or c in "\t\n\r\u00a0\u2028\u2029" for c in text))
    _require(not _DANGEROUS.search(text))
    # Bound nesting, link/footnote expansion and inline delimiter counts. The
    # worker also enforces CPU, wall time, output and (on Linux) memory limits.
    _require(len(text.splitlines()) <= 56 and text.count("<") <= 32)
    _require(text.count("[") <= 36 and text.count("|") <= 96 and text.count("]:") <= 12)
    _require(sum(text.count(k) for k in "*_~`") <= 160)
    _require(not re.search(r"(?m)^(?: {4}|\t|> ?){11}", text))


def _setting(kind, value):
    if kind == "off":
        return value is False
    if kind == "bool" or (kind == "link" and type(value) is bool):
        return type(value) is bool
    if kind in {"depth", "level"}:
        return (
            type(value) is int
            and 1 <= value <= 6
            or type(value) is str
            and bool(re.fullmatch("[1-6](?:-[1-6])?" if kind == "depth" else "[1-6]", value))
        )
    if kind == "word":
        return type(value) is str and bool(re.fullmatch(r"[\w -]{1,48}", value))
    return (
        kind in {"text", "link"}
        and type(value) is str
        and 1 <= len(value) <= 90
        and value.isprintable()
        and not _DANGEROUS.search(value)
        and "<" not in value
    )


def validate(spec):
    if type(spec) is dict and spec.get("operation") in ("slugify", "slugify_unicode"):
        _require(set(spec) == {"operation", "source", "separator"})
        _source(spec["source"])
        separator = spec["separator"]
        _require(type(separator) is str and re.fullmatch(r"[-_. ]{0,4}", separator))
        return
    _require(type(spec) is dict and set(spec) <= {"operation", "source", "extensions", "options", "prior"})
    _require(spec.get("operation") in ("render", "convert"))
    _source(spec.get("source"))
    if "prior" in spec:
        _require(spec["operation"] == "convert")
        _source(spec["prior"])
    extensions = spec.get("extensions")
    _require(type(extensions) is list and len(extensions) <= 10)
    _require(all(type(s) is str and s in EXTENSIONS for s in extensions))
    _require(len(set(extensions)) == len(extensions))
    options = spec.get("options", {})
    _require(type(options) is dict and set(options) <= {"output_format", "extension_configs", "tab_length"})
    _require(
        options.get("output_format", "xhtml") in ("html", "html4", "html5", "xhtml", "xhtml1", "xhtml5")
    )
    width = options.get("tab_length", 4)
    _require(type(width) is int and 1 <= width <= 8)
    configs = options.get("extension_configs", {})
    _require(type(configs) is dict)
    for name, fields in configs.items():
        _require(name in extensions and type(fields) is dict)
        for key, value in fields.items():
            _require(_setting(_FIELDS.get(name, {}).get(key), value))


def measure(spec: dict) -> dict:
    validate(spec)
    import markdown

    if spec["operation"] in ("slugify", "slugify_unicode"):
        from markdown.extensions import toc

        if spec["operation"] == "slugify_unicode" and not hasattr(toc, "slugify_unicode"):
            raise Unavailable("No Unicode heading function on this release.")
        helper = toc.slugify_unicode if spec["operation"] == "slugify_unicode" else toc.slugify
        return {"slug": helper(spec["source"], spec["separator"])}

    # Only extensions whose names are hard-coded above can reach the trusted
    # library. Installation and plugin discovery outside the wheel are disabled.
    kwargs = {"extensions": list(spec["extensions"]), **spec.get("options", {})}
    try:
        if spec["operation"] == "render":
            return {"html": markdown.markdown(spec["source"], **kwargs)}
        converter = markdown.Markdown(**kwargs)
        result = {}
        if "prior" in spec:
            result["prior_html"] = converter.convert(spec["prior"])
        result["html"] = converter.convert(spec["source"])
        if "toc" in spec["extensions"]:
            result["toc"] = converter.toc
            if hasattr(converter, "toc_tokens"):
                result["toc_tokens"] = converter.toc_tokens
        if "meta" in spec["extensions"]:
            result["meta"] = converter.Meta
        return result
    except (ImportError, ModuleNotFoundError) as exc:
        raise Unavailable("This built-in extension is unavailable.") from exc


def control() -> bool:
    import markdown

    return markdown.markdown(
        "**strong**"
    ) == "<p><strong>strong</strong></p>" and "<table>" in markdown.markdown(
        "a | b\n--|--\nx | y", extensions=["tables"]
    )


def infer(text: str) -> list[dict]:
    from .markdown_extract import extract

    return extract(text)
