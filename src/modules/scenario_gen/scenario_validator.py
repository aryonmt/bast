"""Deterministic T10 validator, deduplicator, prioritizer and optional API binder."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from src.domain.scenarios import (
    ALL_SUB_CHECKS,
    IMPLICIT_PRINCIPLES,
    SUB_CHECK_CATEGORY,
    DroppedScenario,
    EvidenceType,
    NotApplicableItem,
    ObjectivesArtifact,
    ObjectivesSummary,
    ScenarioCategory,
    ScenarioDraft,
    SecurityScenario,
    SubCheck,
    SubCheckCoverage,
)
from src.modules.scenario_gen.matrix_roles import index_matrix_roles
from src.modules.scenario_gen.scenario_actor import unauthorized_attacker
from src.modules.scenario_gen.scenario_binding import (
    BindingIndex,
    bind_to_api,
    build_binding_index,
    field_missing_from_operation,
    index_block_claims,
    normalize_draft,
    sanitize_evidence,
    symbol_alias_map,
)
from src.modules.scenario_gen.scenario_contested import (
    STATE_OR_OWNER_CHECKS as _STATE_OR_OWNER_CHECKS,
)
from src.modules.scenario_gen.scenario_contested import contested_claims
from src.modules.scenario_gen.scenario_coverage import restrictive_claims, uncovered_claims
from src.modules.scenario_gen.scenario_hygiene import (
    clean_title,
    merge_same_attack,
    oracle_equals_precondition,
    title_swaps_actor,
)
from src.modules.scenario_gen.scenario_prioritization import (
    PRIORITY_RANK,
    SEVERITY_RANK,
    _bucket_key,
    _compute_priority,
    _compute_run_levels,
    _compute_severity,
    _dedup_key,
    _drop_redundant_unmapped,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from src.modules.doc_analysis.analysis_package import AnalysisPackage

_CATEGORY_EVIDENCE: dict[ScenarioCategory, frozenset[EvidenceType]] = {
    "A": frozenset({"field_changed", "state_is", "counter_gt", "body_has_marker"}),
    "B": frozenset({"body_has_marker", "field_changed", "state_is"}),
    "C": frozenset({"state_is", "field_changed", "counter_gt"}),
    "D": frozenset({"state_is", "field_changed", "counter_gt"}),
    "E": frozenset({"body_has_marker", "field_value_present"}),
}

_T08_CATEGORIES: frozenset[ScenarioCategory] = frozenset({"A", "B", "E"})
_T09_CATEGORIES: frozenset[ScenarioCategory] = frozenset({"C", "D"})
_MAX_SCENARIOS_PER_BUCKET = 2
_WRITE_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True, slots=True)
class _ReferenceIndex:
    block_ids: frozenset[str]
    claim_ids: frozenset[str]
    closed_role_allows: dict[tuple[str, str], set[str]]
    principle_ids: frozenset[str]
    role_aliases: dict[str, str]
    entity_aliases: dict[str, str]
    block_to_claims: dict[str, list[str]]
    claims_by_scope: dict[tuple[str, str], tuple[str, ...]]
    numeric_scopes: frozenset[tuple[str, str]]


def validate_and_prioritize_scenarios(
    *,
    package: AnalysisPackage,
    drafts: Sequence[ScenarioDraft],
    not_applicable: Sequence[NotApplicableItem],
    system_map: Mapping[str, Any] | None = None,
    api_catalog: Mapping[str, Any] | None = None,
) -> ObjectivesArtifact:
    """Validate, deduplicate, bind and prioritize stage-7 scenario drafts (T10).

    Args:
        package: Verified stage-5 ``AnalysisPackage``.
        drafts: Raw LLM-proposed scenarios across all slices.
        not_applicable: Explicit sub-checks marked non-applicable by the model.
        system_map: Optional decoded ``system_map.json`` from stage 6.
        api_catalog: Optional decoded ``api_catalog.json`` from stage 6.

    Returns:
        A deterministic, prioritized ``ObjectivesArtifact`` with full 17-check coverage.
    """
    ref_index = _build_reference_index(package)
    active_map = system_map if system_map and not system_map.get("skipped") else None
    bind_index = (
        build_binding_index(active_map, api_catalog, package.artifacts["matrix.json"])
        if active_map
        else None
    )

    role_index = bind_index or replace(
        build_binding_index({}, None, package.artifacts["matrix.json"]),
        role_ids=tuple(dict.fromkeys(ref_index.role_aliases.values())),
    )
    accepted, dropped = _validate_drafts(drafts, ref_index, bind_index, role_index)
    ranked = sorted(accepted.values(), key=_rank)
    ordered = _cap_per_bucket(_drop_redundant_unmapped(merge_same_attack(ranked)))
    numbered = tuple(
        item.model_copy(update={"id": f"SCN-{idx:03d}"})
        for idx, item in enumerate(ordered, start=1)
    )
    covered_checks = {item.sub_check for item in numbered}
    valid_na = tuple(
        item
        for item in _filter_not_applicable(
            not_applicable, ref_index, package.artifacts["matrix.json"]
        )
        if item.sub_check not in covered_checks
    )
    coverage = _build_coverage(numbered, valid_na)
    uncovered = uncovered_claims(package.artifacts["matrix.json"], numbered)
    summary = _build_summary(numbered, dropped, coverage).model_copy(
        update={
            "claims_total": len(restrictive_claims(package.artifacts["matrix.json"])),
            "claims_uncovered": len(uncovered),
        }
    )

    return ObjectivesArtifact(
        run_id=package.manifest.run_id,
        document_hash=package.manifest.document_hash,
        snapshot_id=package.manifest.snapshot_id,
        system_map_hash=str(active_map.get("openapi_hash")) if active_map else None,
        scenarios=numbered,
        not_applicable=valid_na,
        dropped_scenarios=tuple(dropped),
        coverage=coverage,
        uncovered_claims=uncovered,
        summary=summary,
    )


def _rank(item: SecurityScenario) -> tuple[int, int, str, str, str, str]:
    return (
        PRIORITY_RANK[item.priority],
        SEVERITY_RANK[item.severity],
        item.category,
        item.sub_check,
        item.target_resource,
        item.title,
    )


def _validate_drafts(
    drafts: Sequence[ScenarioDraft],
    ref_index: _ReferenceIndex,
    bind_index: BindingIndex | None,
    role_index: BindingIndex,
) -> tuple[dict[tuple[str, ...], SecurityScenario], list[DroppedScenario]]:
    dropped: list[DroppedScenario] = []
    accepted: dict[tuple[str, ...], SecurityScenario] = {}
    for raw_draft in drafts:
        draft = normalize_draft(
            raw_draft,
            role_aliases=ref_index.role_aliases,
            entity_aliases=ref_index.entity_aliases,
            block_to_claims=ref_index.block_to_claims,
            explicit_principle_ids=ref_index.principle_ids,
            claims_by_scope=ref_index.claims_by_scope,
            known_claim_ids=ref_index.claim_ids,
        )
        draft = draft.model_copy(update={"category": SUB_CHECK_CATEGORY[draft.sub_check]})
        error = _check_draft(draft, ref_index)
        if error is not None:
            dropped.append(
                DroppedScenario(
                    title=draft.title,
                    category=draft.category,
                    sub_check=draft.sub_check,
                    reason=error,
                )
            )
            continue
        scenario = _materialize_scenario(draft, bind_index)
        reason = unauthorized_attacker(scenario, role_index)
        if reason is None and bind_index and field_missing_from_operation(scenario, bind_index):
            reason = "evidence_field_not_in_response"
        if reason is not None:
            dropped.append(
                DroppedScenario(
                    title=draft.title,
                    category=draft.category,
                    sub_check=draft.sub_check,
                    reason=reason,
                )
            )
            continue
        dedup_key = _dedup_key(scenario)
        if dedup_key in accepted:
            accepted[dedup_key] = _merge_scenarios(accepted[dedup_key], scenario)
        else:
            accepted[dedup_key] = scenario
    return accepted, dropped


def _materialize_scenario(
    draft: ScenarioDraft, bind_index: BindingIndex | None
) -> SecurityScenario:
    binding = bind_to_api(draft, bind_index) if bind_index else None
    sub_check, evidence = draft.sub_check, draft.required_evidence
    if (
        sub_check == "idor_read_others"
        and binding
        and binding.operation_ids
        and bind_index
        and all(bind_index.op_methods.get(o) in _WRITE_METHODS for o in binding.operation_ids)
    ):
        sub_check = "idor_modify_others"
        if evidence.evidence_type == "body_has_marker":
            evidence = evidence.model_copy(update={"evidence_type": "field_changed"})
    primary_op = binding.operation_ids[0] if binding and binding.operation_ids else None
    evidence = sanitize_evidence(draft, evidence, bind_index, primary_op=primary_op)
    severity = _compute_severity(sub_check, binding)
    priority = _compute_priority(severity)
    return SecurityScenario(
        id="SCN-000",
        category=draft.category,
        sub_check=sub_check,
        title=clean_title(draft.title),
        source_kind=draft.source_kind,
        claim_refs=tuple(sorted(set(draft.claim_refs))),
        block_ids=tuple(sorted(set(draft.block_ids))),
        principle_ref=draft.principle_ref,
        actor_role=draft.actor_role.strip(),
        victim_role=draft.victim_role,
        target_resource=draft.target_resource.strip(),
        target_action=draft.target_action.strip(),
        target_condition=draft.target_condition.strip(),
        preconditions=tuple(p.strip() for p in draft.preconditions if p.strip()),
        attack_steps=tuple(s.strip() for s in draft.attack_steps if s.strip()),
        expected_behavior=draft.expected_behavior.strip(),
        required_evidence=evidence,
        severity=severity,
        priority=priority,
        run_levels=_compute_run_levels(priority),
        api_binding=binding,
    )


def _index_claims(
    matrix: Mapping[str, Any],
) -> tuple[set[str], dict[tuple[str, str], set[str]]]:
    claim_ids: set[str] = set()
    closed_allows: dict[tuple[str, str], set[str]] = {}
    for claim in matrix.get("claims", ()):
        if not isinstance(claim, dict):
            continue
        cid = claim.get("claim_id")
        if isinstance(cid, str) and cid:
            claim_ids.add(cid)
        _record_closed_allows(claim, closed_allows)
    for cand in matrix.get("rule_candidates", ()):
        if isinstance(cand, dict) and isinstance(cand.get("claim_id"), str) and cand["claim_id"]:
            claim_ids.add(cand["claim_id"])
    return claim_ids, closed_allows


def _record_closed_allows(
    claim: Mapping[str, Any], closed_allows: dict[tuple[str, str], set[str]]
) -> None:
    scope, closed = claim.get("scope"), claim.get("closed_roles")
    if isinstance(scope, dict) and isinstance(closed, dict):
        rid, act, allowed = scope.get("resource_id"), scope.get("action"), closed.get("allowed")
        if isinstance(rid, str) and isinstance(act, str) and isinstance(allowed, list):
            closed_allows.setdefault((rid, act), set()).update(str(r) for r in allowed)


def _build_reference_index(package: AnalysisPackage) -> _ReferenceIndex:
    blocks = package.artifacts["blocks.json"].get("blocks", ())
    block_ids = frozenset(
        str(b["id"]) for b in blocks if isinstance(b, dict) and isinstance(b.get("id"), str)
    )
    matrix = package.artifacts["matrix.json"]
    model = package.artifacts["model.json"]
    claim_ids, closed_allows = _index_claims(matrix)
    principle_ids = frozenset(
        str(p["local_id"])
        for p in model.get("explicit_principles", ())
        if isinstance(p, dict) and isinstance(p.get("local_id"), str)
    )
    matrix_roles = index_matrix_roles(matrix)
    return _ReferenceIndex(
        block_ids=block_ids,
        claim_ids=frozenset(claim_ids),
        closed_role_allows=closed_allows,
        principle_ids=principle_ids,
        role_aliases=symbol_alias_map(model.get("business_roles")),
        entity_aliases=symbol_alias_map(model.get("entities")),
        block_to_claims=index_block_claims(matrix),
        claims_by_scope=matrix_roles.claims_by_scope,
        numeric_scopes=matrix_roles.numeric_scopes,
    )


def _check_draft(draft: ScenarioDraft, index: _ReferenceIndex) -> str | None:
    if draft.required_evidence.evidence_type not in _CATEGORY_EVIDENCE[draft.category]:
        return f"invalid_evidence_type:{draft.required_evidence.evidence_type}"
    if not draft.block_ids:
        return "missing_block_ids"
    if index.block_ids and any(bid not in index.block_ids for bid in draft.block_ids):
        return "unknown_block_id"
    if any(cid not in index.claim_ids for cid in draft.claim_refs):
        return "unknown_claim_id"
    return (
        _check_oracle(draft, index)
        or _check_symbols(draft, index)
        or _check_numeric_limit(draft, index)
        or _check_source_and_matrix(draft, index)
    )


def _check_oracle(draft: ScenarioDraft, index: _ReferenceIndex) -> str | None:
    """Reject a state oracle that already holds, or a title that names the wrong attacker."""
    # A post-reject oracle names the safe terminal state; evidence sanitizing turns it into a check
    # that the status changed.
    if draft.sub_check != "post_reject_cancel_action" and oracle_equals_precondition(draft):
        return "oracle_equals_precondition"
    return "title_names_victim_as_actor" if title_swaps_actor(draft, index.role_aliases) else None


def _check_numeric_limit(draft: ScenarioDraft, index: _ReferenceIndex) -> str | None:
    """Reject limit scenarios for scopes whose matrix claims carry no numeric limit."""
    if draft.sub_check != "limit_violation":
        return None
    if (draft.target_resource, draft.target_action) in index.numeric_scopes:
        return None
    if any(resource == draft.target_resource for resource, _action in index.numeric_scopes):
        return None  # the model may name the submitting action instead of the limited one
    return "no_numeric_limit_in_matrix"


def _check_symbols(draft: ScenarioDraft, index: _ReferenceIndex) -> str | None:
    """Reject resource and role ids that the stage-2 model never declared."""
    if index.entity_aliases and draft.target_resource not in index.entity_aliases.values():
        return "unknown_resource"
    known_roles = set(index.role_aliases.values())
    roles = (draft.actor_role, draft.victim_role)
    if known_roles and any(role and role not in known_roles for role in roles):
        return "unknown_role"
    return None


def _check_source_and_matrix(draft: ScenarioDraft, index: _ReferenceIndex) -> str | None:
    if draft.source_kind == "implicit_principle":
        return None if draft.principle_ref in IMPLICIT_PRINCIPLES else "invalid_implicit_principle"
    if draft.source_kind == "explicit_principle":
        valid = draft.principle_ref in index.principle_ids
        return None if valid else "unknown_explicit_principle"
    allowed = index.closed_role_allows.get((draft.target_resource, draft.target_action))
    canon_allowed = (
        {index.role_aliases.get(r.lower(), r) for r in allowed} if allowed is not None else None
    )
    if (
        draft.sub_check == "out_of_scope_action"
        and not draft.target_condition
        and canon_allowed is not None
        and draft.actor_role in canon_allowed
    ):
        return "contradicts_matrix_closed_role_allow"
    return None


def _cap_per_bucket(scenarios: list[SecurityScenario]) -> list[SecurityScenario]:
    counts: dict[tuple[str, ...], int] = {}
    kept: list[SecurityScenario] = []
    for item in scenarios:
        key = _bucket_key(item)
        seen = counts.get(key, 0)
        if seen < _MAX_SCENARIOS_PER_BUCKET:
            counts[key] = seen + 1
            kept.append(item)
    return kept


def _merge_scenarios(first: SecurityScenario, second: SecurityScenario) -> SecurityScenario:
    binding = first.api_binding
    sec_b = second.api_binding
    if binding and binding.control_check is None and sec_b and sec_b.control_check:
        binding = second.api_binding
    return first.model_copy(
        update={
            "claim_refs": tuple(sorted(set(first.claim_refs) | set(second.claim_refs))),
            "block_ids": tuple(sorted(set(first.block_ids) | set(second.block_ids))),
            "api_binding": binding,
        }
    )


def _filter_not_applicable(
    items: Sequence[NotApplicableItem], index: _ReferenceIndex, matrix: Mapping[str, Any]
) -> tuple[NotApplicableItem, ...]:
    contradicted = contested_claims(matrix, {item.sub_check for item in items})
    deduped: dict[SubCheck, NotApplicableItem] = {}
    for item in items:
        if item.sub_check in contradicted and item.sub_check in _STATE_OR_OWNER_CHECKS:
            continue  # the matrix has rules that make this check testable: an excuse is not enough
        if SUB_CHECK_CATEGORY[item.sub_check] != item.category:
            continue
        if index.block_ids and any(bid not in index.block_ids for bid in item.block_ids):
            continue
        deduped.setdefault(item.sub_check, item)
    return tuple(deduped[key] for key in ALL_SUB_CHECKS if key in deduped)


def _build_coverage(
    scenarios: tuple[SecurityScenario, ...],
    not_applicable: tuple[NotApplicableItem, ...],
) -> tuple[SubCheckCoverage, ...]:
    counts: dict[SubCheck, int] = dict.fromkeys(ALL_SUB_CHECKS, 0)
    for item in scenarios:
        counts[item.sub_check] += 1
    na_map = {item.sub_check: item.reason for item in not_applicable}
    rows: list[SubCheckCoverage] = []
    for sub in ALL_SUB_CHECKS:
        cat = SUB_CHECK_CATEGORY[sub]
        if counts[sub] > 0:
            row = SubCheckCoverage(
                category=cat, sub_check=sub, status="covered", scenario_count=counts[sub]
            )
        elif sub in na_map:
            row = SubCheckCoverage(
                category=cat, sub_check=sub, status="not_applicable", reason=na_map[sub]
            )
        else:
            row = SubCheckCoverage(category=cat, sub_check=sub, status="missing")
        rows.append(row)
    return tuple(rows)


def _build_summary(
    scenarios: tuple[SecurityScenario, ...],
    dropped: list[DroppedScenario],
    coverage: tuple[SubCheckCoverage, ...],
) -> ObjectivesSummary:
    return ObjectivesSummary(
        scenarios_total=len(scenarios),
        dropped_total=len(dropped),
        t08_access_ownership_exposure=sum(1 for s in scenarios if s.category in _T08_CATEGORIES),
        t09_workflow_business_logic=sum(1 for s in scenarios if s.category in _T09_CATEGORIES),
        bound_to_api=sum(
            1 for s in scenarios if s.api_binding and s.api_binding.binding_status == "bound"
        ),
        policy_blocked=sum(
            1
            for s in scenarios
            if s.api_binding and s.api_binding.binding_status == "policy_blocked"
        ),
        sub_checks_covered=sum(1 for c in coverage if c.status == "covered"),
        sub_checks_not_applicable=sum(1 for c in coverage if c.status == "not_applicable"),
        sub_checks_missing=sum(1 for c in coverage if c.status == "missing"),
    )
