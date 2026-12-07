"""Unit tests for the stage 1 ingest stage: limits, redaction, summary and the stored document."""

import hashlib
import json

import pytest

from src.adapters.markdown.s1_parser import MarkdownDocumentParser
from src.domain.blocks import DocumentBlocks
from src.domain.request import DocumentInput, RunRequest
from src.domain.run import StageResult
from src.kernel.errors import (
    DocumentEmptyError,
    DocumentInvalidEncodingError,
    DocumentTooLargeError,
)
from src.kernel.redaction import REDACTED, redact
from src.modules.doc_analysis.s1_ingest import BLOCKS_ARTIFACT, IngestLimits, IngestStage
from src.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("document_limit", "block_limit"), [(0, 1), (1, 0), (-1, 1)])
def test_ingest_limits_reject_nonpositive_values(document_limit: int, block_limit: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        IngestLimits(max_document_bytes=document_limit, max_block_bytes=block_limit)


RUN_ID = "20261125T101500Z-000001"
SAMPLE = "intro\n\n# A\n\npara one\nline two\n\n- x\n- y\n\n# B\n\n1. z\n"
SECRET = "sk-FAKEFAKEFAKEFAKE0123456789"


def stage(
    *,
    max_document_bytes: int = 2_000_000,
    max_block_bytes: int = 6_000,
) -> IngestStage:
    limits = IngestLimits(max_document_bytes=max_document_bytes, max_block_bytes=max_block_bytes)
    return IngestStage(
        MarkdownDocumentParser(),
        limits,
        redact=redact,
    )


def request_with(markdown: str) -> RunRequest:
    return RunRequest(document=DocumentInput(doc_id="d", version="1", markdown=markdown))


def run(markdown: str, store: InMemoryRunStore, **limits: int) -> StageResult:
    return stage(**limits).run(request_with(markdown), StageContext(run_id=RUN_ID, store=store))


def stored(store: InMemoryRunStore) -> DocumentBlocks:
    return DocumentBlocks.model_validate_json(store.read_text(RUN_ID, BLOCKS_ARTIFACT))


def test_stored_document_has_the_raw_hash_and_size(store: InMemoryRunStore) -> None:
    run(SAMPLE, store)
    document = stored(store)
    raw = SAMPLE.encode("utf-8")
    assert document.document_hash == f"sha256:{hashlib.sha256(raw).hexdigest()}"
    assert document.document_bytes == len(raw)
    assert document.run_id == RUN_ID


def test_summary_counts_blocks_sections_and_warnings(store: InMemoryRunStore) -> None:
    result = run(SAMPLE, store)
    assert result.artifact_paths() == [BLOCKS_ARTIFACT]
    assert result.summary["block_count"] == 7
    assert result.summary["section_count"] == 3
    assert result.summary["oversized_blocks"] == 0


def test_known_secret_is_redacted_in_stored_block_text(store: InMemoryRunStore) -> None:
    run(f"# A\n\nkey {SECRET} here\n", store)
    blocks = [b.text for b in stored(store).blocks]
    assert all(SECRET not in text for text in blocks)
    assert any(REDACTED in text for text in blocks)
    assert SECRET not in json.dumps(stored(store).model_dump(mode="json"))


def test_empty_document_is_rejected(store: InMemoryRunStore) -> None:
    with pytest.raises(DocumentEmptyError):
        run("  \n", store)


def test_oversized_document_is_rejected_before_parsing(store: InMemoryRunStore) -> None:
    with pytest.raises(DocumentTooLargeError):
        run("x" * 11, store, max_document_bytes=10)


def test_text_that_cannot_be_encoded_as_utf8_is_rejected(store: InMemoryRunStore) -> None:
    with pytest.raises(DocumentInvalidEncodingError):
        run("broken \ud800 text", store)


def test_leading_byte_order_mark_is_removed_and_recorded(store: InMemoryRunStore) -> None:
    run("\ufeff# A\n\ntext\n", store)
    document = stored(store)
    assert document.leading_bom_removed is True
    assert document.blocks[0].text == "A"


def test_secret_in_table_header_and_event_detail_is_redacted(store: InMemoryRunStore) -> None:
    markdown = f"| {SECRET} | b |\n| --- | --- |\n| 1 | 2 |\n\n[{SECRET}]: https://example.com\n"
    run(markdown, store)
    dumped = json.dumps(stored(store).model_dump(mode="json"), ensure_ascii=False)
    assert SECRET not in dumped
    assert REDACTED in dumped
