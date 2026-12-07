"""Domain contracts for stage 9 (``s09_adjudicator``) findings and gate verdicts."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FindingVerdict = Literal[
    "confirmed",
    "suspected",
    "not_reproduced",
    "false_positive",
    "inconclusive",
    "not_tested",
]
GateVerdict = Literal["PASS", "FAIL", "INCONCLUSIVE", "not_assessed"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AdjudicatedFinding(_Frozen):
    """Deterministic adjudication outcome for one security scenario."""

    scenario_id: str = Field(min_length=1)
    category: str = ""
    sub_check: str = ""
    title: str = ""
    severity: str = "medium"
    priority: str = "P2"
    verdict: FindingVerdict
    reason: str = ""
    actor_account: str | None = None
    victim_account: str | None = None
    http_method: str = ""
    http_path: str = ""
    http_status: int | None = None
    evidence_summary: str = ""
    remediation: str = ""
    claim_refs: tuple[str, ...] = ()
    block_ids: tuple[str, ...] = ()


class AdjudicationSummary(_Frozen):
    """Counts of adjudicated findings across all outcome buckets."""

    total_scenarios: int = 0
    executed: int = 0
    confirmed: int = 0
    suspected: int = 0
    not_reproduced: int = 0
    false_positive: int = 0
    inconclusive: int = 0
    not_tested: int = 0


class FindingsArtifact(_Frozen):
    """Top-level ``findings.json`` artifact written by stage 9."""

    schema_version: str = "1.0"
    run_id: str = Field(min_length=1)
    verdict: GateVerdict = "not_assessed"
    summary: AdjudicationSummary = Field(default_factory=AdjudicationSummary)
    findings: tuple[AdjudicatedFinding, ...] = ()
    warnings: tuple[str, ...] = ()
