"""Find not-applicable sub-checks that the matrix contradicts, and build re-ask slices."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from src.modules.scenario_gen.scenario_coverage import matrix_claims
from src.modules.scenario_gen.scenario_slicing import (
    ScenarioSlice,
    _compact_claim,
    _group_rules_by_resource,
)
from src.modules.scenario_gen.scenario_slicing_context import (
    _map_excerpt_for_resources,
    _raw_blocks,
    _render_blocks,
    _slice_vocabulary,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from src.modules.doc_analysis.analysis_package import AnalysisPackage

__all__ = [
    "STATE_OR_OWNER_CHECKS",
    "build_contested_slices",
    "contested_claims",
    "missing_check_targets",
]

_STATE_CHECKS = (
    "out_of_order_action",
    "skip_mandatory_step",
    "post_reject_cancel_action",
    "invalid_state_via_calls",
)
_OWNER_CHECKS = ("idor_read_others", "idor_modify_others", "direct_id_access")
_OWNER_FACTS = ("actor_is_owner", "actor_is_in_same_branch", "actor_is_creator")
STATE_OR_OWNER_CHECKS = frozenset({*_STATE_CHECKS, *_OWNER_CHECKS})
_ROLE_CHECKS = ("privilege_escalation", "admin_by_regular_user", "out_of_scope_action")
_APPROVAL_ACTIONS = ("approve", "publish", "accept", "reject", "review", "sign", "disburse")
_MAX_CLAIMS = 12


def _mentions(claim: Mapping[str, Any], needles: tuple[str, ...]) -> bool:
    text = json.dumps(claim, ensure_ascii=False)
    return any(f'"{needle}"' in text for needle in needles)


def _is_approval(claim: Mapping[str, Any]) -> bool:
    scope = claim.get("scope") or {}
    return scope.get("action") in _APPROVAL_ACTIONS and claim.get("effect") != "require"


def _contradicts(sub_check: str, claim: Mapping[str, Any]) -> bool:
    effect = claim.get("effect")
    rules: dict[str, bool] = {}
    if sub_check in _STATE_CHECKS:
        rules[sub_check] = effect == "require" or _mentions(claim, ("state",))
    if sub_check in _OWNER_CHECKS:
        rules[sub_check] = _mentions(claim, _OWNER_FACTS)
    if sub_check in _ROLE_CHECKS:
        rules[sub_check] = effect in {"deny", "allow_only"} and _mentions(claim, ("roles",))
    rules["unauthorized_final_approval"] = _is_approval(claim)
    rules["role_state_abuse"] = _mentions(claim, (*_OWNER_FACTS, "actor_is_reviewer"))
    rules["limit_violation"] = bool(claim.get("limits"))
    return rules.get(sub_check, False)


def contested_claims(
    matrix: Mapping[str, Any], not_applicable: Collection[str]
) -> dict[str, list[dict[str, Any]]]:
    """Map each not-applicable sub-check to the matrix claims that make it applicable.

    Args:
        matrix: Decoded ``matrix.json``.
        not_applicable: Sub-checks the model declared not applicable.

    Returns:
        Contradicting claims per sub-check; sub-checks without any are omitted.
    """
    claims = matrix_claims(matrix)
    found: dict[str, list[dict[str, Any]]] = {}
    for sub_check in sorted(not_applicable):
        hits = [claim for claim in claims if _contradicts(sub_check, claim)]
        if hits:
            found[sub_check] = hits
    return found


def missing_check_targets(
    matrix: Mapping[str, Any], missing: Collection[str]
) -> dict[str, list[dict[str, Any]]]:
    """Pick the claims to show the model for sub-checks that have no scenario and no record.

    Args:
        matrix: Decoded ``matrix.json``.
        missing: Sub-checks with neither a scenario nor a not-applicable record.

    Returns:
        One entry keyed by the comma-joined sub-check names, holding their contradicting
        claims or, when none contradict, the first claims of the matrix; empty when nothing
        is missing or the matrix has no claims.
    """
    claims = matrix_claims(matrix)
    if not missing or not claims:
        return {}
    contested = contested_claims(matrix, missing)
    pooled = {claim["claim_id"]: claim for hits in contested.values() for claim in hits} or {
        claim["claim_id"]: claim for claim in claims
    }
    return {", ".join(sorted(missing)): list(pooled.values())[:_MAX_CLAIMS]}


def build_contested_slices(
    *,
    package: AnalysisPackage,
    contested: Mapping[str, list[dict[str, Any]]],
    system_map: Mapping[str, Any] | None,
    kind: str = "contested_na",
) -> tuple[ScenarioSlice, ...]:
    """Build one re-ask slice per contested sub-check.

    Args:
        package: Verified stage-5 package.
        contested: Output of :func:`contested_claims` or :func:`missing_check_targets`.
        system_map: Decoded stage-6 map, or ``None`` when stage 6 was skipped.
        kind: Slice kind that selects the prompt lead.

    Returns:
        Slices whose ``target_claims`` are the contradicting claims, at most twelve each.
    """
    if not contested:
        return ()
    blocks = _raw_blocks(package)
    doc_text = _render_blocks(blocks[:80])
    vocabulary = _slice_vocabulary(package.artifacts["model.json"])
    active_map = system_map if system_map and not system_map.get("skipped") else None
    claims_by_res, cands_by_res = _group_rules_by_resource(package.artifacts["matrix.json"])
    slices: list[ScenarioSlice] = []
    for sub_check, claims in contested.items():
        batch = claims[:_MAX_CLAIMS]
        res_ids = {str(claim["scope"]["resource_id"]) for claim in batch}
        slices.append(
            ScenarioSlice(
                slice_id=f"{kind}_{sub_check}",
                kind=kind,
                resource_id=sub_check,
                resource_ids=tuple(sorted(res_ids)),
                document_text=doc_text,
                claims=tuple(
                    item for rid in sorted(res_ids) for item in claims_by_res.get(rid, ())[:40]
                ),
                rule_candidates=tuple(
                    item for rid in sorted(res_ids) for item in cands_by_res.get(rid, ())[:30]
                ),
                principles=(),
                family_readiness=(),
                vocabulary=vocabulary,
                system_map_hint=_map_excerpt_for_resources(active_map, res_ids),
                target_claims=tuple(_compact_claim(claim) for claim in batch),
            )
        )
    return tuple(slices)
