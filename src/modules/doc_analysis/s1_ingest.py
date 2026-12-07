"""Stage 1 (``s01_ingest``): Markdown document to numbered blocks (``blocks.json``).

The stage checks size and encoding, removes a leading byte-order mark, hands the text to a
``DocumentParser`` and redacts known secrets from the text of every block. Byte offsets in
the output refer to the raw submitted document, so redaction changes texts, not offsets.
"""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import JsonValue

from src.domain.blocks import DocumentBlocks
from src.domain.request import RunRequest
from src.domain.run import StageResult
from src.domain.s1_unicode_policy import UNICODE_POLICY_VERSION
from src.kernel.errors import DocumentInvalidEncodingError, DocumentTooLargeError
from src.kernel.hashing import HASH_PREFIX, sha256_hex
from src.modules.stage import StageContext
from src.ports.s1_document_parser import DocumentParser

STAGE_NAME = "s01_ingest"
BLOCKS_ARTIFACT = "blocks.json"
UTF8_BOM = b"\xef\xbb\xbf"
BOM_CHARACTER = "\ufeff"


@dataclass(frozen=True, slots=True)
class IngestLimits:
    """Size limits of the stage (UTF-8 bytes)."""

    max_document_bytes: int
    max_block_bytes: int

    def __post_init__(self) -> None:
        """Reject nonpositive bounds before parsing any input."""
        if self.max_document_bytes <= 0 or self.max_block_bytes <= 0:
            msg = "Ingest size limits must be positive"
            raise ValueError(msg)


class IngestStage:
    """Stage 1: the document in the run request becomes ``blocks.json``.

    Args:
        parser: Markdown parser behind the ``DocumentParser`` port.
        limits: Document and block size limits.
        redact: Removes known secrets from any JSON-like value (the kernel redactor).
    """

    name = STAGE_NAME

    def __init__(
        self,
        parser: DocumentParser,
        limits: IngestLimits,
        redact: Callable[[object], object],
    ) -> None:
        """Store the collaborators."""
        self._parser = parser
        self._limits = limits
        self._redact = redact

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
        ctx.log(
            STAGE_NAME,
            "در حال بررسی کدگذاری UTF-8 و تجزیه ساختار Markdown سند...",
            level="running",
        )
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
            blocks=blocks,
            document_sanitization_events=doc_events,
        )
        ref = ctx.write_json(BLOCKS_ARTIFACT, self._redact_document(document))
        stats = _summary(document)
        ctx.log(
            STAGE_NAME,
            f"سند تجزیه شد: {stats['block_count']} بلوک در {stats['section_count']} بخش.",
            level="done",
            details=stats,
        )
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(ref,),
            summary=stats,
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

    def _redact_document(self, document: DocumentBlocks) -> DocumentBlocks:
        """Redact every string of the stored document: texts, headers, event details."""
        dumped = self._redact(document.model_dump(mode="json"))
        return DocumentBlocks.model_validate(_redact_keys(dumped, self._redact))


def _summary(document: DocumentBlocks) -> dict[str, JsonValue]:
    return {
        "block_count": len(document.blocks),
        "section_count": len({block.section_no for block in document.blocks}),
        "sanitization_events": len(document.document_sanitization_events)
        + sum(len(block.sanitization_events) for block in document.blocks),
        "unicode_warnings": sum(len(block.unicode_warnings) for block in document.blocks),
        "oversized_blocks": sum(1 for block in document.blocks if block.oversized),
    }


def _redact_keys(value: object, redact: Callable[[object], object]) -> object:
    """Redact mapping keys as well as values: a header name can carry a secret too."""
    if isinstance(value, dict):
        return {
            (str(redact(key)) if isinstance(key, str) else key): _redact_keys(item, redact)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_keys(item, redact) for item in value]
    return value
