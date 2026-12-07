"""Stage-8 request builder: path resolution, OpenAPI payload synthesis and 422 repair."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from src.ports.llm_provider import LlmError, LlmRequest

if TYPE_CHECKING:
    from src.domain.s08_execution import DiscoveredRecord, WorldStateSnapshot
    from src.domain.scenarios import SecurityScenario
    from src.domain.system_map import ApiOperation
    from src.ports.llm_provider import LlmProvider

_PATH_PARAM_RE = re.compile(r"\{([^}]+)\}")
_MAX_WORLD_SAMPLE = 25
_MIN_NESTED_PARAMS = 2
_FINAL_STATES = frozenset({"rejected", "cancelled", "closed", "paid", "approved"})
_EARLY_STATES = frozenset({"draft", "pending", "pending_review", "submitted", "open"})
_PAYLOAD_SYSTEM_PROMPT = (
    "You are an API QA test-case request builder. Given one OpenAPI operation schema, a "
    "business-rule compliance test scenario, and real seeded record IDs from the test database, "
    "return a JSON object with valid `query` parameters and `json_body` (if the operation expects "
    "a request body) matching the OpenAPI schema so the QA runner can verify whether the API "
    "enforces the business rule. ONLY use real IDs from `world_state_sample` (never invent fake "
    "IDs like 101/999) and ONLY use exact field names and valid enum values from the schema. "
    "Return null for json_body when the operation does not accept a body. "
    "If `previous_422_error` and `previous_request_body` are supplied, fix the rejected field "
    "using valid schema/enum values or omit optional rejected fields while preserving the test."
)


class RequestPlanDraft(BaseModel):
    """Structured LLM output for filling one OpenAPI operation's query and JSON body."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    query: dict[str, str] = Field(default_factory=dict)
    json_body: dict[str, Any] | None = None


def resolve_path(  # noqa: PLR0913 - explicit path-resolution & state-rotation context
    operation: ApiOperation,
    scenario: SecurityScenario,
    world: WorldStateSnapshot,
    *,
    actor_account: str | None,
    victim_account: str | None,
    dirty_records: frozenset[tuple[str, str]] = frozenset(),
    excluded_ids: frozenset[str] = frozenset(),
    excluded_states: frozenset[str] = frozenset(),
) -> tuple[str | None, DiscoveredRecord | None]:
    """Fill all ``{param}`` placeholders in ``operation.path`` from discovered world records."""
    params = _PATH_PARAM_RE.findall(operation.path)
    if not params:
        return operation.path, None
    chosen: DiscoveredRecord | None = None
    resolved = operation.path
    total_params = len(params)
    for idx, param in enumerate(params):
        parent_seg = _parent_collection_segment(operation.path, param)
        record = _pick_record_for_param(
            param,
            parent_segment=parent_seg,
            scenario=scenario,
            world=world,
            actor_account=actor_account,
            victim_account=victim_account,
            prefer_actor_parent=(
                scenario.category == "B" and total_params >= _MIN_NESTED_PARAMS and idx == 0
            ),
            dirty_records=dirty_records,
            excluded_ids=excluded_ids if idx == total_params - 1 else frozenset(),
            excluded_states=excluded_states if idx == total_params - 1 else frozenset(),
        )
        if record is None:
            field_val = _value_from_world_fields(world, param)
            if field_val is None:
                return None, None
            resolved = resolved.replace(f"{{{param}}}", field_val)
            continue
        chosen = chosen or record
        resolved = resolved.replace(f"{{{param}}}", record.record_id)
    return resolved, chosen


def build_query_and_body(
    operation: ApiOperation,
    scenario: SecurityScenario,
    world: WorldStateSnapshot,
    *,
    llm: LlmProvider | None = None,
    validation_error: str | None = None,
    previous_body: dict[str, Any] | None = None,
) -> tuple[dict[str, str], dict[str, Any] | None]:
    """Build query parameters and JSON body for one bound operation (0 LLM calls when unneeded)."""
    has_required_query = any(p.required for p in operation.query_params)
    needs_body = bool(operation.request_body_fields) or operation.method in {"POST", "PUT", "PATCH"}
    if not operation.request_body_fields and not has_required_query:
        return {}, None
    if llm is not None:
        draft = _llm_request_plan(
            llm,
            operation=operation,
            scenario=scenario,
            world=world,
            validation_error=validation_error,
            previous_body=previous_body,
        )
        if draft is not None:
            body = draft.json_body if needs_body else None
            return draft.query, body
    return _default_query(operation), _default_body(operation)


def _account_owner_map(world: WorldStateSnapshot) -> dict[str, str]:
    by_op_acct: dict[tuple[str, str], set[str]] = {}
    for rec in world.records:
        if rec.account and rec.owner and rec.owner.isdigit():
            by_op_acct.setdefault((rec.operation_id, rec.account), set()).add(rec.owner)
    mapping: dict[str, str] = {}
    for (op_id, acct), owners in by_op_acct.items():
        if len(owners) == 1 and acct not in mapping:
            other_owners = {
                o
                for (oid, other_acct), vals in by_op_acct.items()
                if oid == op_id and other_acct != acct
                for o in vals
            }
            only_owner = next(iter(owners))
            if other_owners and only_owner not in other_owners:
                mapping[acct] = only_owner
    return mapping


def _parent_collection_segment(path: str, param: str) -> str:
    segments = [seg for seg in path.split("/") if seg]
    placeholder = f"{{{param}}}"
    for idx, seg in enumerate(segments):
        if seg == placeholder and idx > 0 and not segments[idx - 1].startswith("{"):
            return segments[idx - 1].lower()
    return ""


def _value_from_world_fields(world: WorldStateSnapshot, param: str) -> str | None:
    key_lower = param.lower()
    for rec in world.records:
        for field_name, value in rec.summary_fields.items():
            if (
                field_name.lower() == key_lower
                and isinstance(value, (str, int))
                and not isinstance(value, bool)
                and str(value)
            ):
                return str(value)
    return None


def _pick_record_for_param(  # noqa: PLR0913 - explicit path-resolution context
    param: str,
    *,
    parent_segment: str,
    scenario: SecurityScenario,
    world: WorldStateSnapshot,
    actor_account: str | None,
    victim_account: str | None,
    prefer_actor_parent: bool = False,
    dirty_records: frozenset[tuple[str, str]] = frozenset(),
    excluded_ids: frozenset[str] = frozenset(),
    excluded_states: frozenset[str] = frozenset(),
) -> DiscoveredRecord | None:
    stem = _param_stem(param)
    candidates = [
        r
        for r in world.records
        if _matches_collection(r, stem, parent_segment) and r.record_id not in excluded_ids
    ]
    if not candidates:
        return None
    effective_dirty = frozenset() if scenario.sub_check == "repeat_sensitive_op" else dirty_records
    candidates = _narrow_candidates(
        candidates, parent_segment, dirty_records=effective_dirty, excluded_states=excluded_states
    )
    owner_map = _account_owner_map(world)
    prioritized = _prefer_by_scenario(
        candidates,
        scenario=scenario,
        actor_owner=owner_map.get(actor_account or "", actor_account),
        victim_owner=owner_map.get(victim_account or "", victim_account),
        prefer_actor_parent=prefer_actor_parent,
    )
    return prioritized[0]


def _narrow_candidates(
    candidates: list[DiscoveredRecord],
    parent_segment: str,
    *,
    dirty_records: frozenset[tuple[str, str]],
    excluded_states: frozenset[str],
) -> list[DiscoveredRecord]:
    if excluded_states:
        alt = [r for r in candidates if (r.state or "").strip().lower() not in excluded_states]
        if alt:
            candidates = alt
    if dirty_records:
        clean = [r for r in candidates if (parent_segment, r.record_id) not in dirty_records]
        if clean:
            candidates = clean
    return candidates


def _prefer_by_ownership(
    candidates: list[DiscoveredRecord],
    *,
    actor_owner: str | None,
    victim_owner: str | None,
) -> list[DiscoveredRecord] | None:
    if victim_owner:
        victim_hits = [r for r in candidates if victim_owner in (r.account, r.owner or "")]
        if victim_hits:
            return victim_hits
    if actor_owner:
        other_hits = [r for r in candidates if r.owner and r.owner != actor_owner]
        if other_hits:
            return other_hits
    return None


def _filter_by_state_precondition(
    candidates: list[DiscoveredRecord], scenario: SecurityScenario
) -> list[DiscoveredRecord]:
    target_val = (scenario.required_evidence.expected_value or "").strip().lower()
    if target_val and scenario.required_evidence.evidence_type == "state_is":
        not_yet = [r for r in candidates if (r.state or "").strip().lower() != target_val]
        if not_yet:
            candidates = not_yet
    precond_text = " ".join(
        [*scenario.preconditions, scenario.target_condition or "", scenario.title]
    ).lower()
    if precond_text:
        state_hits = [r for r in candidates if r.state and r.state.lower() in precond_text]
        if state_hits:
            return state_hits
    if scenario.sub_check == "post_reject_cancel_action":
        final_hits = [r for r in candidates if (r.state or "").lower() in _FINAL_STATES]
        if final_hits:
            return final_hits
    if scenario.sub_check in {"skip_mandatory_step", "out_of_order_action"}:
        early_hits = [r for r in candidates if (r.state or "").lower() in _EARLY_STATES]
        if early_hits:
            return early_hits
    return candidates


def _prefer_by_scenario(
    candidates: list[DiscoveredRecord],
    *,
    scenario: SecurityScenario,
    actor_owner: str | None,
    victim_owner: str | None,
    prefer_actor_parent: bool = False,
) -> list[DiscoveredRecord]:
    if prefer_actor_parent and actor_owner:
        own_parent = [r for r in candidates if actor_owner in (r.account, r.owner or "")]
        if own_parent:
            return own_parent
    if scenario.category == "B":
        owned = _prefer_by_ownership(candidates, actor_owner=actor_owner, victim_owner=victim_owner)
        return _filter_by_state_precondition(owned or candidates, scenario)
    candidates = _filter_by_state_precondition(candidates, scenario)
    if (
        scenario.category in {"C", "D", "E"}
        and actor_owner
        and (scenario.sub_check == "repeat_sensitive_op" or not victim_owner)
    ):
        own_hits = [r for r in candidates if actor_owner in (r.account, r.owner or "")]
        if own_hits:
            return own_hits
    return candidates


def _param_stem(param: str) -> str:
    lower = param.lower()
    if lower.endswith("_id"):
        return lower[:-3]
    return lower


def _matches_collection(record: DiscoveredRecord, stem: str, parent_segment: str) -> bool:
    if parent_segment:
        rec_segs = [seg.lower() for seg in record.path.split("/") if seg]
        if rec_segs and rec_segs[-1] == parent_segment:
            return True
    if stem in {"id", ""}:
        return True
    haystack = f"{record.path} {record.operation_id}".lower()
    plural = f"{stem[:-1]}ies" if stem.endswith("y") else f"{stem}s"
    return stem in haystack or plural in haystack


def _llm_request_plan(
    llm: LlmProvider,
    *,
    operation: ApiOperation,
    scenario: SecurityScenario,
    world: WorldStateSnapshot,
    validation_error: str | None,
    previous_body: dict[str, Any] | None,
) -> RequestPlanDraft | None:
    payload: dict[str, Any] = {
        "scenario": {
            "id": scenario.id,
            "category": scenario.category,
            "sub_check": scenario.sub_check,
            "title": scenario.title,
            "preconditions": list(scenario.preconditions),
            "attack_steps": list(scenario.attack_steps),
            "target_condition": scenario.target_condition,
        },
        "operation": {
            "operation_id": operation.operation_id,
            "method": operation.method,
            "path": operation.path,
            "query_parameters": [
                {"name": p.name, "required": p.required, "type": p.schema_type}
                for p in operation.query_params
            ],
            "request_fields": [
                {"name": f.name, "required": f.required, "type": f.schema_type}
                for f in operation.request_body_fields
            ],
        },
        "world_state_records": [
            {
                "path": r.path,
                "id": r.record_id,
                "owner": r.owner,
                "state": r.state,
                "fields": r.summary_fields,
            }
            for r in world.records[:_MAX_WORLD_SAMPLE]
        ],
    }
    if validation_error:
        payload["previous_422_error"] = validation_error[:500]
    if previous_body is not None:
        payload["previous_request_body"] = previous_body
    try:
        resp = llm.generate_structured(
            LlmRequest(
                system_prompt=_PAYLOAD_SYSTEM_PROMPT,
                user_prompt=json.dumps(payload, ensure_ascii=False),
                response_schema=RequestPlanDraft,
                temperature=0.0,
                purpose="stage8_request_plan",
                call_ref=f"s08/{scenario.id}",
            )
        )
    except LlmError:
        return None
    return resp.parsed


def _default_query(operation: ApiOperation) -> dict[str, str]:
    query: dict[str, str] = {}
    for param in operation.query_params:
        if param.required:
            query[param.name] = "1" if param.schema_type in {"integer", "number"} else "test"
    return query


def _default_body(operation: ApiOperation) -> dict[str, Any] | None:
    if not operation.request_body_fields:
        return None
    body: dict[str, Any] = {}
    for field in operation.request_body_fields:
        if not field.required:
            continue
        if field.schema_type == "integer":
            body[field.name] = 1
        elif field.schema_type == "number":
            body[field.name] = 1.0
        elif field.schema_type == "boolean":
            body[field.name] = True
        else:
            body[field.name] = "test"
    return body or None
