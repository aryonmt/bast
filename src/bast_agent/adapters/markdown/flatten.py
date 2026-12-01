"""Flatten a blockquote subtree into text parts for one block (stage 1, subsections 2 and 6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from bast_agent.adapters.markdown.html_sanitize import sanitize_html_block
from bast_agent.adapters.markdown.inline import inline_tokens_of, render_inline
from bast_agent.adapters.markdown.line_index import make_event, map_of

if TYPE_CHECKING:
    from markdown_it.tree import SyntaxTreeNode

    from bast_agent.adapters.markdown.line_index import LineIndex
    from bast_agent.domain.blocks import SanitizationEvent


@dataclass(frozen=True, slots=True)
class Part:
    """One piece of block text before the Unicode policy is applied to it.

    Attributes:
        text: The text as rendered, with inline HTML already sanitized.
        line: 1-based document line the first character of ``text`` sits on.
        is_code: True for code content, which the Unicode policy must never change.
    """

    text: str
    line: int
    is_code: bool


def flatten_blockquote(
    node: SyntaxTreeNode,
    line_start: int,
    line_index: LineIndex,
) -> tuple[list[Part], list[SanitizationEvent]]:
    """Flatten a blockquote subtree into text parts, sanitizing its contents.

    Code content stays a separate part with ``is_code`` set, so the Unicode policy keeps
    it untouched. Table rows inside the subtree are flattened to their cell text.

    Args:
        node: The blockquote node.
        line_start: Document line of the node, used when the node has no source map.
        line_index: Line index of the document, for event positions.

    Returns:
        The parts in document order and the sanitization events found in them.
    """
    parts: list[Part] = []
    events: list[SanitizationEvent] = []

    def walk(n: SyntaxTreeNode) -> None:
        """Visit one syntax node and collect readable text in document order."""
        ls = (map_of(n)[0]) if n.map else line_start
        if n.type in ("heading", "paragraph"):
            text, ev = render_inline(inline_tokens_of(n), ls, line_index)
            parts.append(Part(text, ls, is_code=False))
            events.extend(ev)
        elif n.type in (
            "bullet_list",
            "ordered_list",
            "list_item",
            "blockquote",
            "table",
            "thead",
            "tbody",
            "tr",
        ):
            for sub in n.children:
                walk(sub)
        elif n.type in ("fence", "code_block"):
            # A fence's content starts on the line after its opening marker.
            content_line = ls + 1 if n.type == "fence" else ls
            parts.append(Part(n.content, content_line, is_code=True))
        elif n.type in ("th", "td"):
            text, ev = render_inline(inline_tokens_of(n), ls, line_index)
            parts.append(Part(text, ls, is_code=False))
            events.extend(ev)
        elif n.type == "html_block":
            text, raw_events = sanitize_html_block(n.content)
            parts.append(Part(text, ls, is_code=False))
            events.extend(
                make_event(e.kind, e.tag, ls + e.line_offset, line_index, e.detail)
                for e in raw_events
            )

    for child in node.children:
        walk(child)
    return parts, events
