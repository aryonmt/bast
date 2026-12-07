"""Default stage wiring: which implementation backs each implemented registry entry."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from src.domain.system_map import AccountRef, SystemMapHints
from src.modules.agent_loop import AgentLoopStage, ExecutionConfig, ProbeLimits
from src.modules.doc_analysis.s05_matrix import MatrixStage
from src.modules.doc_analysis.s1_ingest import IngestLimits, IngestStage
from src.modules.doc_analysis.s2_extract import ExtractStage
from src.modules.doc_analysis.s2_extract_limits import ExtractLimits
from src.modules.doc_analysis.s3_structural_check import StructuralCheckStage
from src.modules.doc_analysis.s4_semantic_judge import SemanticJudgeStage
from src.modules.report import ReportStage
from src.modules.result_analysis.s09_adjudicator import AdjudicatorStage
from src.modules.scenario_gen.s06_system_map import SystemMapStage
from src.modules.scenario_gen.s07_objectives import ObjectivesStage
from src.modules.stage import Stage
from src.ports.clock import Clock
from src.ports.llm_provider import LlmProvider
from src.ports.s08_http_client import TargetHttpClient
from src.ports.s1_document_parser import DocumentParser
from src.ports.target_probe import TargetProbe


@dataclass(frozen=True, slots=True)
class TargetInputs:
    """What target-aware stages (6 and 8) need from a run that has a test system.

    Attributes:
        probe: Read-only probe of the test system.
        openapi: The run's OpenAPI document (parsed by stage 6 and probed by stage 8).
        limits: Request budget of stage 8.
        accounts: Optional test account references (role, username, password env var).
        hints: Optional manual mapping overrides for stage 6.
    """

    probe: TargetProbe
    openapi: Mapping[str, Any]
    limits: ProbeLimits | None = None
    accounts: tuple[AccountRef, ...] = ()
    hints: SystemMapHints | None = None
    http_client: TargetHttpClient | None = None
    secret_lookup: Callable[[str], str | None] | None = None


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
        target: Test-system inputs of stages 6 and 8; ``None`` when the run has no target.
        model_name: Name of the Model A model, recorded when a call produces no answer.

    Returns:
        Stage implementations keyed by stage name.
    """
    ingest = IngestStage(parser, limits, redact)
    extract = ExtractStage(llm, extract_limits or ExtractLimits(), redact, model_name)
    structural_check = StructuralCheckStage(redact)
    semantic_judge = SemanticJudgeStage(llm, reviewer, clock, redact)
    matrix = MatrixStage(redact)
    system_map = SystemMapStage(
        llm=llm,
        redact=redact,
        openapi=target.openapi if target else None,
        accounts=target.accounts if target else (),
        hints=target.hints if target else None,
        require_openapi=False,
    )
    objectives = ObjectivesStage(llm=llm, redact=redact)
    exec_cfg = (
        ExecutionConfig(
            http_client=target.http_client,
            accounts=target.accounts,
            secret_lookup=target.secret_lookup,
            redact=redact,
            llm=llm,
        )
        if target is not None and target.http_client is not None
        else None
    )
    agent_loop = AgentLoopStage(
        probe=target.probe if target else None,
        openapi=target.openapi if target else {},
        limits=(target.limits if target and target.limits else ProbeLimits()),
        execution=exec_cfg,
    )
    adjudicator = AdjudicatorStage(redact=redact, llm=reviewer)
    report = ReportStage(redact=redact)
    return {
        ingest.name: ingest,
        extract.name: extract,
        structural_check.name: structural_check,
        semantic_judge.name: semantic_judge,
        matrix.name: matrix,
        system_map.name: system_map,
        objectives.name: objectives,
        agent_loop.name: agent_loop,
        adjudicator.name: adjudicator,
        report.name: report,
    }
