"""Deterministic stable identifiers (``rule_key``, ``rule_version``, ``principle_key``).

Logical keys (``R-...`` / ``P-...``) depend only on logical identity (card type, normalized
entity/role/field names, action verbs) so changing a numeric threshold or block numbering keeps
the same key. Semantic versions (``v-...``) hash all semantic fields so changing a threshold
or condition updates the version while renumbering blocks does not.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Any

from bast_agent.kernel.hashing import sha256_hex

_WS_RE = re.compile(r"\s+")
_ARABIC_TO_PERSIAN = str.maketrans(
    {
        "\u064a": "\u06cc",  # Arabic Yeh -> Persian Yeh
        "\u0643": "\u06a9",  # Arabic Kaf -> Persian Kaf
        "\u0629": "\u0647",  # Teh Marbuta -> Heh
        "\u200c": " ",  # ZWNJ -> space for canonical matching
    }
)
_NON_SEMANTIC_CARD_KEYS = frozenset(
    {
        "local_id",
        "source_blocks",
        "source_links",
        "uncertainties",
        "unmapped_terms",
        "review_flags",
        "rule_key",
        "rule_version",
        "origin",
        "validation_status",
        "validation_errors",
        "disabled_reason",
    }
)
_NON_SEMANTIC_PRINCIPLE_KEYS = frozenset(
    {
        "local_id",
        "source_blocks",
        "uncertainties",
        "principle_key",
        "principle_version",
        "validation_status",
        "validation_errors",
    }
)


@dataclass(frozen=True, slots=True)
class NameLookup:
    """Mapping from valid base-list ``local_id`` values to normalized display names."""

    entities: dict[str, str]
    roles: dict[str, str]
    fields: dict[str, str]

    def entity(self, ref: str) -> str:
        """Resolve an entity ``local_id`` to its normalized name."""
        return self.entities.get(ref, normalize_name(ref))

    def role(self, ref: str) -> str:
        """Resolve a role ``local_id`` to its normalized name."""
        return self.roles.get(ref, normalize_name(ref))

    def field(self, ref: str) -> str:
        """Resolve a field ``local_id`` to its normalized name."""
        return self.fields.get(ref, normalize_name(ref))

    def subject(self, ref: str) -> str:
        """Resolve an entity, role, or field ``local_id`` to its normalized name."""
        return self.entities.get(ref) or self.roles.get(ref) or self.field(ref)


def normalize_name(text: str) -> str:
    """Normalize Persian/Arabic/Latin names deterministically for hashing."""
    nfc = unicodedata.normalize("NFC", text).translate(_ARABIC_TO_PERSIAN)
    return _WS_RE.sub(" ", nfc).strip().casefold()


def _canonical_hash(payload: object, prefix: str) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return f"{prefix}-{sha256_hex(encoded)[:12]}"


def _add_action_parts(
    action: object, lookup: NameLookup, entities: set[str], verbs: set[str]
) -> None:
    if not isinstance(action, dict):
        return
    if action.get("resource_ref"):
        entities.add(lookup.entity(str(action["resource_ref"])))
    if action.get("verb"):
        verbs.add(normalize_name(str(action["verb"])))


def _add_target_parts(  # noqa: PLR0917 - every positional argument is needed
    card: dict[str, Any],
    lookup: NameLookup,
    entities: set[str],
    fields: set[str],
    verbs: set[str],
) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    target = card.get("target")
    if isinstance(target, dict):
        extra["target_kind"] = target.get("kind")
        if target.get("resource_ref"):
            entities.add(lookup.entity(str(target["resource_ref"])))
        if target.get("field_ref"):
            fields.add(lookup.field(str(target["field_ref"])))
        _add_action_parts(target.get("business_action"), lookup, entities, verbs)
    if card.get("type") == "workflow_transition":
        extra["from_state"] = normalize_name(str(card.get("from_state", "")))
        extra["to_state"] = normalize_name(str(card.get("to_state", "")))
    if card.get("representation") == "text_only":
        extra["unstructured_summary"] = normalize_name(str(card.get("unstructured_summary", "")))
    return extra


def _collect_card_identity(card: dict[str, Any], lookup: NameLookup) -> dict[str, Any]:
    entities: set[str] = set()
    roles: set[str] = {lookup.role(str(r)) for r in card.get("actor_roles", [])}
    fields: set[str] = set()
    verbs: set[str] = {normalize_name(str(a)) for a in card.get("actions", [])}
    if card.get("resource_ref"):
        entities.add(lookup.entity(str(card["resource_ref"])))
    for action in card.get("business_actions", []):
        _add_action_parts(action, lookup, entities, verbs)
    _add_action_parts(card.get("business_action"), lookup, entities, verbs)
    field_scope = card.get("fields")
    if isinstance(field_scope, dict):
        fields.update(lookup.field(str(f)) for f in field_scope.get("field_refs", []))
    owner_rel = card.get("owner_relation")
    if isinstance(owner_rel, dict) and owner_rel.get("owner_field_ref"):
        fields.add(lookup.field(str(owner_rel["owner_field_ref"])))
    extra = _add_target_parts(card, lookup, entities, fields, verbs)
    return {
        "type": card.get("type"),
        "entities": sorted(entities),
        "roles": sorted(roles),
        "fields": sorted(fields),
        "verbs": sorted(verbs),
        **extra,
    }


def _resolve_string(value: str, lookup: NameLookup, key_hint: str) -> str:
    if key_hint == "resource_ref":
        return lookup.entity(value)
    if key_hint == "actor_roles":
        return lookup.role(value)
    if key_hint in {"field_ref", "field_refs", "owner_field_ref"}:
        return lookup.field(value)
    if key_hint == "subject_ref":
        return lookup.subject(value)
    return normalize_name(value)


def _resolve_refs_in_value(
    value: Any,  # noqa: ANN401 - a JSON value of any shape
    lookup: NameLookup,
    key_hint: str = "",
) -> Any:  # noqa: ANN401 - recursive JSON walk over any shape
    if isinstance(value, dict):
        return {
            k: _resolve_refs_in_value(v, lookup, key_hint=k)
            for k, v in sorted(value.items())
            if k != "applies_to_rule_refs"
        }
    if isinstance(value, list):
        resolved = [_resolve_refs_in_value(item, lookup, key_hint=key_hint) for item in value]
        if key_hint in {"actor_roles", "field_refs", "actions", "states"}:
            return sorted(resolved, key=str)
        return resolved
    if isinstance(value, str):
        return _resolve_string(value, lookup, key_hint)
    return value


def compute_rule_key_base(card: dict[str, Any], lookup: NameLookup) -> str:
    """Compute the base logical ``rule_key`` (``R-<12 hex>``) without collision suffix."""
    return _canonical_hash(_collect_card_identity(card, lookup), "R")


def compute_rule_version(card: dict[str, Any], lookup: NameLookup) -> str:
    """Compute the semantic ``rule_version`` (``v-<12 hex>``) for one card."""
    semantic = {
        k: _resolve_refs_in_value(v, lookup, key_hint=k)
        for k, v in card.items()
        if k not in _NON_SEMANTIC_CARD_KEYS
    }
    return _canonical_hash(semantic, "v")


def compute_principle_key_base(principle: dict[str, Any], lookup: NameLookup) -> str:
    """Compute the base logical ``principle_key`` (``P-<12 hex>``) without collision suffix."""
    statement = principle.get("statement") or {}
    scope = principle.get("scope") or {}
    identity = {
        "kind": normalize_name(str(principle.get("kind", ""))),
        "subject": lookup.subject(str(statement.get("subject_ref", ""))),
        "resource": lookup.entity(str(scope.get("resource_ref", ""))),
        "actors": sorted(lookup.role(str(r)) for r in scope.get("actor_refs", [])),
    }
    return _canonical_hash(identity, "P")


def compute_principle_version(principle: dict[str, Any], lookup: NameLookup) -> str:
    """Compute the semantic ``principle_version`` (``v-<12 hex>``) for one principle."""
    semantic = {
        k: _resolve_refs_in_value(v, lookup, key_hint=k)
        for k, v in principle.items()
        if k not in _NON_SEMANTIC_PRINCIPLE_KEYS
    }
    return _canonical_hash(semantic, "v")


def assign_unique_keys(base_keys: list[str | None]) -> list[str | None]:
    """Disambiguate duplicate base keys in one run with deterministic ``-01``, ``-02`` suffixes."""
    counts = Counter(k for k in base_keys if k is not None)
    seen: Counter[str] = Counter()
    result: list[str | None] = []
    for key in base_keys:
        if key is None:
            result.append(None)
        elif counts[key] > 1:
            seen[key] += 1
            result.append(f"{key}-{seen[key]:02d}")
        else:
            result.append(key)
    return result
