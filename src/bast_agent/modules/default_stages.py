"""Default stage wiring: which implementation backs each implemented registry entry."""

from collections.abc import Callable, Mapping

from bast_agent.modules.doc_analysis.s01_ingest import IngestLimits, IngestStage
from bast_agent.modules.doc_analysis.s02_extract import ExtractLimits, ExtractStage
from bast_agent.modules.stage import Stage
from bast_agent.ports.document_parser import DocumentParser
from bast_agent.ports.llm_provider import LlmProvider


def build_default_stages(
    *,
    parser: DocumentParser,
    limits: IngestLimits,
    redact: Callable[[object], object],
    llm: LlmProvider,
    extract_limits: ExtractLimits | None = None,
) -> Mapping[str, Stage]:
    """Create the implementations of every stage the registry marks as implemented.

    Args:
        parser: Markdown parser behind the ``DocumentParser`` port.
        limits: Size limits handed to the ingest stage.
        redact: Redactor applied to every string of stored artifacts.
        llm: Structured LLM provider behind the ``LlmProvider`` port for Model A.
        extract_limits: Optional chunking and retry limits for stage 2.

    Returns:
        Stage implementations keyed by stage name.
    """
    ingest = IngestStage(parser, limits, redact)
    extract = ExtractStage(llm, extract_limits or ExtractLimits(), redact)
    return {ingest.name: ingest, extract.name: extract}
