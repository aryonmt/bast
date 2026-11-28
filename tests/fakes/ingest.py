"""Run the real stage 1 (ingest with the Markdown parser) over fakes, for tests of the blocks.

The stage writes ``blocks.json`` into an in-memory run store; the helpers read it back as a
``DocumentBlocks`` model, so the tests see exactly what the pipeline stores.
"""

from bast_agent.adapters.markdown.parser import MarkdownDocumentParser
from bast_agent.domain.blocks import DocumentBlocks
from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.modules.doc_analysis.s01_ingest import BLOCKS_ARTIFACT, IngestLimits, IngestStage
from bast_agent.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore

RUN_ID = "20261125T101500Z-000001"
DEFAULT_MAX_DOCUMENT_BYTES = 2_000_000
DEFAULT_MAX_BLOCK_BYTES = 6_000


def stage_one(
    markdown: str,
    *,
    max_document_bytes: int = DEFAULT_MAX_DOCUMENT_BYTES,
    max_block_bytes: int = DEFAULT_MAX_BLOCK_BYTES,
) -> DocumentBlocks:
    """Run stage 1 on ``markdown`` and return the stored ``blocks.json``.

    Raises:
        BastError: Whatever the stage raises for an invalid document.
    """
    store = InMemoryRunStore()
    stage = IngestStage(
        MarkdownDocumentParser(),
        IngestLimits(max_document_bytes=max_document_bytes, max_block_bytes=max_block_bytes),
        redact_text=lambda text: text,
    )
    request = RunRequest(document=DocumentInput(doc_id="doc", version="1", markdown=markdown))
    stage.run(request, StageContext(run_id=RUN_ID, store=store))
    return DocumentBlocks.model_validate_json(store.read_text(RUN_ID, BLOCKS_ARTIFACT))


def stage_one_bytes(raw: bytes) -> DocumentBlocks:
    """Run stage 1 on a UTF-8 file's bytes (a leading byte-order mark is kept in the text)."""
    return stage_one(raw.decode("utf-8"))
