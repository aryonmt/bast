"""Render Markdown inline tokens to plain text, sanitizing inline HTML (stage 1, sections 5-6)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bast_agent.adapters.markdown.html_sanitize import classify_inline_html, sanitize_html_block
from bast_agent.adapters.markdown.line_index import LineIndex, make_event, map_of

if TYPE_CHECKING:
    from markdown_it.token import Token
    from markdown_it.tree import SyntaxTreeNode

    from bast_agent.domain.blocks import SanitizationEvent


def render_inline(
    tokens: list[Token],
    line_start: int,
    line_index: LineIndex,
) -> tuple[str, list[SanitizationEvent]]:
    """Render flat markdown-it inline tokens, sanitizing inline HTML and link titles."""
    out: list[str] = []
    events: list[SanitizationEvent] = []
    suppress_stack: list[str] = []
    unwrapped_stack: list[str] = []
    link_href_stack: list[str] = []
    line = line_start

    def emit_text(s: str) -> None:
        if not suppress_stack:
            out.append(s)

    for tok in tokens:
        if tok.type == "html_inline":
            info = classify_inline_html(tok.content)
            kind = info["kind"]

            if kind == "comment":
                if not suppress_stack:
                    events.append(
                        make_event(
                            "removed_comment", None, line, line_index, "inline HTML comment removed"
                        )
                    )
                line += tok.content.count("\n")
                continue

            if kind == "close":
                tag_name = info["tag"]
                if suppress_stack:
                    if suppress_stack[-1] == tag_name:
                        suppress_stack.pop()
                elif unwrapped_stack and unwrapped_stack[-1] == tag_name:
                    unwrapped_stack.pop()
                elif info["unwrap"]:
                    # Stray closing tag of a known HTML tag (e.g. stray </span>)
                    pass
                else:
                    # Unknown bare closing tag (e.g. </document>): keep as literal inert text
                    emit_text(tok.content)
                line += tok.content.count("\n")
                continue

            if kind == "void":
                if not suppress_stack:
                    if info["suppress"]:
                        ev_kind = (
                            "removed_dangerous_tag"
                            if info.get("dangerous")
                            else "removed_hidden_element"
                        )
                        events.append(
                            make_event(
                                ev_kind,
                                info["tag"],
                                line,
                                line_index,
                                f"inline <{info['tag']}/> removed",
                            )
                        )
                    elif info["unwrap"]:
                        if info["tag"] == "br":
                            emit_text("\n")
                        if info["dropped_attrs"]:
                            events.append(
                                make_event(
                                    "dropped_attribute_text",
                                    info["tag"],
                                    line,
                                    line_index,
                                    "dropped attributes ("
                                    + ", ".join(info["dropped_attrs"])
                                    + f") on <{info['tag']}/>",
                                )
                            )
                        events.append(
                            make_event(
                                "unwrapped_tag",
                                info["tag"],
                                line,
                                line_index,
                                f"inline <{info['tag']}/> removed",
                            )
                        )
                    else:
                        emit_text(tok.content)
                line += tok.content.count("\n")
                continue

            if kind == "open":
                tag_name = info["tag"]
                if suppress_stack:
                    # Track nested same-name tags: an inner </span> must not end the outer one
                    if suppress_stack[-1] == tag_name:
                        suppress_stack.append(tag_name)
                elif info["suppress"]:
                    ev_kind = (
                        "removed_dangerous_tag"
                        if info.get("dangerous")
                        else "removed_hidden_element"
                    )
                    events.append(
                        make_event(
                            ev_kind,
                            tag_name,
                            line,
                            line_index,
                            f"inline <{tag_name}> removed with its content ({info.get('reason')})",
                        )
                    )
                    suppress_stack.append(tag_name)
                elif info["unwrap"]:
                    unwrapped_stack.append(tag_name)
                    if info["dropped_attrs"]:
                        events.append(
                            make_event(
                                "dropped_attribute_text",
                                tag_name,
                                line,
                                line_index,
                                "dropped attributes ("
                                + ", ".join(info["dropped_attrs"])
                                + f") on <{tag_name}>",
                            )
                        )
                    events.append(
                        make_event(
                            "unwrapped_tag",
                            tag_name,
                            line,
                            line_index,
                            f"unwrapped inline <{tag_name}>",
                        )
                    )
                else:
                    emit_text(tok.content)
                line += tok.content.count("\n")
                continue

            emit_text(tok.content)
            line += tok.content.count("\n")
            continue

        if tok.type == "text":
            emit_text(tok.content)
        elif tok.type == "code_inline":
            emit_text(f"`{tok.content}`")
        elif tok.type in ("softbreak", "hardbreak"):
            emit_text("\n")
            line += 1
        elif tok.type in ("strong_open", "strong_close"):
            emit_text("**")
        elif tok.type in ("em_open", "em_close"):
            emit_text("*")
        elif tok.type in ("s_open", "s_close"):
            emit_text("~~")
        elif tok.type == "link_open":
            if not suppress_stack:
                href = str(tok.attrGet("href") or "")
                if tok.attrGet("title"):
                    events.append(
                        make_event(
                            "dropped_attribute_text",
                            "a",
                            line,
                            line_index,
                            "dropped Markdown link title",
                        )
                    )
                link_href_stack.append(href)
                emit_text("[")
        elif tok.type == "link_close":
            if not suppress_stack and link_href_stack:
                href = link_href_stack.pop()
                emit_text(f"]({href})")
        elif tok.type == "image" and not suppress_stack:
            alt = tok.content or ""
            src = tok.attrGet("src") or ""
            if tok.attrGet("title"):
                events.append(
                    make_event(
                        "dropped_attribute_text",
                        "img",
                        line,
                        line_index,
                        "dropped Markdown image title",
                    )
                )
            emit_text(f"![{alt}]({src})")

    return "".join(out), events


def inline_tokens_of(node: SyntaxTreeNode) -> list[Token]:
    """Return the inline tokens of the first inline child of a block node."""
    for child in node.children:
        if child.type == "inline" and child.token is not None:
            return child.token.children or []
    return []


def flatten_blockquote(
    node: SyntaxTreeNode,
    line_start: int,
    line_index: LineIndex,
) -> tuple[str, list[SanitizationEvent]]:
    """Flatten a blockquote or list-item subtree into text, sanitizing its contents."""
    parts: list[str] = []
    events: list[SanitizationEvent] = []

    def walk(n: SyntaxTreeNode) -> None:
        ls = (map_of(n)[0]) if n.map else line_start
        if n.type in ("heading", "paragraph"):
            text, ev = render_inline(inline_tokens_of(n), ls, line_index)
            parts.append(text)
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
            parts.append(n.content)
        elif n.type in ("th", "td"):
            text, ev = render_inline(inline_tokens_of(n), ls, line_index)
            parts.append(text)
            events.extend(ev)
        elif n.type == "html_block":
            text, raw_events = sanitize_html_block(n.content)
            parts.append(text)
            events.extend(
                make_event(e.kind, e.tag, ls + e.line_offset, line_index, e.detail)
                for e in raw_events
            )

    for child in node.children:
        walk(child)
    return "\n".join(p for p in parts if p.strip()), events
