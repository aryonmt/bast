"""Tag tables and hiding rules for raw HTML in Markdown (stage 1, subsection 5)."""

from __future__ import annotations

from dataclasses import dataclass

DANGEROUS_TAGS = frozenset({"script", "style", "iframe", "object", "embed"})

# Elements a browser never renders in the document body: their text is markup or
# metadata, not prose, so it is removed with the element and the removal is logged.
# `desc`, `metadata`, `defs` and `symbol` are the SVG equivalents.
NEVER_RENDERED_TAGS = frozenset(
    {
        "template",
        "title",
        "textarea",
        "noscript",
        "desc",
        "metadata",
        "defs",
        "symbol",
    }
)

VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }
)

# Standard HTML tags that should be unwrapped (tag + attributes removed, inner text kept).
# Unknown pseudo-tags without attributes (e.g. `</document>`) are kept as literal text.
KNOWN_HTML_TAGS = (
    frozenset(
        {
            "a",
            "abbr",
            "address",
            "article",
            "aside",
            "audio",
            "b",
            "bdi",
            "bdo",
            "blockquote",
            "body",
            "button",
            "canvas",
            "caption",
            "center",
            "cite",
            "code",
            "colgroup",
            "data",
            "datalist",
            "dd",
            "del",
            "details",
            "dfn",
            "dialog",
            "div",
            "dl",
            "dt",
            "em",
            "fieldset",
            "figcaption",
            "figure",
            "font",
            "footer",
            "form",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "head",
            "header",
            "hgroup",
            "html",
            "i",
            "ins",
            "kbd",
            "label",
            "legend",
            "li",
            "main",
            "map",
            "mark",
            "math",
            "menu",
            "meter",
            "nav",
            "ol",
            "optgroup",
            "option",
            "output",
            "p",
            "picture",
            "plaintext",
            "pre",
            "progress",
            "q",
            "rp",
            "rt",
            "ruby",
            "s",
            "samp",
            "search",
            "section",
            "select",
            "slot",
            "small",
            "span",
            "strike",
            "strong",
            "sub",
            "summary",
            "sup",
            "svg",
            "table",
            "tbody",
            "td",
            "tfoot",
            "th",
            "thead",
            "time",
            "tr",
            "u",
            "ul",
            "var",
            "video",
            "xmp",
            # SVG elements that do carry visible text
            "foreignobject",
            "g",
            "text",
            "textpath",
            "tspan",
        }
    )
    | DANGEROUS_TAGS
    | NEVER_RENDERED_TAGS
    | VOID_TAGS
)

BLOCK_BREAK_TAGS = frozenset(
    {
        "p",
        "div",
        "br",
        "li",
        "tr",
        "summary",
        "details",
        "section",
        "article",
        "header",
        "footer",
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
    }
)

# Property -> the exact values that make an element's text invisible.
# Deliberately a small, explicit table: no cascade, no units, no var().
HIDING_VALUES = {
    "display": frozenset({"none"}),
    "visibility": frozenset({"hidden", "collapse"}),
    "content-visibility": frozenset({"hidden"}),
    "opacity": frozenset({"0", "0.0", "0%"}),
    "font-size": frozenset({"0", "0px", "0em", "0rem", "0%", "0pt"}),
    "color": frozenset({"transparent", "#0000", "#00000000"}),
    "-webkit-text-fill-color": frozenset({"transparent", "#0000", "#00000000"}),
}


@dataclass
class RawSanEvent:
    """One sanitization fact about a raw HTML snippet; the line offset is 0-based in the snippet."""

    kind: str
    tag: str | None
    line_offset: int  # 0-based line offset within the HTML snippet
    detail: str
