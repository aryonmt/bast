"""Build a whole-document symbol inventory without resolving meaning by name alone."""

from collections.abc import Mapping, Sequence
from typing import Any, Literal, cast

from bast_agent.domain.analysis_intake import AnalysisIntake
from bast_agent.domain.blocks import Block
from bast_agent.domain.symbol_inventory import OperationKind, OperationOccurrence, SymbolOccurrence
from bast_agent.modules.doc_analysis.document_index import DocumentIndex

_SYMBOL_KINDS = frozenset({"entities", "business_roles", "business_fields"})


def build_symbol_inventory(
    intake: AnalysisIntake, model: Mapping[str, Any], blocks: Sequence[Block]
) -> tuple[SymbolOccurrence, ...]:
    """Find named symbol occurrences across the document as retrieval hints only."""
    index = DocumentIndex(blocks)
    symbols = []
    for candidate in intake.candidates:
        if candidate.kind not in _SYMBOL_KINDS:
            continue
        collection = model.get(candidate.kind)
        if not isinstance(collection, list) or not 0 <= candidate.position < len(collection):
            continue
        item = collection[candidate.position]
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        aliases = item.get("aliases", [])
        names = (
            tuple(alias for alias in aliases if isinstance(alias, str))
            if isinstance(aliases, list)
            else ()
        )
        symbols.append(
            SymbolOccurrence(
                candidate_id=candidate.candidate_id,
                kind=cast(
                    "Literal['entities', 'business_roles', 'business_fields']", candidate.kind
                ),
                local_id=candidate.local_id,
                name=item["name"],
                aliases=names,
                source_blocks=candidate.source_blocks,
                occurrences=index.lookup((item["name"], *names)),
            )
        )
    return tuple(symbols)


def _strings(value: object) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return set().union(*(_strings(item) for item in value))
    if isinstance(value, dict):
        return set().union(*(_strings(item) for item in value.values()))
    return set()


def related_sources(
    intake: AnalysisIntake,
    model: Mapping[str, Any],
    symbols: Sequence[SymbolOccurrence],
    blocks: Sequence[Block],
) -> dict[str, tuple[str, ...]]:
    """Find distant source hints for a candidate and its explicitly referenced symbols."""
    order = {block.id: index for index, block in enumerate(blocks)}
    result: dict[str, tuple[str, ...]] = {}
    for candidate in intake.candidates:
        collection = model.get(candidate.kind)
        if not isinstance(collection, list) or not 0 <= candidate.position < len(collection):
            continue
        references = _strings(collection[candidate.position])
        found = {
            block_id
            for symbol in symbols
            if symbol.candidate_id == candidate.candidate_id
            or (symbol.local_id is not None and symbol.local_id in references)
            for block_id in symbol.occurrences
            if block_id in order
        }
        if found:
            result[candidate.candidate_id] = tuple(sorted(found, key=order.__getitem__))
    return result


_OPERATION_KEYS = {
    "verb": "action",
    "actions": "action",
    "states": "state",
    "resource_ref": "resource_ref",
    "actor_roles": "role_ref",
    "actor_refs": "role_ref",
    "entity_ref": "resource_ref",
    "field_refs": "field_ref",
    "applies_to_rule_refs": "rule_ref",
}


def _operation_values(value: object) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, child in value.items():
            kind = _OPERATION_KEYS.get(key)
            if kind is not None:
                values = (
                    [child] if isinstance(child, str) else child if isinstance(child, list) else []
                )
                found.extend((kind, item) for item in values if isinstance(item, str))
            found.extend(_operation_values(child))
    elif isinstance(value, list):
        for item in value:
            found.extend(_operation_values(item))
    return found


def build_operation_inventory(
    intake: AnalysisIntake, model: Mapping[str, Any]
) -> tuple[OperationOccurrence, ...]:
    """Collect explicit actions, states and references without inferring authority."""
    result = []
    for candidate in intake.candidates:
        if candidate.kind != "cards":
            continue
        cards = model.get("cards")
        if not isinstance(cards, list) or not 0 <= candidate.position < len(cards):
            continue
        pairs = dict.fromkeys(_operation_values(cards[candidate.position]))
        for kind, value in pairs:
            result.append(
                OperationOccurrence(
                    candidate_id=candidate.candidate_id,
                    kind=cast("OperationKind", kind),
                    value=value,
                    source_blocks=candidate.source_blocks,
                )
            )
    return tuple(result)
