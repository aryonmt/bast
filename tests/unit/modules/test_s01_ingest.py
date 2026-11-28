"""Unit tests for the walking-skeleton ingest stage (``s01_ingest``)."""

import json

import pytest

from bast_agent.domain.blocks import DocumentInput, RunRequest
from bast_agent.kernel.errors import DocumentEmptyError, DocumentTooLargeError
from bast_agent.modules.doc_analysis.s01_ingest import IngestStage, split_blocks
from bast_agent.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.unit

RUN_ID = "20261125T101500Z-000001"
SAMPLE = "intro\n\n# A\n\npara one\nline two\n\n- x\n- y\n\n# B\n\n1. z\n"


def request_with(markdown: str) -> RunRequest:
    return RunRequest(document=DocumentInput(doc_id="d", version="1", markdown=markdown))


def test_blocks_follow_headings_paragraphs_and_list_items():
    rows = [(b.id, b.type.value, b.text, b.line_start, b.line_end) for b in split_blocks(SAMPLE)]
    assert rows == [
        ("B-00-01", "paragraph", "intro", 1, 1),
        ("B-01-01", "heading", "A", 3, 3),
        ("B-01-02", "paragraph", "para one\nline two", 5, 6),
        ("B-01-03", "list_item", "x", 8, 8),
        ("B-01-04", "list_item", "y", 9, 9),
        ("B-02-01", "heading", "B", 11, 11),
        ("B-02-02", "list_item", "z", 13, 13),
    ]


def test_run_writes_blocks_json_and_reports_counts(store: InMemoryRunStore) -> None:
    stage = IngestStage(max_document_bytes=1_000_000)
    result = stage.run(request_with(SAMPLE), StageContext(run_id=RUN_ID, store=store))

    stored = json.loads(store.read_text(RUN_ID, "blocks.json"))
    assert stored["run_id"] == RUN_ID
    assert stored["document_hash"].startswith("sha256:")
    assert len(stored["blocks"]) == 7
    assert result.summary == {"block_count": 7, "section_count": 3}
    assert result.artifact_paths() == ["blocks.json"]


def test_empty_document_is_rejected(store: InMemoryRunStore) -> None:
    stage = IngestStage(max_document_bytes=1_000_000)
    with pytest.raises(DocumentEmptyError):
        stage.run(request_with("  \n"), StageContext(run_id=RUN_ID, store=store))


def test_oversized_document_is_rejected(store: InMemoryRunStore) -> None:
    stage = IngestStage(max_document_bytes=10)
    with pytest.raises(DocumentTooLargeError):
        stage.run(request_with("x" * 11), StageContext(run_id=RUN_ID, store=store))
