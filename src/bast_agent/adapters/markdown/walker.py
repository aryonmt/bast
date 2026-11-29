"""Walk the Markdown syntax tree in document order and emit blocks (stage 1, subsections 2 to 4)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from bast_agent.adapters.markdown.builder import (
    State,
    emit_table,
    finish_block,
)
from bast_agent.adapters.markdown.flatten import Part, flatten_blockquote
from bast_agent.adapters.markdown.html_sanitize import sanitize_html_block
from bast_agent.adapters.markdown.inline import inline_tokens_of, render_inline
from bast_agent.adapters.markdown.line_index import make_event, map_of
from bast_agent.adapters.markdown.normalize import normalize_parts, settle_blank
from bast_agent.domain.blocks import HeadingRef, ListContext, SanitizationEvent
from bast_agent.domain.unicode_policy import normalize_unicode

if TYPE_CHECKING:
    from markdown_it.tree import SyntaxTreeNode


def walk_siblings(
    nodes: list[SyntaxTreeNode],
    state: State,
    list_ctx_stack: list[dict[str, Any]],
) -> None:
    """Walk sibling nodes in document order, emitting blocks and recursing into lists.

    A block whose text is blank after the Unicode policy is not emitted; its events and
    Unicode findings are recorded at document level instead (see `settle_blank`).

    Args:
        nodes: Sibling nodes to walk, in document order.
        state: Mutable walk state of the document.
        list_ctx_stack: Enclosing list contexts, outermost first; empty at the top level.
    """
    for node in nodes:
        n = node.type

        if n == "heading":
            level = int(node.tag[1])
            state.enter_heading(level)
            state.heading_stack = [h for h in state.heading_stack if h.level < level]
            ls, le = map_of(node)
            text, events = render_inline(inline_tokens_of(node), ls, state.line_index)
            clean, warnings = normalize_parts(state, [Part(text, ls, is_code=False)])
            block = finish_block(
                state,
                type_="heading",
                text=clean,
                warnings=warnings,
                events=events,
                line_start=ls,
                line_end=le,
                structural=True,
            )
            # Store cleaned block.text in heading_path so BiDi/ZWSP never leak downstream
            state.heading_stack.append(HeadingRef(level=level, text=block.text, block_id=block.id))
            state.intro_id = None
            continue

        if n == "paragraph":
            ls, le = map_of(node)
            text, events = render_inline(inline_tokens_of(node), ls, state.line_index)
            clean, warnings = normalize_parts(state, [Part(text, ls, is_code=False)])
            if not clean.strip():
                settle_blank(state, events, warnings)
                state.intro_id = None
                continue
            block = finish_block(
                state,
                type_="paragraph",
                text=clean,
                warnings=warnings,
                events=events,
                line_start=ls,
                line_end=le,
            )
            state.intro_id = block.id
            continue

        if n == "html_block":
            ls, le = map_of(node)
            text, raw_events = sanitize_html_block(node.content)
            events = [
                make_event(e.kind, e.tag, ls + e.line_offset, state.line_index, e.detail)
                for e in raw_events
            ]
            clean, warnings = normalize_parts(state, [Part(text, ls, is_code=False)])
            if not clean.strip():
                # No visible content survived: record at document level (never lost at EOF)
                settle_blank(state, events, warnings)
                state.intro_id = None
                continue
            block = finish_block(
                state,
                type_="paragraph",
                text=clean,
                warnings=warnings,
                events=events,
                line_start=ls,
                line_end=le,
            )
            state.intro_id = block.id
            continue

        if n in ("code_block", "fence"):
            emit_code_block(node, state)
            state.intro_id = None
            continue

        if n == "blockquote":
            ls, le = map_of(node)
            parts, events = flatten_blockquote(node, ls, state.line_index)
            clean, warnings = normalize_parts(state, parts)
            if not clean.strip():
                settle_blank(state, events, warnings)
                state.intro_id = None
                continue
            finish_block(
                state,
                type_="blockquote",
                text=clean,
                warnings=warnings,
                events=events,
                line_start=ls,
                line_end=le,
            )
            state.intro_id = None
            continue

        if n in ("bullet_list", "ordered_list"):
            walk_list(node, state, list_ctx_stack)
            state.intro_id = None
            continue

        if n == "table":
            emit_table(node, state)
            state.intro_id = None
            continue

        if n == "hr":
            state.intro_id = None
            continue


def emit_code_block(node: SyntaxTreeNode, state: State) -> None:
    """Emit one fenced or indented code block. Its characters are never removed.

    Args:
        node: The ``fence`` or ``code_block`` node.
        state: Mutable walk state of the document.
    """
    ls, le = map_of(node)
    raw_info = getattr(node, "info", "") or ""
    lang = raw_info.strip().split()[0] if raw_info.strip() else None
    if lang:
        lang, _ = normalize_unicode(lang, ls, state.line_index.start_byte)
    # A fence's content starts on the line after the opening ``` marker;
    # an indented code block starts on its own first line.
    content_line = ls + 1 if node.type == "fence" else ls
    clean, warnings = normalize_parts(state, [Part(node.content, content_line, is_code=True)])
    finish_block(
        state,
        type_="code_block",
        text=clean,
        warnings=warnings,
        events=[],
        line_start=ls,
        line_end=le,
        code_language=lang,
    )


def walk_list(
    node: SyntaxTreeNode,
    state: State,
    list_ctx_stack: list[dict[str, Any]],
) -> None:
    """Emit one block per list item, then the tables, code blocks and nested lists of it.

    The text of an item comes first. Tables and code blocks inside the item are separate
    blocks, emitted right after the item block in document order; nested lists follow.

    Args:
        node: The ``bullet_list`` or ``ordered_list`` node.
        state: Mutable walk state of the document.
        list_ctx_stack: Enclosing list contexts, outermost first.
    """
    marker_kind: Literal["bullet", "ordered"] = (
        "bullet" if node.type == "bullet_list" else "ordered"
    )
    start_attr = node.attrGet("start") if marker_kind == "ordered" else None
    level = len(list_ctx_stack) + 1
    parent_ctx = list_ctx_stack[-1] if list_ctx_stack else None
    ancestor_ids = list(parent_ctx["ancestor_ids"]) if parent_ctx else []
    ancestor_texts = list(parent_ctx["ancestor_texts"]) if parent_ctx else []
    intro = state.intro_id if level == 1 else (parent_ctx["intro"] if parent_ctx else None)
    idx = int(start_attr) if start_attr is not None else 1

    for item in node.children:
        own_nodes = [c for c in item.children if c.type not in ("bullet_list", "ordered_list")]
        nested_nodes = [c for c in item.children if c.type in ("bullet_list", "ordered_list")]

        if own_nodes:
            mapped = [c for c in own_nodes if c.map is not None]
            ls = (
                min(map_of(c)[0] for c in mapped)
                if mapped
                else (map_of(item)[0] if item.map else 1)
            )
            le = (
                max(map_of(c)[1] for c in mapped)
                if mapped
                else (map_of(item)[1] if item.map else ls)
            )
            parts: list[Part] = []
            events: list[SanitizationEvent] = []
            followers: list[SyntaxTreeNode] = []
            for c in own_nodes:
                cls = (map_of(c)[0]) if c.map else ls
                if c.type in ("paragraph", "heading"):
                    t, e = render_inline(inline_tokens_of(c), cls, state.line_index)
                    parts.append(Part(t, cls, is_code=False))
                    events.extend(e)
                elif c.type == "blockquote":
                    inner, e = flatten_blockquote(c, cls, state.line_index)
                    parts.extend(inner)
                    events.extend(e)
                elif c.type == "html_block":
                    t, raw_e = sanitize_html_block(c.content)
                    parts.append(Part(t, cls, is_code=False))
                    events.extend(
                        make_event(
                            ev.kind,
                            ev.tag,
                            cls + ev.line_offset,
                            state.line_index,
                            ev.detail,
                        )
                        for ev in raw_e
                    )
                elif c.type in ("table", "code_block", "fence"):
                    followers.append(c)

            item_text, warnings = normalize_parts(state, parts)
            if not item_text.strip():
                # Nothing visible survived: no block. The events go to document level,
                # so an empty string never enters ancestor_texts of the nested items.
                settle_blank(state, events, warnings)
                child_ids = ancestor_ids
                child_texts = ancestor_texts
            else:
                this_ctx = ListContext(
                    ancestor_block_ids=ancestor_ids,
                    ancestor_texts=ancestor_texts,
                    marker_kind=marker_kind,
                    marker_start=idx if marker_kind == "ordered" else None,
                    level=level,
                    intro_block_id=intro,
                )
                block = finish_block(
                    state,
                    type_="list_item",
                    text=item_text,
                    warnings=warnings,
                    events=events,
                    line_start=ls,
                    line_end=le,
                    list_context=this_ctx,
                )
                child_ids = [*ancestor_ids, block.id]
                child_texts = [*ancestor_texts, block.text]

            for follower in followers:
                state.intro_id = None
                if follower.type == "table":
                    emit_table(follower, state)
                else:
                    emit_code_block(follower, state)
        else:
            child_ids = ancestor_ids
            child_texts = ancestor_texts

        if nested_nodes:
            new_stack = [
                *list_ctx_stack,
                {"ancestor_ids": child_ids, "ancestor_texts": child_texts, "intro": intro},
            ]
            walk_siblings(nested_nodes, state, new_stack)
        idx += 1
