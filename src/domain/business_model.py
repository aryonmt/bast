"""Pure Pydantic models for stage 2 outputs (``model.json`` and ``model.raw.json``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.cards import NumericLimitCard, RuleCard

Disposition = Literal[
    "has_rules",
    "supporting_only",
    "context_only",
    "non_security",
    "unresolved",
]
SemanticReviewStatus = Literal[
    "not_required",
    "pending",
    "non_security_supported",
    "security_relevant",
    "uncertain",
]
ReasonCode = Literal[
    "OUT_OF_SCOPE_UI",
    "OUT_OF_SCOPE_INFRA",
    "GENERAL_OVERVIEW",
    "GLOSSARY_OR_EXAMPLE",
    "AMBIGUOUS_MEANING",
    "EXTRACTION_FAILED",
    "INSUFFICIENT_CONTEXT",
    "MISSING_FROM_EXTRACTION",
    "ALL_CARDS_REJECTED",
]


MAX_REASON_CHARS = 300


class _StrictModel(BaseModel):
    """Base model forbidding unexpected fields."""

    model_config = ConfigDict(extra="forbid")


class Entity(_StrictModel):
    """One business entity extracted from the document."""

    local_id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str
    source_blocks: list[str] = Field(default_factory=list)


class BusinessRole(_StrictModel):
    """One business role extracted from the document (independent of test accounts)."""

    local_id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str
    source_blocks: list[str] = Field(default_factory=list)


class BusinessField(_StrictModel):
    """One semantic business field attached to a business entity."""

    local_id: str
    entity_ref: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str
    source_blocks: list[str] = Field(min_length=1)


class PrincipleStatement(_StrictModel):
    """Core invariant statement of an explicit principle."""

    subject_ref: str
    invariant: str


class PrincipleScope(_StrictModel):
    """Entity and role scope of an explicit principle."""

    resource_ref: str
    actor_refs: list[str] = Field(default_factory=list)


class ExplicitPrinciple(_StrictModel):
    """Document-stated general principle or prohibition (kept separate from cards)."""

    local_id: str
    kind: str
    statement: PrincipleStatement
    scope: PrincipleScope
    source_blocks: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class BlockCoverage(_StrictModel):
    """Coverage status for one stage 1 block."""

    block_id: str
    disposition: Disposition
    rule_refs: list[str] = Field(default_factory=list)
    principle_refs: list[str] = Field(default_factory=list)
    reason_code: ReasonCode | None = None
    reason: str | None = Field(default=None, max_length=MAX_REASON_CHARS)
    semantic_review: SemanticReviewStatus = "not_required"

    @model_validator(mode="after")
    def _validate_disposition_fields(self) -> BlockCoverage:
        needs_reason = self.disposition in {"non_security", "unresolved"}
        if needs_reason and (self.reason_code is None or not self.reason):
            msg = f"disposition={self.disposition} requires reason_code and reason"
            raise ValueError(msg)
        return self


class UnresolvedItem(_StrictModel):
    """Item whose extraction or interpretation could not be completed reliably."""

    block_ids: list[str] = Field(default_factory=list)
    section_id: str | None = None
    reason_code: ReasonCode
    reason: str = Field(max_length=MAX_REASON_CHARS)


class ExtractionMetadata(_StrictModel):
    """Model and prompt metadata required to audit and reproduce stage 2 calls."""

    model: str
    model_version: str
    prompt_hash: str
    temperature: float = 0.0
    prompt_version: str = "1.0"
    reason_codes_version: str = "1.0"


class SectionExtractionPayload(_StrictModel):
    """Structured LLM response schema for both Pass 1 (section) and Pass 2 (consolidation)."""

    entities: list[Entity] = Field(default_factory=list)
    business_roles: list[BusinessRole] = Field(default_factory=list)
    business_fields: list[BusinessField] = Field(default_factory=list)
    cards: list[RuleCard] = Field(default_factory=list)
    explicit_principles: list[ExplicitPrinciple] = Field(default_factory=list)
    block_coverage: list[BlockCoverage] = Field(default_factory=list)
    unresolved_items: list[UnresolvedItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_payload_invariants(self) -> SectionExtractionPayload:
        linked_blocks = {b for card in self.cards for b in card.source_blocks} | {
            b for principle in self.explicit_principles for b in principle.source_blocks
        }
        orphan_supporting = [
            cov.block_id
            for cov in self.block_coverage
            if cov.disposition == "supporting_only" and cov.block_id not in linked_blocks
        ]
        # A supporting block that no card or principle cites has nothing to support: it is
        # context. Demoting it keeps the rest of the answer instead of rejecting the whole section.
        # A note is recorded only when the block may carry a rule; plain context needs none.
        for cov in self.block_coverage:
            if cov.block_id in orphan_supporting:
                cov.disposition = "context_only"
                cov.rule_refs = []
                if cov.semantic_review in {"security_relevant", "uncertain"}:
                    cov.semantic_review = "pending"  # stage 4 must still judge this
                    self.unresolved_items.append(
                        UnresolvedItem(
                            block_ids=[cov.block_id],
                            section_id=None,
                            reason_code="INSUFFICIENT_CONTEXT",
                            reason=(
                                "بند پشتیبان است ولی هیچ قاعده‌ای به آن ارجاع نداده؛ "
                                "به‌عنوان زمینه نگه داشته شد."
                            ),
                        )
                    )

        limit_ids = {c.local_id for c in self.cards if isinstance(c, NumericLimitCard)}
        for card in self.cards:
            if isinstance(card, NumericLimitCard):
                bad = [ref for ref in card.applies_to_rule_refs if ref in limit_ids]
                if bad:
                    msg = (
                        f"numeric_limit {card.local_id} applies_to_rule_refs must not reference "
                        f"another numeric_limit: {bad}"
                    )
                    raise ValueError(msg)
        return self


class BusinessModel(_StrictModel):
    """Content of ``model.json`` produced by stage 2."""

    schema_version: str = "1.0"
    run_id: str
    document_hash: str
    entities: list[Entity] = Field(default_factory=list)
    business_roles: list[BusinessRole] = Field(default_factory=list)
    business_fields: list[BusinessField] = Field(default_factory=list)
    cards: list[RuleCard] = Field(default_factory=list)
    explicit_principles: list[ExplicitPrinciple] = Field(default_factory=list)
    block_coverage: list[BlockCoverage] = Field(default_factory=list)
    unresolved_items: list[UnresolvedItem] = Field(default_factory=list)
    extraction_metadata: ExtractionMetadata


class RawCallRecord(_StrictModel):
    """Audit record for one LLM call stored inside ``model.raw.json``."""

    pass_name: Literal["pass1_section", "pass2_consolidation"]
    batch_id: str
    block_ids: list[str]
    oversized_chunk_counts: dict[str, int] = Field(default_factory=dict)
    prompt_hash: str
    temperature: float
    model: str | None = None
    model_version: str | None = None
    attempts: int = 1
    duration_ms: int = 0
    outcome: Literal["ok", "invalid_output", "unavailable"]
    raw_output: str | None = None
    validation_errors: list[str] = Field(default_factory=list)


class ExtractionRawLog(_StrictModel):
    """Content of ``model.raw.json``: full call audit log for reproducibility."""

    schema_version: str = "1.0"
    run_id: str
    document_hash: str
    calls: list[RawCallRecord] = Field(default_factory=list)
