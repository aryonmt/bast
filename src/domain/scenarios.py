"""Domain contracts for stage 7: security scenarios, 17-check taxonomy and coverage (T07-T10).

LLM-facing draft models use ``list[...]`` fields so Gemini's ``responseJsonSchema`` receives
standard JSON Schema arrays and ``adapters/llm/answers.py`` can salvage valid items.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ScenarioCategory = Literal["A", "B", "C", "D", "E"]

SubCheck = Literal[
    # A) Access control & privilege boundaries (T08)
    "out_of_scope_action",
    "privilege_escalation",
    "admin_by_regular_user",
    # B) Ownership & IDOR / BOLA (T08)
    "idor_read_others",
    "idor_modify_others",
    "direct_id_access",
    # C) Workflow abuse (T09)
    "skip_mandatory_step",
    "out_of_order_action",
    "post_reject_cancel_action",
    "unauthorized_final_approval",
    # D) Business logic abuse (T09)
    "limit_violation",
    "repeat_sensitive_op",
    "invalid_state_via_calls",
    "role_state_abuse",
    # E) Sensitive data exposure (T08)
    "confidential_unauthorized_read",
    "excessive_data_exposure",
    "alternate_path_leak",
]

EvidenceType = Literal[
    "body_has_marker",
    "field_changed",
    "state_is",
    "counter_gt",
    "field_value_present",
]
SourceKind = Literal[
    "matrix_claim",
    "rule_candidate",
    "explicit_principle",
    "implicit_principle",
]
Severity = Literal["critical", "high", "medium", "low"]
Priority = Literal["P1", "P2", "P3"]
RunLevel = Literal["pr", "qa", "pre_release"]
BindingStatus = Literal["bound", "partial", "unmapped", "policy_blocked"]

CATEGORY_LABELS: dict[ScenarioCategory, str] = {
    "A": "الف) کنترل دسترسی و سطح اختیارات",
    "B": "ب) مالکیت اطلاعات و IDOR / BOLA",
    "C": "ج) دور زدن گردش کار (Workflow Abuse)",
    "D": "د) سوءاستفاده از قواعد کسب‌وکار (Business Logic Abuse)",
    "E": "هـ) افشای اطلاعات حساس",
}

SUB_CHECK_CATEGORY: dict[SubCheck, ScenarioCategory] = {
    "out_of_scope_action": "A",
    "privilege_escalation": "A",
    "admin_by_regular_user": "A",
    "idor_read_others": "B",
    "idor_modify_others": "B",
    "direct_id_access": "B",
    "skip_mandatory_step": "C",
    "out_of_order_action": "C",
    "post_reject_cancel_action": "C",
    "unauthorized_final_approval": "C",
    "limit_violation": "D",
    "repeat_sensitive_op": "D",
    "invalid_state_via_calls": "D",
    "role_state_abuse": "D",
    "confidential_unauthorized_read": "E",
    "excessive_data_exposure": "E",
    "alternate_path_leak": "E",
}

ALL_SUB_CHECKS: tuple[SubCheck, ...] = tuple(SUB_CHECK_CATEGORY.keys())

IMPLICIT_PRINCIPLES: tuple[str, ...] = (
    "separation_of_duties",
    "no_limit_bypass_by_split_or_repeat",
    "post_final_state_immutability",
    "single_use_enforcement",
    "ownership_integrity",
)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RequiredEvidence(_Frozen):
    """Hard machine-checkable evidence required by stages 8 and 9 to prove a breach."""

    evidence_type: EvidenceType
    description: str = Field(min_length=1)
    field_path: str | None = None
    expected_value: str | None = None
    marker_pattern: str | None = None
    baseline_read_op: str | None = None


class ControlCheck(_Frozen):
    """Positive control step verifying the target operation works for an authorized actor."""

    role: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    expect_status: list[int] = Field(default_factory=lambda: [200])
    expect_effect: str = ""


class ApiBinding(_Frozen):
    """Optional API-level binding populated when stage-6 ``system_map.json`` is available."""

    operation_ids: list[str] = Field(default_factory=list)
    account_usernames: list[str] = Field(default_factory=list)
    attacker_account: str | None = None
    victim_account: str | None = None
    victim_account_usernames: list[str] = Field(default_factory=list)
    binding_status: BindingStatus = "unmapped"
    control_check: ControlCheck | None = None
    notes: str = ""


class ScenarioDraft(_Frozen):
    """One LLM-proposed security scenario before deterministic stage-7 validation."""

    category: ScenarioCategory
    sub_check: SubCheck
    title: str = Field(min_length=1)
    source_kind: SourceKind = "matrix_claim"
    claim_refs: list[str] = Field(default_factory=list)
    block_ids: list[str] = Field(default_factory=list)
    principle_ref: str | None = None
    actor_role: str = Field(min_length=1)
    victim_role: str | None = None
    target_resource: str = Field(min_length=1)
    target_action: str = Field(min_length=1)
    target_condition: str = ""
    preconditions: list[str] = Field(default_factory=list)
    attack_steps: list[str] = Field(default_factory=list)
    expected_behavior: str = Field(min_length=1)
    required_evidence: RequiredEvidence
    suggested_operation_ids: list[str] = Field(default_factory=list)


class NotApplicableItem(_Frozen):
    """Explicit record explaining why a sub-check does not apply to this document."""

    category: ScenarioCategory
    sub_check: SubCheck
    reason: str = Field(min_length=1)
    block_ids: list[str] = Field(default_factory=list)


class ScenarioBatchDraft(_Frozen):
    """Structured LLM response schema for one stage-7 generation slice."""

    scenarios: list[ScenarioDraft] = Field(default_factory=list)
    not_applicable: list[NotApplicableItem] = Field(default_factory=list)


class SecurityScenario(_Frozen):
    """Validated, prioritized, system-agnostic security scenario (T07-T10)."""

    id: str = Field(min_length=1)
    category: ScenarioCategory
    sub_check: SubCheck
    title: str = Field(min_length=1)
    source_kind: SourceKind
    claim_refs: tuple[str, ...] = ()
    block_ids: tuple[str, ...] = ()
    principle_ref: str | None = None
    actor_role: str = Field(min_length=1)
    victim_role: str | None = None
    target_resource: str = Field(min_length=1)
    target_action: str = Field(min_length=1)
    target_condition: str = ""
    preconditions: tuple[str, ...] = ()
    attack_steps: tuple[str, ...] = ()
    expected_behavior: str = Field(min_length=1)
    required_evidence: RequiredEvidence
    severity: Severity = "medium"
    priority: Priority = "P2"
    run_levels: tuple[RunLevel, ...] = ("qa",)
    api_binding: ApiBinding | None = None


class DroppedScenario(_Frozen):
    """Audit record of a model-proposed scenario rejected by deterministic T10 checks."""

    title: str
    category: ScenarioCategory
    sub_check: SubCheck
    reason: str = Field(min_length=1)


class SubCheckCoverage(_Frozen):
    """Coverage status of one of the 17 SOW security sub-checks."""

    category: ScenarioCategory
    sub_check: SubCheck
    status: Literal["covered", "not_applicable", "missing"]
    scenario_count: int = 0
    reason: str = ""


class UncoveredClaim(_Frozen):
    """Matrix claim that no validated scenario references."""

    claim_id: str = Field(min_length=1)
    resource_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    effect: str = ""


class ObjectivesSummary(_Frozen):
    """High-level counts summarizing stage-7 scenario generation and coverage."""

    scenarios_total: int = 0
    t08_access_ownership_exposure: int = 0
    t09_workflow_business_logic: int = 0
    dropped_total: int = 0
    bound_to_api: int = 0
    policy_blocked: int = 0
    sub_checks_covered: int = 0
    sub_checks_not_applicable: int = 0
    sub_checks_missing: int = 0
    claims_total: int = 0
    claims_uncovered: int = 0


class ObjectivesArtifact(_Frozen):
    """Final validated ``objectives.json`` written by stage 7 (``s07_objectives``)."""

    schema_version: str = "1.0"
    run_id: str = Field(min_length=1)
    document_hash: str = Field(min_length=1)
    snapshot_id: str = Field(min_length=1)
    system_map_hash: str | None = None
    scenarios: tuple[SecurityScenario, ...] = ()
    not_applicable: tuple[NotApplicableItem, ...] = ()
    dropped_scenarios: tuple[DroppedScenario, ...] = ()
    coverage: tuple[SubCheckCoverage, ...] = ()
    uncovered_claims: tuple[UncoveredClaim, ...] = ()
    summary: ObjectivesSummary = Field(default_factory=ObjectivesSummary)
