"""Coverage summary of stage 3: counts per disposition and reconciliation counters."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.domain.structural_model import CoverageSummary

if TYPE_CHECKING:
    from src.domain.business_model import BlockCoverage

_VALID_DISPOSITIONS = frozenset(
    {"has_rules", "supporting_only", "context_only", "non_security", "unresolved"}
)


def _build_coverage_summary(
    reconciled: list[BlockCoverage],
    auto_structural: int,
    missing_non_structural: int,
    demoted_rejected: int,
) -> CoverageSummary:
    counts = {
        disp: sum(1 for c in reconciled if c.disposition == disp) for disp in _VALID_DISPOSITIONS
    }
    return CoverageSummary(
        total_blocks=len(reconciled),
        has_rules=counts["has_rules"],
        supporting_only=counts["supporting_only"],
        context_only=counts["context_only"],
        non_security_pending=counts["non_security"],
        unresolved=counts["unresolved"],
        auto_filled_structural=auto_structural,
        missing_non_structural=missing_non_structural,
        demoted_all_cards_rejected=demoted_rejected,
    )
