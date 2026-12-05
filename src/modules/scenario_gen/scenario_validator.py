"""Deterministic T10 validator, deduplicator, prioritizer and optional API binder."""

from __future__ import annotations

from dataclasses import dataclass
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
    Priority,
    RunLevel,
    ScenarioCategory,
    ScenarioDraft,
    SecurityScenario,
    Severity,
    SubCheck,
    SubCheckCoverage,
    VerdictCap,
)
from src.modules.scenario_gen.scenario_binding import (
    BindingIndex,
    bind_to_api,
    build_binding_index,
    index_block_claims,
    normalize_draft,
    symbol_alias_map,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from src.modules.doc_analysis.analysis_package import AnalysisPackage

_CATEGORY_EVIDENCE: dict[ScenarioCategory, frozenset[EvidenceType]] = {
    "A": frozenset({"field_changed", "state_is", "counter_gt", "body_has_marker"}),
    "B": frozenset({"body_has_marker", "field_changed"}),
    "C": frozenset({"state_is", "field_changed"}),
    "D": frozenset({"state_is", "field_changed", "counter_gt"}),
    "E": frozenset({"body_has_marker", "field_value_present"}),
}

_SUB_CHECK_SEVERITY: dict[SubCheck, Severity] = {
    "privilege_escalation": "critical",
    "admin_by_regular_user": "critical",
    "unauthorized_final_approval": "critical",
    "idor_modify_others": "high",
    "out_of_scope_action": "high",
    "idor_read_others": "high",
    "direct_id_access": "high",
    "skip_mandatory_step": "high",
    "out_of_order_action": "high",
    "post_reject_cancel_action": "high",
    "limit_violation": "high",
    "repeat_sensitive_op": "high",
    "invalid_state_via_calls": "high",
    "role_state_abuse": "high",
    "confidential_unauthorized_read": "high",
    "excessive_data_exposure": "medium",
    "alternate_path_leak": "medium",
}

_SEVERITY_RANK: dict[Severity, int] = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_PRIORITY_RANK: dict[Priority, int] = {"P1": 0, "P2": 1, "P3": 2}
_T08_CATEGORIES: frozenset[ScenarioCategory] = frozenset({"A", "B", "E"})
_T09_CATEGORIES: frozenset[ScenarioCategory] = frozenset({"C", "D"})
_MAX_SCENARIOS_PER_BUCKET = 2


@dataclass(frozen=True, slots=True)
class _ReferenceIndex:
    block_ids: frozenset[str]
    claim_ids: frozenset[str]
    claim_status: dict[str, str]
    closed_role_allows: dict[tuple[str, str], set[str]]
    family_definitive: dict[tuple[str, str], bool]
    principle_ids: frozenset[str]
    global_incomplete: bool
    role_aliases: dict[str, str]
    entity_aliases: dict[str, str]
    block_to_claims: dict[str, list[str]]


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

    accepted, dropped = _validate_drafts(drafts, ref_index, bind_index)
    ordered = _cap_per_bucket(
        sorted(
            accepted.values(),
            key=lambda s: (
                _PRIORITY_RANK[s.priority],
                _SEVERITY_RANK[s.severity],
                s.category,
                s.sub_check,
                s.target_resource,
                s.title,
            ),
        )
    )
    numbered = tuple(
        item.model_copy(update={"id": f"SCN-{idx:03d}"})
        for idx, item in enumerate(ordered, start=1)
    )
    valid_na = _filter_not_applicable(not_applicable, ref_index)
    coverage = _build_coverage(numbered, valid_na)
    summary = _build_summary(numbered, dropped, coverage)

    return ObjectivesArtifact(
        run_id=package.manifest.run_id,
        document_hash=package.manifest.document_hash,
        snapshot_id=package.manifest.snapshot_id,
        system_map_hash=str(active_map.get("openapi_hash")) if active_map else None,
        scenarios=numbered,
        not_applicable=valid_na,
        dropped_scenarios=tuple(dropped),
        coverage=coverage,
        summary=summary,
    )


def _validate_drafts(
    drafts: Sequence[ScenarioDraft],
    ref_index: _ReferenceIndex,
    bind_index: BindingIndex | None,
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
        )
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
        scenario = _materialize_scenario(draft, ref_index, bind_index)
        dedup_key = _dedup_key(scenario)
        if dedup_key in accepted:
            accepted[dedup_key] = _merge_scenarios(accepted[dedup_key], scenario)
        else:
            accepted[dedup_key] = scenario
    return accepted, dropped


def _materialize_scenario(
    draft: ScenarioDraft,
    ref_index: _ReferenceIndex,
    bind_index: BindingIndex | None,
) -> SecurityScenario:
    verdict_cap, notes = _evaluate_readiness(draft, ref_index)
    severity = _SUB_CHECK_SEVERITY[draft.sub_check]
    priority = _compute_priority(severity, verdict_cap)
    return SecurityScenario(
        id="SCN-000",
        category=draft.category,
        sub_check=draft.sub_check,
        title=draft.title.strip(),
        source_kind=draft.source_kind,
        claim_refs=tuple(sorted(set(draft.claim_refs))),
        block_ids=tuple(sorted(set(draft.block_ids))),
        principle_ref=draft.principle_ref,
        actor_role=draft.actor_role.strip(),
        target_resource=draft.target_resource.strip(),
        target_action=draft.target_action.strip(),
        target_condition=draft.target_condition.strip(),
        preconditions=tuple(p.strip() for p in draft.preconditions if p.strip()),
        attack_steps=tuple(s.strip() for s in draft.attack_steps if s.strip()),
        expected_behavior=draft.expected_behavior.strip(),
        required_evidence=draft.required_evidence,
        verdict_cap=verdict_cap,
        readiness_notes=notes,
        severity=severity,
        priority=priority,
        run_levels=_compute_run_levels(priority),
        api_binding=bind_to_api(draft, bind_index) if bind_index else None,
    )


def _index_claims(
    matrix: Mapping[str, Any],
) -> tuple[set[str], dict[str, str], dict[tuple[str, str], set[str]]]:
    claim_ids: set[str] = set()
    claim_status: dict[str, str] = {}
    closed_allows: dict[tuple[str, str], set[str]] = {}
    for claim in matrix.get("claims", ()):
        if not isinstance(claim, dict):
            continue
        cid = claim.get("claim_id")
        if isinstance(cid, str) and cid:
            claim_ids.add(cid)
            claim_status[cid] = "supported"
        _record_closed_allows(claim, closed_allows)
    for cand in matrix.get("rule_candidates", ()):
        if isinstance(cand, dict) and isinstance(cand.get("claim_id"), str) and cand["claim_id"]:
            cid = cand["claim_id"]
            claim_ids.add(cid)
            claim_status.setdefault(cid, str(cand.get("semantic_status") or "unreviewed"))
    return claim_ids, claim_status, closed_allows


def _record_closed_allows(
    claim: Mapping[str, Any], closed_allows: dict[tuple[str, str], set[str]]
) -> None:
    scope, closed = claim.get("scope"), claim.get("closed_roles")
    if not (isinstance(scope, dict) and isinstance(closed, dict)):
        return
    res_id, action, allowed = scope.get("resource_id"), scope.get("action"), closed.get("allowed")
    if isinstance(res_id, str) and isinstance(action, str) and isinstance(allowed, list):
        closed_allows.setdefault((res_id, action), set()).update(str(r) for r in allowed)


def _index_family_definitive(matrix: Mapping[str, Any]) -> dict[tuple[str, str], bool]:
    result: dict[tuple[str, str], bool] = {}
    for fam in matrix.get("family_readiness", ()):
        if isinstance(fam, dict):
            res_id, action = fam.get("resource_id"), fam.get("action")
            if isinstance(res_id, str) and isinstance(action, str):
                result[(res_id, action)] = bool(fam.get("definitive_ready"))
    return result


def _build_reference_index(package: AnalysisPackage) -> _ReferenceIndex:
    blocks = package.artifacts["blocks.json"].get("blocks", ())
    block_ids = frozenset(
        str(b["id"]) for b in blocks if isinstance(b, dict) and isinstance(b.get("id"), str)
    )
    matrix = package.artifacts["matrix.json"]
    model = package.artifacts["model.json"]
    claim_ids, claim_status, closed_allows = _index_claims(matrix)
    principle_ids = frozenset(
        str(p["local_id"])
        for p in model.get("explicit_principles", ())
        if isinstance(p, dict) and isinstance(p.get("local_id"), str)
    )
    return _ReferenceIndex(
        block_ids=block_ids,
        claim_ids=frozenset(claim_ids),
        claim_status=claim_status,
        closed_role_allows=closed_allows,
        family_definitive=_index_family_definitive(matrix),
        principle_ids=principle_ids,
        global_incomplete=bool(matrix.get("global_incomplete", False)),
        role_aliases=symbol_alias_map(model.get("business_roles")),
        entity_aliases=symbol_alias_map(model.get("entities")),
        block_to_claims=index_block_claims(matrix),
    )


def _check_draft(draft: ScenarioDraft, index: _ReferenceIndex) -> str | None:
    if SUB_CHECK_CATEGORY[draft.sub_check] != draft.category:
        return f"category_sub_check_mismatch:{draft.category}!={draft.sub_check}"
    if draft.required_evidence.evidence_type not in _CATEGORY_EVIDENCE[draft.category]:
        return f"invalid_evidence_type:{draft.required_evidence.evidence_type}"
    if not draft.block_ids:
        return "missing_block_ids"
    if index.block_ids and any(bid not in index.block_ids for bid in draft.block_ids):
        return "unknown_block_id"
    if any(cid not in index.claim_ids for cid in draft.claim_refs):
        return "unknown_claim_id"
    return _check_source_and_matrix(draft, index)


def _check_source_and_matrix(draft: ScenarioDraft, index: _ReferenceIndex) -> str | None:
    if draft.source_kind == "implicit_principle":
        return None if draft.principle_ref in IMPLICIT_PRINCIPLES else "invalid_implicit_principle"
    if draft.source_kind == "explicit_principle":
        valid = bool(draft.principle_ref) and (
            not index.principle_ids or draft.principle_ref in index.principle_ids
        )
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


def _evaluate_readiness(
    draft: ScenarioDraft, index: _ReferenceIndex
) -> tuple[VerdictCap, tuple[str, ...]]:
    notes: list[str] = []
    if draft.source_kind == "implicit_principle":
        notes.append("implicit_principle_capped_at_potential")
    if index.global_incomplete:
        notes.append("matrix_global_incomplete")
    if draft.source_kind in {"matrix_claim", "rule_candidate"} and not draft.claim_refs:
        notes.append("unlinked_to_matrix_claim")
    for cid in draft.claim_refs:
        status = index.claim_status.get(cid, "unreviewed")
        if status != "supported":
            notes.append(f"claim_{cid}_{status}")
    fam_key = (draft.target_resource, draft.target_action)
    if fam_key in index.family_definitive and not index.family_definitive[fam_key]:
        notes.append("family_not_definitive_ready")
    cap: VerdictCap = "potential" if notes else "confirmed"
    return cap, tuple(sorted(set(notes)))


def _compute_priority(severity: Severity, verdict_cap: VerdictCap) -> Priority:
    if severity == "critical":
        return "P1"
    if severity == "high":
        return "P1" if verdict_cap == "confirmed" else "P2"
    if severity == "medium":
        return "P2"
    return "P3"


def _compute_run_levels(priority: Priority) -> tuple[RunLevel, ...]:
    if priority == "P1":
        return ("pr", "qa", "pre_release")
    if priority == "P2":
        return ("qa", "pre_release")
    return ("qa",)


def _bucket_key(scenario: SecurityScenario) -> tuple[str, ...]:
    ops = ",".join(scenario.api_binding.operation_ids) if scenario.api_binding else ""
    return (
        scenario.category,
        scenario.sub_check,
        scenario.actor_role.lower(),
        scenario.target_resource.lower(),
        scenario.target_action.lower(),
        ops,
    )


def _dedup_key(scenario: SecurityScenario) -> tuple[str, ...]:
    base = _bucket_key(scenario)
    if scenario.claim_refs:
        return (*base, ",".join(scenario.claim_refs))
    return (*base, scenario.target_condition.lower()[:48])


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
    cap: VerdictCap = (
        "confirmed"
        if first.verdict_cap == "confirmed" or second.verdict_cap == "confirmed"
        else "potential"
    )
    binding = first.api_binding
    if (
        binding
        and binding.control_check is None
        and second.api_binding
        and second.api_binding.control_check
    ):
        binding = second.api_binding
    return first.model_copy(
        update={
            "claim_refs": tuple(sorted(set(first.claim_refs) | set(second.claim_refs))),
            "block_ids": tuple(sorted(set(first.block_ids) | set(second.block_ids))),
            "verdict_cap": cap,
            "priority": _compute_priority(first.severity, cap),
            "api_binding": binding,
        }
    )


def _filter_not_applicable(
    items: Sequence[NotApplicableItem], index: _ReferenceIndex
) -> tuple[NotApplicableItem, ...]:
    deduped: dict[SubCheck, NotApplicableItem] = {}
    for item in items:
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
            rows.append(
                SubCheckCoverage(
                    category=cat, sub_check=sub, status="covered", scenario_count=counts[sub]
                )
            )
        elif sub in na_map:
            rows.append(
                SubCheckCoverage(
                    category=cat, sub_check=sub, status="not_applicable", reason=na_map[sub]
                )
            )
        else:
            rows.append(SubCheckCoverage(category=cat, sub_check=sub, status="missing"))
    return tuple(rows)


def _build_summary(
    scenarios: tuple[SecurityScenario, ...],
    dropped: list[DroppedScenario],
    coverage: tuple[SubCheckCoverage, ...],
) -> ObjectivesSummary:
    return ObjectivesSummary(
        scenarios_total=len(scenarios),
        t08_access_ownership_exposure=sum(1 for s in scenarios if s.category in _T08_CATEGORIES),
        t09_workflow_business_logic=sum(1 for s in scenarios if s.category in _T09_CATEGORIES),
        confirmed_eligible=sum(1 for s in scenarios if s.verdict_cap == "confirmed"),
        potential_only=sum(1 for s in scenarios if s.verdict_cap == "potential"),
        dropped_total=len(dropped),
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
