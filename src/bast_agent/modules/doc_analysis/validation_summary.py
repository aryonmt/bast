"""Aggregate counts of the structural validation (stage 3)."""

from __future__ import annotations

from typing import Any

from bast_agent.domain.structural_model import StructuralError, StructuralValidationSummary


def _count_status(items: list[dict[str, Any]], status: str) -> int:
    return sum(1 for item in items if item.get("validation_status") == status)


def build_validation_summary(  # noqa: PLR0917 - every positional argument is needed
    entities: list[dict[str, Any]],
    roles: list[dict[str, Any]],
    fields: list[dict[str, Any]],
    cards: list[dict[str, Any]],
    principles: list[dict[str, Any]],
    warnings: list[StructuralError],
) -> StructuralValidationSummary:
    """Compute aggregate structural validation counts across all lists."""
    return StructuralValidationSummary(
        total_entities=len(entities),
        valid_entities=_count_status(entities, "valid"),
        rejected_entities=_count_status(entities, "rejected"),
        total_roles=len(roles),
        valid_roles=_count_status(roles, "valid"),
        rejected_roles=_count_status(roles, "rejected"),
        total_fields=len(fields),
        valid_fields=_count_status(fields, "valid"),
        rejected_fields=_count_status(fields, "rejected"),
        total_cards=len(cards),
        valid_cards=_count_status(cards, "valid"),
        valid_text_only_cards=_count_status(cards, "valid_text_only"),
        rejected_cards=_count_status(cards, "rejected"),
        disabled_cards=_count_status(cards, "disabled_by_override"),
        total_principles=len(principles),
        valid_principles=_count_status(principles, "valid"),
        rejected_principles=_count_status(principles, "rejected"),
        warnings=warnings,
    )
