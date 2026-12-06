"""Matrix-claim coverage of validated stage-7 scenarios."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.domain.scenarios import UncoveredClaim

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.domain.scenarios import SecurityScenario

__all__ = ["matrix_claims", "restrictive_claims", "uncovered_claims"]

# A plain allow grants access: nothing about it can be attacked, so it never needs a scenario.
_RESTRICTIVE_EFFECTS = frozenset({"deny", "require", "allow_only"})


def matrix_claims(matrix: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return matrix claims that carry an id and a scope."""
    return [
        claim
        for claim in matrix.get("claims", ())
        if isinstance(claim, dict)
        and isinstance(claim.get("claim_id"), str)
        and isinstance(claim.get("scope"), dict)
    ]


def restrictive_claims(matrix: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return the claims that restrict someone, the only ones a scenario can test."""
    return [c for c in matrix_claims(matrix) if c.get("effect") in _RESTRICTIVE_EFFECTS]


def uncovered_claims(
    matrix: Mapping[str, Any], scenarios: tuple[SecurityScenario, ...]
) -> tuple[UncoveredClaim, ...]:
    """List matrix claims that no validated scenario references."""
    referenced = {cid for item in scenarios for cid in item.claim_refs}
    rows: list[UncoveredClaim] = []
    for claim in restrictive_claims(matrix):
        scope = claim["scope"]
        if claim["claim_id"] in referenced or not (
            isinstance(scope.get("resource_id"), str) and isinstance(scope.get("action"), str)
        ):
            continue
        rows.append(
            UncoveredClaim(
                claim_id=claim["claim_id"],
                resource_id=scope["resource_id"],
                action=scope["action"],
                effect=str(claim.get("effect") or ""),
            )
        )
    return tuple(rows)
