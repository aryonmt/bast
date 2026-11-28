"""Block models of stage 1 (``blocks.json``): numbered blocks, their context and their warnings.

Pure data: no I/O and no parser library (stage 1, subsections 2 to 6 of ``architecture.md``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BlockType = Literal[
    "heading",
    "paragraph",
    "list_item",
    "table_row",
    "code_block",
    "blockquote",
]

SanitizationKind = Literal[
    "removed_comment",
    "removed_dangerous_tag",
    "removed_hidden_element",
    "removed_markup",
    "unwrapped_tag",
    "dropped_attribute_text",
]

# Category of the character, independent of what was done with it.
UnicodeAction = Literal["removed", "kept"]

UnicodeWarningKind = Literal[
    "bidi_control",
    "direction_mark",
    "stray_invisible",
    "control",
    "other_format",
    "separator",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SanitizationEvent(_StrictModel):
    """One removal or change made by the sanitizer, with its source line and byte range."""

    """One thing the sanitizer removed or changed, with where it was in the source.

    `source_start_byte`/`source_end_byte` cover the whole source line the construct
    starts on (architecture.md stage 1, subsection 4: Markdown parsers report
    positions per line).
    """

    kind: SanitizationKind
    tag: str | None = None
    line: int
    source_start_byte: int
    source_end_byte: int
    detail: str


class UnicodeFinding(_StrictModel):
    """One invisible or control character recognised by the Unicode policy."""

    """One invisible or control character the Unicode policy recognised.

    `action` says what actually happened to it, so a warning never claims a
    removal that did not take place. In code blocks nothing is ever removed, so
    `action` is always `"kept"` and `in_code` is `True`.
    """

    kind: UnicodeWarningKind
    action: Literal["removed", "kept"]
    codepoint: str  # e.g. "U+202E"
    in_code: bool = False
    line: int
    source_byte: int  # first byte of the line the character sits on


class HeadingRef(_StrictModel):
    """One heading on the path from the top of the document to a block."""

    level: int
    text: str
    block_id: str


class ListContext(_StrictModel):
    """Where a list item sits: its ancestors, marker and level."""

    ancestor_block_ids: list[str] = Field(default_factory=list)
    ancestor_texts: list[str] = Field(default_factory=list)
    marker_kind: Literal["bullet", "ordered"]
    marker_start: int | None = None
    level: int
    intro_block_id: str | None = None


class TableCell(_StrictModel):
    """One cell of a table row, with its column index and header name."""

    column: int
    header: str
    text: str


class TableContext(_StrictModel):
    """Structured view of one table row.

    `cells` is the authoritative, ordered list. `cell_by_header` is a convenience
    lookup that keeps the first cell of each header name; when a table repeats a
    header, later cells with that name are only in `cells`.
    """

    table_id: str
    header_texts: list[str]
    cells: list[TableCell] = Field(default_factory=list)
    cell_by_header: dict[str, str] = Field(default_factory=dict)
    intro_block_id: str | None = None


class Block(_StrictModel):
    """One numbered block of the document (``blocks.json`` element)."""

    id: str
    type: BlockType
    structural: bool = False
    text: str
    section_no: str
    block_no: str
    heading_path: list[HeadingRef] = Field(default_factory=list)
    line_start: int
    line_end: int
    source_start_byte: int
    source_end_byte: int
    list_context: ListContext | None = None
    table_context: TableContext | None = None
    code_language: str | None = None
    previous_block_id: str | None = None
    next_block_id: str | None = None
    sanitization_events: list[SanitizationEvent] = Field(default_factory=list)
    unicode_warnings: list[UnicodeFinding] = Field(default_factory=list)
    oversized: bool = False


class DocumentBlocks(_StrictModel):
    """Content of ``blocks.json``: the blocks of one document and its document-level facts."""

    schema_version: str = "1.1"
    run_id: str
    document_hash: str
    document_bytes: int
    leading_bom_removed: bool = False
    unicode_policy_version: str
    blocks: list[Block]
    document_sanitization_events: list[SanitizationEvent] = Field(default_factory=list)
