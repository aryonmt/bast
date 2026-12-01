"""Card links of pass 2: a separate small call that ties each numeric limit to its rules.

The main consolidation patch left these links out, so they get their own call. The call sees
only the limits and the allow-side rules, with the entity each one operates on, so it can match
the same entity and the same operation.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from bast_agent.modules.doc_analysis.consolidation import ConsolidationPatch
from bast_agent.modules.doc_analysis.prompts import compute_prompt_hash
from bast_agent.modules.doc_analysis.stage_state import CallPlan

if TYPE_CHECKING:
    from bast_agent.domain.blocks import DocumentBlocks
    from bast_agent.domain.business_model import RawCallRecord, SectionExtractionPayload
    from bast_agent.modules.doc_analysis.llm_calls import BatchCaller


CARD_LINK_SYSTEM_PROMPT = """You link numeric limits to the operations they limit, in ONE Persian
business analysis document.

The input has two lists: "limits" (numeric_limit cards) and "rules" (allow-side rule cards, each
with its actor roles and the business actions it grants). For each limit, find the rules that grant
the operation the limit applies to. A limit links only to allow rules; never to a deny rule.

Return ONE JSON object with exactly this key:
- "card_links": a list of {"card_id": "<limit id>", "applies_to_rule_refs": ["<rule id>", ...]}.

Rules:
- Only use ids that appear in the input.
- Link a limit only when the rule grants the operation the limit is about. When unsure, do not link.
- Link a limit ONLY to rules that operate on the same entity (matching resource_refs).
- Output only the JSON object.
"""


def _action_labels(card: dict[str, Any]) -> list[str]:
    """Labels of every action a rule card grants: plural, singular and data-scope forms."""
    labels = [a.get("label") for a in card.get("business_actions") or []]
    single = card.get("business_action")
    if isinstance(single, dict):
        labels.append(single.get("label"))
    labels.extend(a for a in card.get("actions") or [] if isinstance(a, str))
    return [label for label in labels if isinstance(label, str) and label]


def card_resource_refs(card: dict[str, Any]) -> set[str]:
    """Every entity id a card operates on: its resource, its target and its actions."""
    refs: set[str] = set()
    if isinstance(card.get("resource_ref"), str):
        refs.add(card["resource_ref"])
    target = card.get("target")
    if isinstance(target, dict) and isinstance(target.get("resource_ref"), str):
        refs.add(target["resource_ref"])
    single = card.get("business_action")
    if isinstance(single, dict) and isinstance(single.get("resource_ref"), str):
        refs.add(single["resource_ref"])
    for action in card.get("business_actions") or []:
        if isinstance(action, dict) and isinstance(action.get("resource_ref"), str):
            refs.add(action["resource_ref"])
    return refs


def _link_view(
    cards: list[dict[str, Any]],
    entity_names: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split the cards into limits and allow-side rules, in the compact form the link call sees."""
    limits = [
        {
            "local_id": c["local_id"],
            "target": c.get("target"),
            "operator": c.get("operator"),
            "value": c.get("value"),
            "aggregation": c.get("aggregation"),
            "resource_refs": sorted(card_resource_refs(c)),
            "resource_names": sorted(entity_names.get(ref, ref) for ref in card_resource_refs(c)),
        }
        for c in cards
        if c.get("type") == "numeric_limit"
    ]
    rules = [
        {
            "local_id": c["local_id"],
            "type": c.get("type"),
            "actor_roles": c.get("actor_roles", []),
            "business_actions": _action_labels(c),
            "resource_refs": sorted(card_resource_refs(c)),
            "resource_names": sorted(entity_names.get(ref, ref) for ref in card_resource_refs(c)),
        }
        for c in cards
        if c.get("type") != "numeric_limit"
        and c.get("effect", "allow") != "deny"
        and c.get("transition_effect", "allow") != "deny"
    ]
    return limits, rules


def run_card_link_patch(  # noqa: PLR0917 - one link request: all of its parts are needed
    caller: BatchCaller,
    doc_blocks: DocumentBlocks,
    combined: SectionExtractionPayload,
    raw_calls: list[RawCallRecord],
    errors: list[str],
) -> ConsolidationPatch | None:
    """Ask for the numeric-limit links alone; skipped when there is nothing to link."""
    entity_names = {e.local_id: e.name for e in combined.entities}
    limits, rules = _link_view(combined.model_dump(mode="json")["cards"], entity_names)
    if not limits or not rules:
        return None
    user_prompt = "Limits and rules (JSON):\n" + json.dumps(
        {"limits": limits, "rules": rules}, ensure_ascii=False
    )
    plan = CallPlan(
        pass_name="pass2_consolidation",  # noqa: S106 - pass name, not a credential
        batch_id="card_links",
        block_ids=[b.id for b in doc_blocks.blocks],
        oversized_counts={},
        system_prompt=CARD_LINK_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        prompt_hash=compute_prompt_hash(CARD_LINK_SYSTEM_PROMPT, user_prompt),
    )
    resp, record = caller.call(plan, ConsolidationPatch)
    raw_calls.append(record)
    if resp is None:
        errors.extend(record.validation_errors)
        return None
    return resp.parsed
