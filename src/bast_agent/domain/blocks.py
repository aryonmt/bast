"""Run input and numbered document blocks (architecture.md, section 3 and stage 1).

Only the settled core of the contracts is modelled. The full ``Block`` contract (heading
path, byte offsets, context, sanitization events, unicode warnings) arrives with task
T03 together with the real Markdown parser.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class DocumentInput(BaseModel):
    """The business analysis document of a run (``document`` in ``POST /v1/runs``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str
    version: str
    markdown: str


class RunRequest(BaseModel):
    """Input of one run. Target, accounts and gate policy join it with their tasks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    document: DocumentInput


class BlockType(StrEnum):
    """Kinds of independent document block."""

    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE_ROW = "table_row"
    CODE_BLOCK = "code_block"
    BLOCKQUOTE = "blockquote"


class Block(BaseModel):
    """One numbered block of the document; later stages refer to it only by ``id``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^B-\d{2,}-\d{2,}$")
    type: BlockType
    text: str
    section_no: int = Field(ge=0)
    block_no: int = Field(ge=1)
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)


class BlockSet(BaseModel):
    """Content of ``blocks.json``; ``doc_id`` and ``version`` identify the source document."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    doc_id: str
    version: str
    document_hash: str
    blocks: tuple[Block, ...]
