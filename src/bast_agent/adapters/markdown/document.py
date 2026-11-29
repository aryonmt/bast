"""Parse a Markdown string into numbered blocks: the markdown-it entry point (stage 1)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode

from bast_agent.adapters.markdown.builder import State, find_top_level_heading_depth
from bast_agent.adapters.markdown.line_index import LineIndex, make_event
from bast_agent.adapters.markdown.walker import walk_siblings
from bast_agent.kernel.errors import DocumentEmptyError, DocumentTooDeeplyNestedError

if TYPE_CHECKING:
    from bast_agent.domain.blocks import Block, SanitizationEvent

# maxNesting must be high enough that a real document is never truncated; the guard
# below turns anything deeper into an explicit error instead of silent loss.
MAX_NESTING = 100
NESTING_GUARD = 90

PARSER_PRESET = "commonmark"
PARSER_OPTIONS = {"html": True, "maxNesting": MAX_NESTING}
PARSER_RULES = ["table", "strikethrough"]


def make_parser() -> MarkdownIt:
    """Create the CommonMark parser with GFM tables, strikethrough and raw HTML enabled.

    Returns:
        A configured ``MarkdownIt`` instance.
    """
    return MarkdownIt(PARSER_PRESET, dict(PARSER_OPTIONS)).enable(PARSER_RULES)


PARSER = make_parser()


def report_link_definitions(env: dict[str, Any], state: State) -> None:
    """Log link reference definitions: markdown-it renders them as nothing.

    `[ref]: https://example "title"` produces no block, so without this the URL and
    the title would leave the pipeline with no trace at all.

    Args:
        env: Environment filled by the parser; holds the link reference definitions.
        state: Walk state; the events are appended to its document-level events.
    """
    for label, ref in (env.get("references") or {}).items():
        span = ref.get("map")
        if not span:
            continue
        line = span[0] + 1
        state.doc_events.append(
            make_event(
                "removed_markup",
                None,
                line,
                state.line_index,
                f"link reference definition [{label}] is not rendered; "
                "its URL and title are not copied into any block text",
            )
        )


def read_document(
    text: str,
    *,
    byte_offset: int = 0,
    max_block_bytes: int,
) -> tuple[list[Block], list[SanitizationEvent]]:
    """Parse a Markdown string into numbered blocks and document-level sanitization events.

    Args:
        text: Document text without a leading byte-order mark.
        byte_offset: Byte position where ``text`` starts in the raw file.
        max_block_bytes: Blocks longer than this are flagged as oversized, never cut.

    Returns:
        The blocks in document order and the events that belong to the whole document.

    Raises:
        DocumentEmptyError: If no non-structural block remains.
        DocumentTooDeeplyNestedError: If the nesting reaches the parser's safe limit.
    """
    env: dict[str, Any] = {}
    tokens = PARSER.parse(text, env)
    depth = max((t.level for t in tokens), default=0)
    if depth >= NESTING_GUARD:
        # Past this point the parser stops descending and would drop the rest of the
        # structure without a trace; stop with an explicit error instead.
        raise DocumentTooDeeplyNestedError(depth, NESTING_GUARD)
    root = SyntaxTreeNode(tokens)
    top_level_depth = find_top_level_heading_depth(root)

    state = State(
        line_index=LineIndex(text, byte_offset=byte_offset),
        top_level_depth=top_level_depth,
        max_block_bytes=max_block_bytes,
    )
    walk_siblings(list(root.children), state, [])
    report_link_definitions(env, state)

    non_structural = [b for b in state.blocks if not b.structural]
    if not non_structural:
        raise DocumentEmptyError

    for i, b in enumerate(state.blocks):
        b.previous_block_id = state.blocks[i - 1].id if i > 0 else None
        b.next_block_id = state.blocks[i + 1].id if i + 1 < len(state.blocks) else None

    return state.blocks, state.doc_events
