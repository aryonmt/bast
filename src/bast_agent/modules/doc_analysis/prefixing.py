"""Namespace the ``local_id`` values and references of one section with its batch id (pass 2 input).

Each section is extracted with its own ids. Before consolidation every id and every internal
reference gets the section prefix, so ids of different sections cannot collide.
"""

from __future__ import annotations

from bast_agent.domain.business_model import (
    BusinessField,
    BusinessRole,
    Entity,
    ExplicitPrinciple,
    PrincipleScope,
    PrincipleStatement,
    SectionExtractionPayload,
)
from bast_agent.domain.cards import (
    BusinessAction,
    ConditionGroup,
    ConditionItem,
    DataScopePermissionCard,
    FieldScope,
    NumericLimitCard,
    NumericTarget,
    OperationConstraintCard,
    OwnerRelation,
    OwnerRelationCondition,
    OwnershipCard,
    RoleInCondition,
    RolePermissionCard,
    RuleCard,
    StateInCondition,
    WorkflowTransitionCard,
)


def _pfx(prefix: str, ref: str) -> str:
    return f"{prefix}_{ref}"


def _prefix_action(prefix: str, action: BusinessAction) -> BusinessAction:
    return action.model_copy(update={"resource_ref": _pfx(prefix, action.resource_ref)})


def _prefix_conditions(prefix: str, group: ConditionGroup) -> ConditionGroup:
    items: list[ConditionItem] = []
    for item in group.items:
        if isinstance(item, (StateInCondition, OwnerRelationCondition)):
            items.append(item.model_copy(update={"resource_ref": _pfx(prefix, item.resource_ref)}))
        elif isinstance(item, RoleInCondition):
            items.append(
                item.model_copy(update={"actor_roles": [_pfx(prefix, r) for r in item.actor_roles]})
            )
    return ConditionGroup(items=items)


def _prefix_card(prefix: str, card: RuleCard) -> RuleCard:
    new_id = _pfx(prefix, card.local_id)
    if isinstance(card, RolePermissionCard):
        return card.model_copy(
            update={
                "local_id": new_id,
                "actor_roles": [_pfx(prefix, r) for r in card.actor_roles],
                "business_actions": [_prefix_action(prefix, a) for a in card.business_actions],
                "conditions": _prefix_conditions(prefix, card.conditions),
            }
        )
    if isinstance(card, DataScopePermissionCard):
        return card.model_copy(
            update={
                "local_id": new_id,
                "actor_roles": [_pfx(prefix, r) for r in card.actor_roles],
                "resource_ref": _pfx(prefix, card.resource_ref),
                "fields": FieldScope(
                    mode=card.fields.mode,
                    field_refs=[_pfx(prefix, f) for f in card.fields.field_refs],
                ),
            }
        )
    if isinstance(card, OwnershipCard):
        owner_field = (
            _pfx(prefix, card.owner_relation.owner_field_ref)
            if card.owner_relation.owner_field_ref is not None
            else None
        )
        return card.model_copy(
            update={
                "local_id": new_id,
                "resource_ref": _pfx(prefix, card.resource_ref),
                "owner_relation": OwnerRelation(
                    owner_field_ref=owner_field,
                    owner_kind=card.owner_relation.owner_kind,
                ),
            }
        )
    if isinstance(card, WorkflowTransitionCard):
        return card.model_copy(
            update={
                "local_id": new_id,
                "resource_ref": _pfx(prefix, card.resource_ref),
                "business_action": _prefix_action(prefix, card.business_action),
                "actor_roles": [_pfx(prefix, r) for r in card.actor_roles],
                "conditions": _prefix_conditions(prefix, card.conditions),
            }
        )
    if isinstance(card, OperationConstraintCard):
        action = _prefix_action(prefix, card.business_action) if card.business_action else None
        return card.model_copy(
            update={
                "local_id": new_id,
                "business_action": action,
                "conditions": _prefix_conditions(prefix, card.conditions),
                "applies_to_rule_refs": [_pfx(prefix, r) for r in card.applies_to_rule_refs],
            }
        )
    if isinstance(card, NumericLimitCard):
        target = card.target
        new_target = NumericTarget(
            kind=target.kind,
            resource_ref=_pfx(prefix, target.resource_ref),
            field_ref=_pfx(prefix, target.field_ref) if target.field_ref else None,
            business_action=(
                _prefix_action(prefix, target.business_action) if target.business_action else None
            ),
        )
        return card.model_copy(
            update={
                "local_id": new_id,
                "target": new_target,
                "applies_to_rule_refs": [_pfx(prefix, r) for r in card.applies_to_rule_refs],
            }
        )
    return card.model_copy(
        update={
            "local_id": new_id,
            "business_action": _prefix_action(prefix, card.business_action),
        }
    )


def prefix_section_payload(
    payload: SectionExtractionPayload,
    prefix: str,
) -> SectionExtractionPayload:
    """Namespace every ``local_id`` and internal reference with ``prefix`` before Pass 2."""
    entities = [
        Entity(
            local_id=_pfx(prefix, e.local_id),
            name=e.name,
            aliases=list(e.aliases),
            description=e.description,
            source_blocks=list(e.source_blocks),
        )
        for e in payload.entities
    ]
    roles = [
        BusinessRole(
            local_id=_pfx(prefix, r.local_id),
            name=r.name,
            aliases=list(r.aliases),
            description=r.description,
            source_blocks=list(r.source_blocks),
        )
        for r in payload.business_roles
    ]
    fields = [
        BusinessField(
            local_id=_pfx(prefix, f.local_id),
            entity_ref=_pfx(prefix, f.entity_ref),
            name=f.name,
            aliases=list(f.aliases),
            description=f.description,
            source_blocks=list(f.source_blocks),
        )
        for f in payload.business_fields
    ]
    cards = [_prefix_card(prefix, c) for c in payload.cards]
    principles = [
        ExplicitPrinciple(
            local_id=_pfx(prefix, p.local_id),
            kind=p.kind,
            statement=PrincipleStatement(
                subject_ref=_pfx(prefix, p.statement.subject_ref),
                invariant=p.statement.invariant,
            ),
            scope=PrincipleScope(
                resource_ref=_pfx(prefix, p.scope.resource_ref),
                actor_refs=[_pfx(prefix, r) for r in p.scope.actor_refs],
            ),
            source_blocks=list(p.source_blocks),
            uncertainties=list(p.uncertainties),
        )
        for p in payload.explicit_principles
    ]
    coverage = [
        cov.model_copy(
            update={
                "rule_refs": [_pfx(prefix, r) for r in cov.rule_refs],
                "principle_refs": [_pfx(prefix, p) for p in cov.principle_refs],
            }
        )
        for cov in payload.block_coverage
    ]
    return SectionExtractionPayload(
        entities=entities,
        business_roles=roles,
        business_fields=fields,
        cards=cards,
        explicit_principles=principles,
        block_coverage=coverage,
        unresolved_items=list(payload.unresolved_items),
    )
