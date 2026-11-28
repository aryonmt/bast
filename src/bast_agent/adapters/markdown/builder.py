"""Build numbered blocks, heading paths and table contexts (stage 1, subsections 2 and 4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from bast_agent.adapters.markdown.inline import inline_tokens_of, render_inline
from bast_agent.adapters.markdown.line_index import LineIndex, map_of
from bast_agent.domain.blocks import (
    Block,
    BlockType,
    HeadingRef,
    ListContext,
    SanitizationEvent,
    TableCell,
    TableContext,
)
from bast_agent.domain.unicode_policy import normalize_unicode

if TYPE_CHECKING:
    from markdown_it.tree import SyntaxTreeNode


@dataclass
class State:
    """Mutable state of one document walk: section numbers, heading path and blocks so far."""

    line_index: LineIndex
    top_level_depth: int | None
    max_block_bytes: int
    section_no: int = 0
    block_no: int = 0
    heading_stack: list[HeadingRef] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    doc_events: list[SanitizationEvent] = field(default_factory=list)
    intro_id: str | None = None

    def next_id(self) -> str:
        """Allocate the id of the next block in the current section."""
        self.block_no += 1
        return f"B-{str(self.section_no).zfill(2)}-{str(self.block_no).zfill(2)}"

    def enter_heading(self, level: int) -> None:
        """Start a new section when a top-level heading is reached."""
        if self.top_level_depth is not None and level == self.top_level_depth:
            self.section_no += 1
            self.block_no = 0


def find_top_level_heading_depth(root: SyntaxTreeNode) -> int | None:
    """Shallowest heading level among the document's own top-level headings.

    Only direct children of the root count. A heading nested inside a blockquote or
    a list item is part of that block's text, not a section of this document, and
    `_walk_siblings` never starts a section for it — so letting it set the depth
    here would push every real section into `00`.
    """
    best: int | None = None
    for node in root.children:
        if node.type == "heading":
            level = int(node.tag[1])
            if best is None or level < best:
                best = level
    return best


def finish_block(
    state: State,
    *,
    type_: BlockType,
    raw_text: str,
    events: list[SanitizationEvent],
    line_start: int,
    line_end: int,
    structural: bool = False,
    list_context: ListContext | None = None,
    table_context: TableContext | None = None,
    code_language: str | None = None,
    keep_unicode_content: bool = False,
    unicode_line_start: int | None = None,
) -> Block:
    """Create one block with its context, append it to the state and return it."""
    clean_text, warnings = normalize_unicode(
        raw_text,
        line_start if unicode_line_start is None else unicode_line_start,
        state.line_index.start_byte,
        keep_content=keep_unicode_content,
    )
    start_b, end_b = state.line_index.source_range(line_start, line_end)
    block_id = state.next_id()
    block = Block(
        id=block_id,
        type=type_,
        structural=structural,
        text=clean_text,
        section_no=str(state.section_no).zfill(2),
        block_no=block_id.split("-")[-1],
        heading_path=list(state.heading_stack),
        line_start=line_start,
        line_end=line_end,
        source_start_byte=start_b,
        source_end_byte=end_b,
        list_context=list_context,
        table_context=table_context,
        code_language=code_language,
        sanitization_events=events,
        unicode_warnings=warnings,
        oversized=len(clean_text.encode("utf-8")) > state.max_block_bytes,
    )
    state.blocks.append(block)
    return block


def emit_table_row(
    tr: SyntaxTreeNode,
    state: State,
    *,
    is_header: bool,
    header_texts: list[str],
    table_id: str | None,
    intro: str | None,
) -> Block:
    """Build one table_row block. Returns it so the caller can track the table id."""
    ls, le = map_of(tr)
    clean_cells: list[str] = []
    events: list[SanitizationEvent] = []
    row_warnings = []

    for cell in tr.children:
        raw_cell, ev = render_inline(inline_tokens_of(cell), ls, state.line_index)
        clean_cell, w = normalize_unicode(raw_cell, ls, state.line_index.start_byte)
        clean_cells.append(clean_cell)
        events.extend(ev)
        row_warnings.extend(w)

    if is_header:
        header_texts[:] = clean_cells

    headers = list(header_texts)
    cell_objs = [
        TableCell(
            column=i,
            header=headers[i] if i < len(headers) else f"col_{i + 1}",
            text=clean_cells[i],
        )
        for i in range(len(clean_cells))
    ]
    # First cell wins for a repeated header name; `cells` keeps every cell in order.
    cell_map: dict[str, str] = {}
    for cell_obj in cell_objs:
        if cell_obj.header not in cell_map:
            cell_map[cell_obj.header] = cell_obj.text

    row_text = " | ".join(clean_cells)
    start_b, end_b = state.line_index.source_range(ls, le)
    block_id = state.next_id()
    block = Block(
        id=block_id,
        type="table_row",
        structural=is_header,
        text=row_text,
        section_no=str(state.section_no).zfill(2),
        block_no=block_id.split("-")[-1],
        heading_path=list(state.heading_stack),
        line_start=ls,
        line_end=le,
        source_start_byte=start_b,
        source_end_byte=end_b,
        table_context=TableContext(
            table_id=table_id or block_id,
            header_texts=headers,
            cells=cell_objs,
            cell_by_header=cell_map,
            intro_block_id=intro,
        ),
        sanitization_events=events,
        unicode_warnings=row_warnings,
        oversized=len(row_text.encode("utf-8")) > state.max_block_bytes,
    )
    state.blocks.append(block)
    return block


def emit_table(node: SyntaxTreeNode, state: State) -> None:
    """Every row of a table is its own block; the header row's id identifies the table."""
    intro = state.intro_id
    header_texts: list[str] = []
    table_id: str | None = None
    for section in node.children:
        is_header = section.type == "thead"
        if section.type not in ("thead", "tbody"):
            continue
        for tr in section.children:
            block = emit_table_row(
                tr,
                state,
                is_header=is_header,
                header_texts=header_texts,
                table_id=table_id,
                intro=intro,
            )
            if is_header and table_id is None:
                table_id = block.id
    state.intro_id = None
