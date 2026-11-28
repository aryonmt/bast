"""Stage 1 (walking skeleton): read the document into numbered blocks.

**This is not the T03 implementation.** The real stage (T03) uses a Markdown parser
(CommonMark + GFM, HTML sanitizer, tables, code fences, nested lists). The skeleton splits
lines with plain string methods so that the whole pipeline (run folder, trace, status) can
be proven end to end. Supported here: ``#`` headings, ``-``/``*``/``+``/``1.`` list items and
paragraphs separated by blank lines. Tables, code fences and quotes are treated as paragraph
text until T03 replaces this file.

Output: ``blocks.json`` (``BlockSet``). Block ids follow ``B-<section>-<block>``; text
before the first ``# `` heading belongs to section 0.
"""

from dataclasses import dataclass, field

from bast_agent.domain.blocks import Block, BlockSet, BlockType, RunRequest
from bast_agent.domain.run import StageResult
from bast_agent.kernel.errors import (
    DocumentEmptyError,
    DocumentInvalidEncodingError,
    DocumentTooLargeError,
)
from bast_agent.kernel.hashing import HASH_PREFIX, sha256_hex
from bast_agent.kernel.ids import format_block_id
from bast_agent.modules.stage import StageContext

STAGE_NAME = "s01_ingest"
MAX_HEADING_LEVEL = 6
_LIST_MARKERS = ("- ", "* ", "+ ")


@dataclass
class _Splitter:
    """Accumulates blocks while lines are fed in order."""

    section_no: int = 0
    block_no: int = 0
    blocks: list[Block] = field(default_factory=list)
    _para: list[str] = field(default_factory=list)
    _para_start: int = 0

    def feed(self, line_no: int, raw: str) -> None:
        """Consume one source line (1-based ``line_no``)."""
        line = raw.strip()
        if not line:
            self.flush(line_no - 1)
        elif (heading := _heading_text(line)) is not None:
            self.flush(line_no - 1)
            if line.startswith("# "):
                self.section_no, self.block_no = self.section_no + 1, 0
            self._add(BlockType.HEADING, heading, line_no, line_no)
        elif (item := _list_item_text(line)) is not None:
            self.flush(line_no - 1)
            self._add(BlockType.LIST_ITEM, item, line_no, line_no)
        else:
            if not self._para:
                self._para_start = line_no
            self._para.append(line)

    def flush(self, last_line: int) -> None:
        """Close the pending paragraph, if any, ending at ``last_line``."""
        if self._para:
            self._add(BlockType.PARAGRAPH, "\n".join(self._para), self._para_start, last_line)
            self._para = []

    def _add(self, kind: BlockType, text: str, start: int, end: int) -> None:
        self.block_no += 1
        self.blocks.append(
            Block(
                id=format_block_id(self.section_no, self.block_no),
                type=kind,
                text=text,
                section_no=self.section_no,
                block_no=self.block_no,
                line_start=start,
                line_end=end,
            )
        )


def _heading_text(line: str) -> str | None:
    hashes = len(line) - len(line.lstrip("#"))
    if 1 <= hashes <= MAX_HEADING_LEVEL and line[hashes : hashes + 1] == " ":
        return line[hashes:].strip()
    return None


def _list_item_text(line: str) -> str | None:
    if line.startswith(_LIST_MARKERS):
        return line[2:].strip()
    number, dot, rest = line.partition(". ")
    if dot and number.isdigit():
        return rest.strip()
    return None


def split_blocks(markdown: str) -> list[Block]:
    """Split ``markdown`` into numbered blocks (skeleton rules, see module docstring).

    Args:
        markdown: Document text.

    Returns:
        Blocks in document order.
    """
    lines = markdown.splitlines()
    splitter = _Splitter()
    for line_no, raw in enumerate(lines, start=1):
        splitter.feed(line_no, raw)
    splitter.flush(len(lines))
    return splitter.blocks


class IngestStage:
    """Stage 1: turn the submitted document into ``blocks.json``.

    Args:
        max_document_bytes: Documents larger than this (UTF-8 bytes) are rejected.
    """

    name = STAGE_NAME

    def __init__(self, *, max_document_bytes: int) -> None:
        """Store the size limit."""
        self._max_bytes = max_document_bytes

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        """Validate the document, split it, write ``blocks.json``.

        Args:
            request: Run input holding the Markdown document.
            ctx: Run-scoped context (run id, store).

        Returns:
            Result listing ``blocks.json`` and block/section counts.

        Raises:
            DocumentInvalidEncodingError: If the text cannot be encoded as UTF-8.
            DocumentEmptyError: If the document has no non-blank text.
            DocumentTooLargeError: If the document exceeds ``max_document_bytes``.
        """
        text = request.document.markdown
        raw = self._encode(text)
        if not text.strip():
            msg = "document has no text"
            raise DocumentEmptyError(msg)
        blocks = split_blocks(text)
        document = BlockSet(
            run_id=ctx.run_id,
            doc_id=request.document.doc_id,
            version=request.document.version,
            document_hash=f"{HASH_PREFIX}{sha256_hex(raw)}",
            blocks=tuple(blocks),
        )
        ref = ctx.write_json("blocks.json", document)
        sections = {block.section_no for block in blocks}
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(ref,),
            summary={"block_count": len(blocks), "section_count": len(sections)},
        )

    def _encode(self, text: str) -> bytes:
        try:
            raw = text.encode("utf-8")
        except UnicodeEncodeError as exc:
            msg = "document is not valid UTF-8"
            raise DocumentInvalidEncodingError(msg) from exc
        if len(raw) > self._max_bytes:
            raise DocumentTooLargeError(len(raw), self._max_bytes)
        return raw
