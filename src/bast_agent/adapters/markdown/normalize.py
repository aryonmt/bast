"""Turn block parts into clean text and route blank blocks to document level (stage 1)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bast_agent.adapters.markdown.line_index import make_event
from bast_agent.domain.unicode_policy import close_open_bidi, normalize_unicode

if TYPE_CHECKING:
    from collections.abc import Sequence

    from bast_agent.adapters.markdown.builder import State
    from bast_agent.adapters.markdown.flatten import Part
    from bast_agent.domain.blocks import SanitizationEvent, UnicodeFinding


def normalize_parts(state: State, parts: Sequence[Part]) -> tuple[str, list[UnicodeFinding]]:
    """Apply the Unicode policy to each part on its own and join the visible ones.

    Code parts keep their characters (only logged); other parts may lose invisible
    characters. Parts that are blank after the policy are dropped from the join.

    Args:
        state: Walk state, for the line-to-byte index of the document.
        parts: Text parts of one block, in document order.

    Returns:
        The joined clean text and the Unicode findings of all parts.
    """
    texts: list[str] = []
    warnings: list[UnicodeFinding] = []
    for part in parts:
        clean, found = normalize_unicode(
            part.text,
            part.line,
            state.line_index.start_byte,
            keep_content=part.is_code,
        )
        if part.is_code and len(parts) > 1:
            # Kept code shares its block with prose: an open override must not reach it.
            clean = close_open_bidi(clean)
        warnings.extend(found)
        if clean.strip():
            texts.append(clean)
    return "\n".join(texts), warnings


def settle_blank(
    state: State,
    events: list[SanitizationEvent],
    warnings: list[UnicodeFinding],
) -> None:
    """Record what a blank block left behind at document level, instead of a block.

    A block with no visible text is not emitted. Its sanitization events stay as they
    are, and each Unicode finding becomes a ``removed_invisible`` event, so the removal
    is still on record.

    Args:
        state: Walk state; the events go to its document-level events.
        events: Sanitization events collected for the blank block.
        warnings: Unicode findings collected for the blank block.
    """
    state.doc_events.extend(events)
    for w in warnings:
        state.doc_events.append(
            make_event(
                "removed_invisible",
                None,
                w.line,
                state.line_index,
                f"{w.codepoint} ({w.kind}, {w.action}) in a part with no visible text",
            )
        )
