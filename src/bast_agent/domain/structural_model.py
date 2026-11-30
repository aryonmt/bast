"""Pure Pydantic models for stage 3 (``s03_structural_check``) outputs."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ruff: noqa: TC001 - pydantic resolves these field annotations at runtime, so they stay imported
from bast_agent.domain.business_model import (
    BlockCoverage,
    ExtractionMetadata,
    UnresolvedItem,
)

ValidationStatus = Literal["valid", "valid_text_only", "rejected", "disabled_by_override"]
BaseItemStatus = Literal["valid", "rejected"]
CardOrigin = Literal["extracted", "human_override"]
OverrideAction = Literal["replace", "add", "disable"]
CoverageOverallStatus = Literal[
    "incomplete",
    "ready_for_semantic_review",
    "complete_structurally",
]


class _StrictModel(BaseModel):
    """Base model forbidding unexpected fields."""

    model_config = ConfigDict(extra="forbid")


class StructuralError(_StrictModel):
    """Machine-readable structural validation error or warning attached to an item or run."""

    code: str
    message: str
    field: str | None = None


class OverrideOutcome(_StrictModel):
    """Audit outcome for one entry in ``rules_override.json``."""

    index: int
    action: str
    target: str | None = None
    applied: bool
    result_local_id: str | None = None
    result_rule_key: str | None = None
    errors: list[StructuralError] = Field(default_factory=list)


class StructuralValidationSummary(_StrictModel):
    """Aggregate counts and cross-card warnings produced by stage 3."""

    total_entities: int = 0
    valid_entities: int = 0
    rejected_entities: int = 0
    total_roles: int = 0
    valid_roles: int = 0
    rejected_roles: int = 0
    total_fields: int = 0
    valid_fields: int = 0
    rejected_fields: int = 0
    total_cards: int = 0
    valid_cards: int = 0
    valid_text_only_cards: int = 0
    rejected_cards: int = 0
    disabled_cards: int = 0
    total_principles: int = 0
    valid_principles: int = 0
    rejected_principles: int = 0
    warnings: list[StructuralError] = Field(default_factory=list)


class CoverageSummary(_StrictModel):
    """Block-level coverage metrics and readiness state for downstream stages."""

    total_blocks: int
    has_rules: int = 0
    supporting_only: int = 0
    context_only: int = 0
    non_security_pending: int = 0
    unresolved: int = 0
    auto_filled_structural: int = 0
    missing_non_structural: int = 0
    demoted_all_cards_rejected: int = 0
    status: CoverageOverallStatus


class ValidatedBusinessModel(_StrictModel):
    """Validated ``model.json`` produced by stage 3."""

    schema_version: str = "1.1"
    run_id: str
    document_hash: str
    entities: list[dict[str, Any]] = Field(default_factory=list)
    business_roles: list[dict[str, Any]] = Field(default_factory=list)
    business_fields: list[dict[str, Any]] = Field(default_factory=list)
    cards: list[dict[str, Any]] = Field(default_factory=list)
    explicit_principles: list[dict[str, Any]] = Field(default_factory=list)
    block_coverage: list[BlockCoverage] = Field(default_factory=list)
    unresolved_items: list[UnresolvedItem] = Field(default_factory=list)
    extraction_metadata: ExtractionMetadata
    structural_validation: StructuralValidationSummary
    coverage_summary: CoverageSummary
    override_results: list[OverrideOutcome] = Field(default_factory=list)
