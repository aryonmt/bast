"""Deterministic hygiene of stage-7 scenarios: titles, weak oracles and repeated attacks."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from src.domain.scenarios import ScenarioDraft, SecurityScenario

__all__ = [
    "clean_title",
    "merge_same_attack",
    "oracle_equals_precondition",
    "title_swaps_actor",
]

_STATE_WORD = re.compile(r"وضعیت|حالت|status|state")
_NEGATION = re.compile(
    r"نیست|نشده|نباشد|بدون|غیر|پیش از|قبل از|نمی‌تواند|نباید|ممنوع"
    r"|(?<![a-z])(?:not|no|before|cannot)(?![a-z])"
)
_STRAY_LETTER = re.compile(r"^(\w)\s+(\1\w*)")
_LEADING_ACTOR = re.compile(r"^(?:تلاش|دسترسی)\s+(.+)")


def clean_title(title: str) -> str:
    """Drop a single stray letter that repeats the first letter of the next word."""
    return _STRAY_LETTER.sub(r"\2", title.strip(), count=1)


def oracle_equals_precondition(draft: ScenarioDraft) -> bool:
    """Tell whether the expected state is the state the scenario starts from.

    A ``state_is`` evidence whose expected value already holds before the attack cannot prove
    a breach, so the scenario is asked again instead of being kept with a useless oracle.
    """
    evidence = draft.required_evidence
    expected = (evidence.expected_value or "").strip().lower()
    if (
        draft.sub_check == "role_state_abuse"
        or evidence.evidence_type != "state_is"
        or not expected
    ):
        return False
    return any(
        expected in text and _STATE_WORD.search(text) and not _NEGATION.search(text)
        for text in (item.lower() for item in draft.preconditions)
    )


def title_swaps_actor(draft: ScenarioDraft, role_aliases: Mapping[str, str]) -> bool:
    """Tell whether the title opens with the victim role as the one who attacks.

    A title such as "access of the reviewer to ..." that starts with the victim's role and
    not the actor's role describes another scenario than the structured fields do, so the
    scenario is asked again. A victim named later in the title, as the owner of the data, is
    fine.

    Args:
        draft: Normalized draft whose roles are canonical ids.
        role_aliases: Lowercase role names and ids mapped to canonical role ids.

    Returns:
        ``True`` when the title's leading subject is the victim role and not the actor.
    """
    if not draft.victim_role or draft.victim_role == draft.actor_role:
        return False
    match = _LEADING_ACTOR.match(draft.title.strip().lower())
    if match is None:
        return False
    subject = match.group(1)
    leading = {
        role_id for alias, role_id in role_aliases.items() if alias and subject.startswith(alias)
    }
    return draft.victim_role in leading and draft.actor_role not in leading


def _attack_key(item: SecurityScenario) -> tuple[object, ...]:
    evidence = item.required_evidence
    binding = item.api_binding
    return (
        item.actor_role,
        item.victim_role,
        item.target_resource,
        item.target_action,
        tuple(binding.operation_ids) if binding else (),
        evidence.evidence_type,
        None if evidence.expected_value or evidence.marker_pattern else evidence.field_path,
        evidence.expected_value,
        evidence.marker_pattern,
    )


def merge_same_attack(scenarios: Sequence[SecurityScenario]) -> list[SecurityScenario]:
    """Keep one scenario per identical attack and evidence, merging claims and blocks.

    Args:
        scenarios: Scenarios already sorted by priority; the first of a group is kept.

    Returns:
        The kept scenarios in their original order.
    """
    kept: dict[tuple[object, ...], SecurityScenario] = {}
    for item in scenarios:
        key = _attack_key(item)
        first = kept.get(key)
        if first is None:
            kept[key] = item
            continue
        kept[key] = first.model_copy(
            update={
                "claim_refs": tuple(sorted(set(first.claim_refs) | set(item.claim_refs))),
                "block_ids": tuple(sorted(set(first.block_ids) | set(item.block_ids))),
            }
        )
    return list(kept.values())
