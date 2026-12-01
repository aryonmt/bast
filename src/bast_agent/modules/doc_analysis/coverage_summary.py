"""Coverage summary of stage 3: counts per disposition and the overall status."""

from __future__ import annotations

from typing import TYPE_CHECKING

from bast_agent.domain.structural_model import CoverageOverallStatus, CoverageSummary

if TYPE_CHECKING:
    from bast_agent.domain.business_model import BlockCoverage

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
    overall: CoverageOverallStatus = (
        "incomplete"
        if counts["unresolved"] > 0
        else (
            "ready_for_semantic_review" if counts["non_security"] > 0 else "complete_structurally"
        )
    )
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
        status=overall,
    )
