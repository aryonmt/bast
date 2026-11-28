"""Stage 1 (``s01_ingest``): Markdown document to numbered blocks (``blocks.json``).

The stage checks size and encoding, removes a leading byte-order mark, hands the text to a
``DocumentParser`` and redacts known secrets from the text of every block. Byte offsets in
the output refer to the raw submitted document, so redaction changes texts, not offsets.
"""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import JsonValue

from bast_agent.domain.blocks import Block, DocumentBlocks, HeadingRef, TableContext
from bast_agent.domain.request import RunRequest
from bast_agent.domain.run import StageResult
from bast_agent.domain.unicode_policy import UNICODE_POLICY_VERSION
from bast_agent.kernel.errors import DocumentInvalidEncodingError, DocumentTooLargeError
from bast_agent.kernel.hashing import HASH_PREFIX, sha256_hex
from bast_agent.modules.stage import StageContext
from bast_agent.ports.document_parser import DocumentParser

STAGE_NAME = "s01_ingest"
BLOCKS_ARTIFACT = "blocks.json"
UTF8_BOM = b"\xef\xbb\xbf"
BOM_CHARACTER = "\ufeff"


@dataclass(frozen=True, slots=True)
class IngestLimits:
    """Size limits of the stage (UTF-8 bytes)."""

    max_document_bytes: int
    max_block_bytes: int


class IngestStage:
    """Stage 1: the document in the run request becomes ``blocks.json``.

    Args:
        parser: Markdown parser behind the ``DocumentParser`` port.
        limits: Document and block size limits.
        redact_text: Removes known secrets from a text (the runner's redactor).
    """

    name = STAGE_NAME

    def __init__(
        self,
        parser: DocumentParser,
        limits: IngestLimits,
        redact_text: Callable[[str], str],
    ) -> None:
        """Store the collaborators."""
        self._parser = parser
        self._limits = limits
        self._redact = redact_text

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        """Validate the document, parse it, redact it and store ``blocks.json``.

        Args:
            request: Run input holding the Markdown document.
            ctx: Run-scoped context (run id, store).

        Returns:
            Result listing ``blocks.json`` and counts of blocks, sections and warnings.

        Raises:
            DocumentInvalidEncodingError: If the text cannot be encoded as UTF-8.
            DocumentTooLargeError: If the document exceeds ``max_document_bytes``.
            DocumentEmptyError: If no visible block remains.
        """
        text = request.document.markdown
        raw = self._encode(text)
        has_bom = text.startswith(BOM_CHARACTER)
        body = text[1:] if has_bom else text
        blocks, doc_events = self._parser.parse(
            body,
            byte_offset=len(UTF8_BOM) if has_bom else 0,
            max_block_bytes=self._limits.max_block_bytes,
        )
        document = DocumentBlocks(
            run_id=ctx.run_id,
            document_hash=f"{HASH_PREFIX}{sha256_hex(raw)}",
            document_bytes=len(raw),
            leading_bom_removed=has_bom,
            unicode_policy_version=UNICODE_POLICY_VERSION,
            blocks=[self._redact_block(block) for block in blocks],
            document_sanitization_events=doc_events,
        )
        ref = ctx.write_json(BLOCKS_ARTIFACT, document)
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(ref,),
            summary=_summary(document),
        )

    def _encode(self, text: str) -> bytes:
        try:
            raw = text.encode("utf-8")
        except UnicodeEncodeError as exc:
            msg = "document is not valid UTF-8"
            raise DocumentInvalidEncodingError(msg) from exc
        if len(raw) > self._limits.max_document_bytes:
            raise DocumentTooLargeError(len(raw), self._limits.max_document_bytes)
        return raw

    def _redact_block(self, block: Block) -> Block:
        heading_path = tuple(
            HeadingRef(level=h.level, text=self._redact(h.text), block_id=h.block_id)
            for h in block.heading_path
        )
        list_context = block.list_context
        if list_context is not None:
            list_context = list_context.model_copy(
                update={"ancestor_texts": [self._redact(t) for t in list_context.ancestor_texts]}
            )
        table_context = block.table_context
        if table_context is not None:
            table_context = _redact_table(table_context, self._redact)
        return block.model_copy(
            update={
                "text": self._redact(block.text),
                "heading_path": list(heading_path),
                "list_context": list_context,
                "table_context": table_context,
            }
        )


def _redact_table(table: TableContext, redact: Callable[[str], str]) -> TableContext:
    cells = [cell.model_copy(update={"text": redact(cell.text)}) for cell in table.cells]
    return table.model_copy(
        update={
            "cells": cells,
            "cell_by_header": {name: redact(text) for name, text in table.cell_by_header.items()},
        }
    )


def _summary(document: DocumentBlocks) -> dict[str, JsonValue]:
    return {
        "block_count": len(document.blocks),
        "section_count": len({block.section_no for block in document.blocks}),
        "sanitization_events": len(document.document_sanitization_events)
        + sum(len(block.sanitization_events) for block in document.blocks),
        "unicode_warnings": sum(len(block.unicode_warnings) for block in document.blocks),
        "oversized_blocks": sum(1 for block in document.blocks if block.oversized),
    }
