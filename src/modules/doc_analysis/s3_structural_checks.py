"""Base-list, card-set, and explicit-principle validation for stage 3."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.modules.doc_analysis.s3_stable_ids import (
    NameLookup,
    assign_unique_keys,
    compute_principle_key_base,
    compute_principle_version,
    compute_rule_key_base,
    compute_rule_version,
    normalize_name,
)
from src.modules.doc_analysis.s3_structural_card_checks import validate_single_card
from src.modules.doc_analysis.s3_structural_card_common import (
    ValidRefIndex,
    check_value_shapes,
    make_error,
)

if TYPE_CHECKING:
    from src.domain.structural_model import (
        StructuralError,
    )

_ID_PATTERNS: dict[str, re.Pattern[str]] = {
    "entity": re.compile(r"^(?:[a-z0-9_]+_)?entity_\d+$"),
    "role": re.compile(r"^(?:[a-z0-9_]+_)?role_\d+$"),
    "field": re.compile(r"^(?:[a-z0-9_]+_)?field_\d+$"),
}
_STAGE3_CARD_META = frozenset(
    {
        "rule_key",
        "rule_version",
        "origin",
        "validation_status",
        "validation_errors",
        "disabled_reason",
    }
)
_STAGE3_BASE_META = frozenset({"validation_status", "validation_errors"})
_STAGE3_PRINCIPLE_META = frozenset(
    {"principle_key", "principle_version", "validation_status", "validation_errors"}
)


@dataclass(frozen=True, slots=True)
class StructuralCheckOutput:
    """Validated copies of base lists, cards, principles and lookup tables."""

    entities: list[dict[str, Any]]
    business_roles: list[dict[str, Any]]
    business_fields: list[dict[str, Any]]
    cards: list[dict[str, Any]]
    explicit_principles: list[dict[str, Any]]
    ref_index: ValidRefIndex
    name_lookup: NameLookup


def _strip_meta(item: dict[str, Any], keys: frozenset[str]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k not in keys}


def _check_one_base_item(  # noqa: PLR0917 - every positional argument is needed
    item: dict[str, Any],
    kind: str,
    seen: set[str],
    allowed_blocks: set[str],
    valid_entities: set[str] | None,
) -> list[StructuralError]:
    errs: list[StructuralError] = []
    lid = item.get("local_id")
    if not isinstance(lid, str) or not _ID_PATTERNS[kind].fullmatch(lid):
        errs.append(make_error("INVALID_LOCAL_ID", f"Invalid {kind} local_id: {lid!r}", "local_id"))
    elif lid in seen:
        errs.append(make_error("DUPLICATE_LOCAL_ID", f"Duplicate {kind} local_id: {lid}"))
    else:
        seen.add(lid)
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        errs.append(make_error("MISSING_NAME", f"{kind} name must be non-empty", "name"))
    blocks = item.get("source_blocks")
    if not isinstance(blocks, list) or not blocks:
        errs.append(make_error("MISSING_SOURCE_BLOCKS", f"{kind} source_blocks required"))
    else:
        bad = [b for b in blocks if not isinstance(b, str) or b not in allowed_blocks]
        if bad:
            errs.append(make_error("UNKNOWN_BLOCK_ID", f"Unknown block_ids: {bad}"))
    if valid_entities is not None:
        eref = item.get("entity_ref")
        if not isinstance(eref, str) or eref not in valid_entities:
            errs.append(make_error("BROKEN_REFERENCE", f"Unknown/rejected entity_ref: {eref!r}"))
    return errs


def _validate_base_list(
    raw_items: list[dict[str, Any]],
    kind: str,
    allowed_blocks: set[str],
    valid_entities: set[str] | None = None,
) -> tuple[list[dict[str, Any]], set[str], dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    valid_ids: set[str] = set()
    names: dict[str, str] = {}
    for raw in raw_items:
        item = _strip_meta(raw, _STAGE3_BASE_META)
        errs = _check_one_base_item(item, kind, seen, allowed_blocks, valid_entities)
        status = "rejected" if errs else "valid"
        lid, name = item.get("local_id"), item.get("name")
        if status == "valid" and isinstance(lid, str) and isinstance(name, str):
            valid_ids.add(lid)
            names[lid] = normalize_name(name)
        out.append(
            {
                **item,
                "validation_status": status,
                "validation_errors": [e.model_dump(mode="json") for e in errs],
            }
        )
    return out, valid_ids, names


def _check_principle_scope_and_blocks(
    item: dict[str, Any], idx: ValidRefIndex
) -> list[StructuralError]:
    errs: list[StructuralError] = []
    scope = item.get("scope")
    if not isinstance(scope, dict) or scope.get("resource_ref") not in idx.entities:
        errs.append(make_error("BROKEN_REFERENCE", "Unknown principle scope.resource_ref"))
    else:
        bad_actors = [r for r in scope.get("actor_refs", []) if r not in idx.roles]
        if bad_actors:
            errs.append(make_error("BROKEN_REFERENCE", f"Unknown scope.actor_refs: {bad_actors}"))
    blocks = item.get("source_blocks")
    if not isinstance(blocks, list) or not blocks:
        errs.append(make_error("MISSING_SOURCE_BLOCKS", "source_blocks must be non-empty"))
    else:
        bad = [b for b in blocks if not isinstance(b, str) or b not in idx.blocks]
        if bad:
            errs.append(make_error("UNKNOWN_BLOCK_ID", f"Unknown block_ids: {bad}"))
    return errs


def _check_one_principle(
    item: dict[str, Any], idx: ValidRefIndex, seen: set[str], card_ids: set[str]
) -> list[StructuralError]:
    errs: list[StructuralError] = []
    pid = item.get("local_id")
    if not isinstance(pid, str) or not pid.strip():
        errs.append(make_error("INVALID_LOCAL_ID", "Principle local_id must be non-empty"))
    elif pid in seen or pid in card_ids:
        errs.append(make_error("DUPLICATE_LOCAL_ID", f"Principle local_id collision: {pid}"))
    else:
        seen.add(pid)
    if not isinstance(item.get("kind"), str) or not str(item["kind"]).strip():
        errs.append(make_error("MISSING_KIND", "Principle kind must be non-empty", "kind"))
    valid_subjects = idx.entities | idx.roles | set(idx.field_entity)
    stmt = item.get("statement")
    if not isinstance(stmt, dict) or not str(stmt.get("invariant", "")).strip():
        errs.append(make_error("MISSING_INVARIANT", "statement.invariant must be non-empty"))
    elif stmt.get("subject_ref") not in valid_subjects:
        sref = stmt.get("subject_ref")
        errs.append(make_error("BROKEN_REFERENCE", f"Unknown subject_ref: {sref!r}"))
    errs.extend(_check_principle_scope_and_blocks(item, idx))
    return errs


def _validate_principles(
    raw_principles: list[dict[str, Any]],
    idx: ValidRefIndex,
    card_ids: set[str],
    lookup: NameLookup,
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    validated: list[dict[str, Any]] = []
    base_keys: list[str | None] = []
    for raw in raw_principles:
        item = _strip_meta(raw, _STAGE3_PRINCIPLE_META)
        errs = check_value_shapes(item)
        if not errs:
            errs = _check_one_principle(item, idx, seen, card_ids)
        status = "rejected" if errs else "valid"
        base_keys.append(compute_principle_key_base(item, lookup) if status == "valid" else None)
        version = compute_principle_version(item, lookup) if status == "valid" else None
        validated.append(
            {
                **item,
                "principle_key": None,
                "principle_version": version,
                "validation_status": status,
                "validation_errors": [e.model_dump(mode="json") for e in errs],
            }
        )
    for record, pkey in zip(validated, assign_unique_keys(base_keys), strict=True):
        record["principle_key"] = pkey
    return validated


def assign_card_stable_ids(cards: list[dict[str, Any]], lookup: NameLookup) -> None:
    """Assign deterministic ``rule_key`` and ``rule_version`` to non-rejected cards in place."""
    base_keys: list[str | None] = []
    for card in cards:
        # A disabled rule keeps no key or version: it must not claim an active rule's identity.
        if card.get("validation_status") in {"valid", "valid_text_only"}:
            base_keys.append(compute_rule_key_base(card, lookup))
            card["rule_version"] = compute_rule_version(card, lookup)
        else:
            base_keys.append(None)
            card["rule_version"] = None
    for card, rkey in zip(cards, assign_unique_keys(base_keys), strict=True):
        card["rule_key"] = rkey


def run_structural_checks(
    raw_model: dict[str, Any], allowed_blocks: set[str]
) -> StructuralCheckOutput:
    """Run all stage 3 base-list, card, and principle validations on raw stage 2 model data."""
    entities, valid_entities, ent_names = _validate_base_list(
        list(raw_model.get("entities", [])), "entity", allowed_blocks
    )
    roles, valid_roles, role_names = _validate_base_list(
        list(raw_model.get("business_roles", [])), "role", allowed_blocks
    )
    fields, _vf, field_names = _validate_base_list(
        list(raw_model.get("business_fields", [])), "field", allowed_blocks, valid_entities
    )
    field_entity = {
        str(f["local_id"]): str(f["entity_ref"])
        for f in fields
        if f["validation_status"] == "valid"
    }
    raw_cards = [_strip_meta(c, _STAGE3_CARD_META) for c in raw_model.get("cards", [])]
    lookup = NameLookup(entities=ent_names, roles=role_names, fields=field_names)
    card_types = {
        str(c["local_id"]): str(c.get("type", ""))
        for c in raw_cards
        if isinstance(c.get("local_id"), str)
    }
    while True:
        idx = ValidRefIndex(allowed_blocks, valid_entities, valid_roles, field_entity, card_types)
        seen_cards: set[str] = set()
        validated_cards: list[dict[str, Any]] = []
        for card in raw_cards:
            lid = card.get("local_id")
            is_dup = isinstance(lid, str) and lid in seen_cards
            if isinstance(lid, str) and lid.strip():
                seen_cards.add(lid)
            status, errs = validate_single_card(card, idx, is_duplicate_id=is_dup)
            validated_cards.append(
                {
                    **card,
                    "rule_key": None,
                    "rule_version": None,
                    "origin": "extracted",
                    "validation_status": status,
                    "validation_errors": [e.model_dump(mode="json") for e in errs],
                }
            )
        next_types = {
            str(c["local_id"]): str(c.get("type", ""))
            for c in validated_cards
            if isinstance(c.get("local_id"), str) and c["validation_status"] == "valid"
        }
        if next_types == card_types:
            break
        card_types = next_types
    assign_card_stable_ids(validated_cards, lookup)
    principles = _validate_principles(
        list(raw_model.get("explicit_principles", [])), idx, seen_cards, lookup
    )
    return StructuralCheckOutput(entities, roles, fields, validated_cards, principles, idx, lookup)
