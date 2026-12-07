"""Sanitize raw HTML from Markdown (stage 1, subsection 5): html_block and html_inline.

Only called on raw HTML tokens already identified by markdown-it-py: never on plain prose or
code blocks. Hiding is decided per element, from its own attributes and its own ``style``.
Rules declared in a ``<style>`` element are not evaluated; the element itself is removed with
its content. See ``docs/ingest.md`` for the list of deliberate limitations.
"""

from __future__ import annotations

from typing import Any

import bs4
import tinycss2

from src.adapters.markdown.s1_html_tags import (
    BLOCK_BREAK_TAGS,
    DANGEROUS_TAGS,
    HIDING_VALUES,
    KNOWN_HTML_TAGS,
    NEVER_RENDERED_TAGS,
    VOID_TAGS,
    RawSanEvent,
)


def _parse_declarations(style_value: str) -> list[Any]:
    """tinycss2 declaration list; `parse_declaration_list` is deprecated upstream."""
    parse = getattr(tinycss2, "parse_blocks_contents", None) or tinycss2.parse_declaration_list
    rules: list[Any] = parse(style_value, skip_whitespace=True, skip_comments=True)
    return rules


def _is_hidden_by_style(style_value: str) -> tuple[bool, str]:
    """Detect the inline-style declarations that make text invisible."""
    try:
        rules = _parse_declarations(style_value)
    except Exception:  # noqa: BLE001 - malformed CSS must stay visible, never abort the sanitizer
        return False, ""
    for rule in rules:
        if getattr(rule, "type", None) != "declaration":
            continue
        name = rule.lower_name
        wanted = HIDING_VALUES.get(name)
        if wanted is None:
            continue
        # tinycss2 strips !important into rule.important and comments are skipped above.
        value = "".join(tok.serialize() for tok in rule.value).strip().lower()
        if value in wanted:
            return True, f"{name}:{value}"
    return False, ""


def _is_hidden_element(tag: bs4.Tag) -> tuple[bool, str]:
    name = (tag.name or "").lower()
    if name in NEVER_RENDERED_TAGS:
        return True, f"never-rendered <{name}>"
    if name == "dialog" and not tag.has_attr("open"):
        return True, "closed dialog"
    if tag.has_attr("hidden"):
        return True, "hidden"
    aria = tag.get("aria-hidden")
    if isinstance(aria, str) and aria.strip().lower() == "true":
        return True, "aria-hidden"
    style = tag.get("style")
    if isinstance(style, str) and style:
        hidden, reason = _is_hidden_by_style(style)
        if hidden:
            return True, f"style {reason}"
    return False, ""


def _hidden_text_attrs(tag: bs4.Tag) -> list[str]:
    """Return attribute names that can carry hidden text (title, data-*)."""
    found: list[str] = []
    for attr_name in tag.attrs:
        low = attr_name.lower()
        if low == "title" or low.startswith("data-"):
            found.append(attr_name)
    return found


def _extract_clean_text(soup: bs4.BeautifulSoup) -> str:
    """Extract visible text without gluing adjacent block elements together."""
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(BLOCK_BREAK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    raw = soup.get_text()
    # Split on "\n" only: str.splitlines() also breaks on U+2028, which must reach the
    # Unicode policy as a character to remove, not turn into a line break.
    lines = [line.strip() for line in raw.split("\n")]
    return "\n".join(line for line in lines if line)


def sanitize_html_block(raw_html: str) -> tuple[str, list[RawSanEvent]]:
    """Sanitize one CommonMark html_block. Returns (visible_text, events)."""
    events: list[RawSanEvent] = []
    soup = bs4.BeautifulSoup(raw_html, "html.parser")

    # 1. HTML comments
    comment_cursor = 0
    for comment in list(soup.find_all(string=lambda s: isinstance(s, bs4.Comment))):
        marker = f"<!--{comment}-->"
        pos = raw_html.find(marker, comment_cursor)
        if pos >= 0:
            line_off = raw_html[:pos].count("\n")
            comment_cursor = pos + len(marker)
        else:
            line_off = (getattr(comment, "sourceline", None) or 1) - 1
        events.append(RawSanEvent("removed_comment", None, line_off, "HTML comment removed"))
        comment.extract()

    # 2. Dangerous/active tags with all their content
    for tag_name in DANGEROUS_TAGS:
        for tag in list(soup.find_all(tag_name)):
            if tag.parent is None:
                continue
            line_off = (tag.sourceline or 1) - 1
            events.append(
                RawSanEvent(
                    "removed_dangerous_tag",
                    tag_name,
                    line_off,
                    f"<{tag_name}> removed with its content",
                )
            )
            tag.decompose()

    # 3. Explicitly hidden and never-rendered elements with all their content
    for tag in list(soup.find_all(name=True)):
        if tag.parent is None:
            continue
        hidden, reason = _is_hidden_element(tag)
        if hidden:
            line_off = (tag.sourceline or 1) - 1
            events.append(
                RawSanEvent(
                    "removed_hidden_element",
                    tag.name,
                    line_off,
                    f"hidden <{tag.name}> removed ({reason})",
                )
            )
            tag.decompose()

    # 4. Remaining benign tags: log dropped hidden-text attributes & unwrapping
    for tag in list(soup.find_all(name=True)):
        if tag.parent is None:
            continue
        line_off = (tag.sourceline or 1) - 1
        attr_names = _hidden_text_attrs(tag)
        if attr_names:
            events.append(
                RawSanEvent(
                    "dropped_attribute_text",
                    tag.name,
                    line_off,
                    f"dropped attributes ({', '.join(attr_names)}) on <{tag.name}>",
                )
            )
        events.append(
            RawSanEvent(
                "unwrapped_tag",
                tag.name,
                line_off,
                f"unwrapped benign <{tag.name}> (visible text kept)",
            )
        )

    visible_text = _extract_clean_text(soup)
    return visible_text, events


def classify_inline_html(raw_tag: str) -> dict[str, Any]:
    """Classify a single markdown-it html_inline token."""
    stripped = raw_tag.strip()
    if stripped.startswith("<!--"):
        return {
            "kind": "comment",
            "tag": None,
            "suppress": False,
            "unwrap": False,
            "dropped_attrs": [],
        }

    if stripped.startswith("</"):
        body = stripped[2:].rstrip(">/ ").strip()
        name = body.split()[0].lower() if body else ""
        return {
            "kind": "close",
            "tag": name,
            "suppress": False,
            "unwrap": name in KNOWN_HTML_TAGS,
            "dropped_attrs": [],
        }

    soup = bs4.BeautifulSoup(stripped, "html.parser")
    tag = soup.find(name=True)
    if tag is None:
        return {
            "kind": "literal",
            "tag": None,
            "suppress": False,
            "unwrap": False,
            "dropped_attrs": [],
        }

    name = tag.name.lower()
    # Only void elements end without a closing tag. "<span/>" opens a span whose content the
    # browser hides, so a trailing slash must not turn it into a lone tag.
    self_closing = name in VOID_TAGS
    dangerous = name in DANGEROUS_TAGS
    hidden, reason = _is_hidden_element(tag)
    dropped_attrs = _hidden_text_attrs(tag)
    has_any_attrs = bool(tag.attrs)

    # Unwrap known HTML tags and any tag with attributes; keep bare unknown pseudo-tags literal
    unwrap = (name in KNOWN_HTML_TAGS) or has_any_attrs

    return {
        "kind": "void" if self_closing else "open",
        "tag": name,
        "suppress": dangerous or hidden,
        "dangerous": dangerous,
        "reason": "dangerous" if dangerous else reason,
        "unwrap": unwrap,
        "dropped_attrs": dropped_attrs,
    }
