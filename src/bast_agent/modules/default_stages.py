"""Default stage wiring: which implementation backs each implemented registry entry."""

from collections.abc import Mapping

from bast_agent.modules.doc_analysis.s01_ingest import IngestStage
from bast_agent.modules.stage import Stage


def build_default_stages(*, max_document_bytes: int) -> Mapping[str, Stage]:
    """Create the implementations of every stage the registry marks as implemented.

    Args:
        max_document_bytes: Size limit handed to the ingest stage.

    Returns:
        Stage implementations keyed by stage name.
    """
    ingest = IngestStage(max_document_bytes=max_document_bytes)
    return {ingest.name: ingest}
