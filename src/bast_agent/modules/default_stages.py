"""Default stage wiring: which implementation backs each implemented registry entry."""

from collections.abc import Callable, Mapping

from bast_agent.modules.doc_analysis.s01_ingest import IngestLimits, IngestStage
from bast_agent.modules.stage import Stage
from bast_agent.ports.document_parser import DocumentParser


def build_default_stages(
    *,
    parser: DocumentParser,
    limits: IngestLimits,
    redact_text: Callable[[str], str],
) -> Mapping[str, Stage]:
    """Create the implementations of every stage the registry marks as implemented.

    Args:
        parser: Markdown parser behind the ``DocumentParser`` port.
        limits: Size limits handed to the ingest stage.
        redact_text: Redactor applied to block texts.

    Returns:
        Stage implementations keyed by stage name.
    """
    ingest = IngestStage(parser, limits, redact_text)
    return {ingest.name: ingest}
