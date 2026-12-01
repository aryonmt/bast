"""Translate applied human overrides into occurrence-level lineage."""

from collections.abc import Mapping, Sequence
from typing import Literal, cast

from bast_agent.domain.analysis_intake import AnalysisIntake, OverrideDirective
from bast_agent.domain.structural_model import OverrideOutcome
from bast_agent.kernel.hashing import sha256_hex


def build_override_directives(
    intake: AnalysisIntake,
    outcomes: Sequence[OverrideOutcome],
    slots: Mapping[int, int],
    card_positions: Sequence[int],
    *,
    collection: str = "",
) -> tuple[OverrideDirective, ...]:
    """Track each applied slot through replacement, addition and disable actions."""
    by_position = {
        item.position: item.candidate_id for item in intake.candidates if item.kind == "cards"
    }
    current = {slot: by_position[pos] for slot, pos in enumerate(card_positions)}
    directives = []
    for outcome in sorted(outcomes, key=lambda item: item.index):
        if not outcome.applied or outcome.index not in slots:
            continue
        action = outcome.action
        if action not in {"add", "replace", "disable"}:
            continue
        slot = slots[outcome.index]
        target = current.get(slot)
        replacement = None
        if action in {"add", "replace"}:
            replacement = f"O-{sha256_hex(f'{intake.run_id}:{outcome.index}')[:24]}"
            current[slot] = replacement
        directives.append(
            OverrideDirective(
                index=outcome.index,
                action=cast("Literal['add', 'replace', 'disable']", action),
                target_id=target,
                replacement_id=replacement,
                source_pointer=(
                    f"rules_override.json#{collection}/{outcome.index}/card"
                    if replacement
                    else None
                ),
            )
        )
    return tuple(directives)
