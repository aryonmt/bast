"""Repair of ids the model glued together in a patch (entity_01 inside a field id)."""

from __future__ import annotations

import re
from typing import Any

from bast_agent.modules.doc_analysis.consolidation import (
    CardLink,
    ConsolidationPatch,
    MergeAction,
)

_GROUPS_FOR_IDS = (
    ("entity", "entity_merges"),
    ("role", "role_merges"),
    ("field", "field_merges"),
    ("card", "card_merges"),
    ("principle", "principle_merges"),
)

_ENTITY_SEGMENT = re.compile(r"_entity_\d+(?=_field_)")


def _known_id(ref: str, known: set[str]) -> str:
    """Return the id the model meant: a field id with its entity segment glued in is repaired."""
    if ref in known:
        return ref
    candidate = _ENTITY_SEGMENT.sub("", ref)
    return candidate if candidate in known else ref


def _repair_ids(patch: ConsolidationPatch, known: set[str]) -> ConsolidationPatch:
    """Rewrite merge and link ids that the model glued to an entity id (entity_01_field_03)."""
    updates: dict[str, Any] = {}
    for _kind, attribute in _GROUPS_FOR_IDS:
        updates[attribute] = [
            MergeAction(
                keep=_known_id(action.keep, known),
                drop=[_known_id(d, known) for d in action.drop],
            )
            for action in getattr(patch, attribute)
        ]
    updates["card_links"] = [
        CardLink(
            card_id=_known_id(link.card_id, known),
            applies_to_rule_refs=[_known_id(r, known) for r in link.applies_to_rule_refs],
        )
        for link in patch.card_links
    ]
    return patch.model_copy(update=updates)
