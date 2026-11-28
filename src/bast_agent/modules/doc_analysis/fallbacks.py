"""Degraded outputs of stage 2 when a model call fails (never a PASS, always a visible gap)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bast_agent.domain.business_model import (
    BlockCoverage,
    SectionExtractionPayload,
    UnresolvedItem,
)

if TYPE_CHECKING:
    from bast_agent.domain.blocks import Block
    from bast_agent.modules.doc_analysis.chunking import ExtractionBatch

EXTRACTION_FAILED_TEXT = "استخراج این بخش با خطای مدل یا Schema مواجه شد."
CONSOLIDATION_FAILED_TEXT = (
    "گذر دوم (یکپارچه‌سازی معنایی) ناموفق بود؛ خروجی با شناسه‌های دارای پیشوند نگه داشته شد."
)


def failed_batch_payload(batch: ExtractionBatch) -> SectionExtractionPayload:
    """Return the payload of a batch whose model call failed: every content block is unresolved.

    Args:
        batch: The Pass 1 batch that produced no usable output.

    Returns:
        A payload with coverage entries and one unresolved item for the batch.
    """
    coverage = [
        BlockCoverage(
            block_id=block.id,
            disposition="context_only" if block.structural else "unresolved",
            reason_code=None if block.structural else "EXTRACTION_FAILED",
            reason=None if block.structural else EXTRACTION_FAILED_TEXT,
            semantic_review="not_required",
        )
        for block in batch.blocks
    ]
    unresolved = [
        UnresolvedItem(
            block_ids=list(batch.block_ids),
            section_id=batch.batch_id,
            reason_code="EXTRACTION_FAILED",
            reason="فراخوانی مدل برای این بخش ناموفق بود.",
        )
    ]
    return SectionExtractionPayload(block_coverage=coverage, unresolved_items=unresolved)


def merge_prefixed_fallback(
    prefixed_sections: list[tuple[str, SectionExtractionPayload]],
    all_blocks: list[Block],
) -> SectionExtractionPayload:
    """Concatenate the prefixed Pass 1 outputs when Pass 2 fails, and flag the gap.

    Args:
        prefixed_sections: ``(batch_id, payload)`` pairs of the first pass.
        all_blocks: Every block of the document, for the consolidation-failure item.

    Returns:
        The concatenated payload with one unresolved item for the failed consolidation.
    """
    sections = [payload for _, payload in prefixed_sections]
    return SectionExtractionPayload(
        entities=[e for s in sections for e in s.entities],
        business_roles=[r for s in sections for r in s.business_roles],
        business_fields=[f for s in sections for f in s.business_fields],
        cards=[c for s in sections for c in s.cards],
        explicit_principles=[p for s in sections for p in s.explicit_principles],
        block_coverage=[cov for s in sections for cov in s.block_coverage],
        unresolved_items=[u for s in sections for u in s.unresolved_items]
        + [
            UnresolvedItem(
                block_ids=[b.id for b in all_blocks],
                section_id="consolidation",
                reason_code="EXTRACTION_FAILED",
                reason=CONSOLIDATION_FAILED_TEXT,
            )
        ],
    )
