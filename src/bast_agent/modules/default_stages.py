"""Default stage wiring: which implementation backs each implemented registry entry."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from bast_agent.modules.agent_loop import AgentLoopStage, ProbeLimits
from bast_agent.modules.doc_analysis.extract_limits import ExtractLimits
from bast_agent.modules.doc_analysis.s01_ingest import IngestLimits, IngestStage
from bast_agent.modules.doc_analysis.s02_extract import ExtractStage
from bast_agent.modules.doc_analysis.s03_structural_check import StructuralCheckStage
from bast_agent.modules.doc_analysis.s04_semantic_judge import SemanticJudgeStage
from bast_agent.modules.doc_analysis.s05_matrix import MatrixStage
from bast_agent.modules.report import ReportStage
from bast_agent.modules.stage import Stage
from bast_agent.ports.clock import Clock
from bast_agent.ports.document_parser import DocumentParser
from bast_agent.ports.llm_provider import LlmProvider
from bast_agent.ports.target_probe import TargetProbe


@dataclass(frozen=True, slots=True)
class TargetInputs:
    """What stage 8 needs from a run that has a test system.

    Attributes:
        probe: Read-only probe of the test system.
        openapi: The run's OpenAPI document (its ``paths`` decide what is probed).
        limits: Request budget of stage 8.
    """

    probe: TargetProbe
    openapi: Mapping[str, Any]
    limits: ProbeLimits | None = None


def build_default_stages(  # noqa: PLR0913 - keyword-only options of the stages
    *,
    parser: DocumentParser,
    limits: IngestLimits,
    redact: Callable[[object], object],
    llm: LlmProvider,
    reviewer: LlmProvider,
    clock: Clock,
    extract_limits: ExtractLimits | None = None,
    target: TargetInputs | None = None,
    model_name: str = "unknown",
) -> Mapping[str, Stage]:
    """Create the implementations of every stage the registry marks as implemented.

    Args:
        parser: Markdown parser behind the ``DocumentParser`` port.
        limits: Size limits handed to the ingest stage.
        redact: Redactor applied to every string of stored artifacts.
        llm: Structured LLM provider behind the ``LlmProvider`` port for Model A.
        reviewer: Independent semantic reviewer, wired to Gemini by bootstrap.
        clock: Shared monotonic clock for bounded review calls.
        extract_limits: Optional chunking and retry limits for stage 2.
        target: Test-system inputs of stage 8; ``None`` when the run has no target.
        model_name: Name of the Model A model, recorded when a call produces no answer.

    Returns:
        Stage implementations keyed by stage name.
    """
    ingest = IngestStage(parser, limits, redact)
    extract = ExtractStage(llm, extract_limits or ExtractLimits(), redact, model_name)
    structural_check = StructuralCheckStage(redact)
    semantic_judge = SemanticJudgeStage(llm, reviewer, clock, redact)
    matrix = MatrixStage(redact)
    agent_loop = AgentLoopStage(
        probe=target.probe if target else None,
        openapi=target.openapi if target else {},
        limits=(target.limits if target and target.limits else ProbeLimits()),
    )
    report = ReportStage()
    return {
        ingest.name: ingest,
        extract.name: extract,
        structural_check.name: structural_check,
        semantic_judge.name: semantic_judge,
        matrix.name: matrix,
        agent_loop.name: agent_loop,
        report.name: report,
    }
