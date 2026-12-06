"""Stage-8 scenario executor (T12-T13): ordered execution and structured evidence capture."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.domain.s08_execution import (
    DiscoveredRecord,
    ExecutionStatus,
    HttpExchange,
    ScenarioExecutionResult,
    WorldStateSnapshot,
)
from src.modules.execution.s08_payload_builder import build_query_and_body, resolve_path
from src.ports.s08_http_client import TargetHttpClient, TargetHttpRequest, TargetHttpResponse

if TYPE_CHECKING:
    from collections.abc import Sequence

    from src.domain.scenarios import SecurityScenario
    from src.domain.system_map import ApiCatalog, ApiOperation, SystemMap
    from src.modules.execution.s08_session_manager import SessionManager
    from src.ports.llm_provider import LlmProvider

DEFAULT_MAX_SCENARIOS = 120
_BODY_PREVIEW_LIMIT = 2000
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_HTTP_UNPROCESSABLE = 422
_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_DEFAULT_SEVERITY_RANK = 3
_TIER_GET = 0
_TIER_MUTATE = 1
_TIER_ACCOUNT = 2
_TIER_OTHER = 3
_ACCOUNT_MUTATION_HINTS = ("/me", "/profile", "/users", "/password")
_STATE_EVIDENCE_TYPES = frozenset({"state_is", "field_changed"})
_SECRET_FIELD_HINTS = ("password", "secret", "token", "credential")


@dataclass(frozen=True, slots=True)
class ExecutionDeps:
    """Shared dependencies for executing stage-7 scenarios in one run."""

    catalog: ApiCatalog
    system_map: SystemMap
    sessions: SessionManager
    world: WorldStateSnapshot
    http_client: TargetHttpClient
    llm: LlmProvider | None = None


def execute_scenarios(
    scenarios: Sequence[SecurityScenario],
    deps: ExecutionDeps,
    *,
    max_scenarios: int = DEFAULT_MAX_SCENARIOS,
) -> list[ScenarioExecutionResult]:
    """Order, bound and execute stage-7 scenarios through the safety HTTP client."""
    op_index = {op.operation_id: op for op in deps.catalog.operations}
    ordered = _select_and_order_scenarios(scenarios, op_index, max_scenarios=max_scenarios)
    return [_execute_one(scn, op_index, deps) for scn in ordered]


def _select_and_order_scenarios(
    scenarios: Sequence[SecurityScenario],
    op_index: dict[str, ApiOperation],
    *,
    max_scenarios: int,
) -> list[SecurityScenario]:
    by_sev = sorted(
        scenarios,
        key=lambda s: (_SEVERITY_RANK.get(s.severity, _DEFAULT_SEVERITY_RANK), s.id),
    )
    selected: list[SecurityScenario] = []
    seen_subs: set[str] = set()
    for scn in by_sev:
        if len(selected) >= max_scenarios:
            break
        if scn.sub_check not in seen_subs and _is_runnable(scn):
            selected.append(scn)
            seen_subs.add(scn.sub_check)
    chosen_ids = {s.id for s in selected}
    for scn in by_sev:
        if len(selected) >= max_scenarios:
            break
        if scn.id not in chosen_ids:
            selected.append(scn)
            chosen_ids.add(scn.id)
    return sorted(selected, key=lambda s: (_execution_tier(s, op_index), s.id))


def _is_runnable(scenario: SecurityScenario) -> bool:
    binding = scenario.api_binding
    return binding is not None and binding.binding_status == "bound" and bool(binding.operation_ids)


def _execution_tier(scenario: SecurityScenario, op_index: dict[str, ApiOperation]) -> int:
    op = _primary_operation(scenario, op_index)
    if op is None:
        return _TIER_OTHER
    if op.method == "GET":
        return _TIER_GET
    if any(hint in op.path.lower() for hint in _ACCOUNT_MUTATION_HINTS):
        return _TIER_ACCOUNT
    return _TIER_MUTATE


def _primary_operation(
    scenario: SecurityScenario, op_index: dict[str, ApiOperation]
) -> ApiOperation | None:
    binding = scenario.api_binding
    if binding is None:
        return None
    for op_id in binding.operation_ids:
        if op_id in op_index:
            return op_index[op_id]
    return None


def _execute_one(
    scenario: SecurityScenario,
    op_index: dict[str, ApiOperation],
    deps: ExecutionDeps,
) -> ScenarioExecutionResult:
    binding = scenario.api_binding
    if binding is None or binding.binding_status != "bound":
        reason = binding.binding_status if binding else "no_api_binding"
        return ScenarioExecutionResult(
            scenario_id=scenario.id, status="skipped", notes=f"binding:{reason}"
        )
    op = _primary_operation(scenario, op_index)
    if op is None:
        return ScenarioExecutionResult(
            scenario_id=scenario.id, status="skipped", notes="operation_not_in_catalog"
        )
    actor, victim = _resolve_accounts(scenario, deps.sessions)
    if actor is None:
        return ScenarioExecutionResult(
            scenario_id=scenario.id, status="setup_failed", notes="no_authenticated_actor"
        )
    path, target_rec = resolve_path(
        op, scenario, deps.world, actor_account=actor, victim_account=victim
    )
    if path is None:
        return ScenarioExecutionResult(
            scenario_id=scenario.id,
            status="setup_failed",
            actor_account=actor,
            victim_account=victim,
            notes=f"unresolved_path_params:{op.path}",
        )
    return _run_bound_call(
        scenario,
        op_index,
        deps,
        op=op,
        target=(path, target_rec, actor, victim),
    )


def _run_bound_call(
    scenario: SecurityScenario,
    op_index: dict[str, ApiOperation],
    deps: ExecutionDeps,
    *,
    op: ApiOperation,
    target: tuple[str, DiscoveredRecord | None, str, str | None],
) -> ScenarioExecutionResult:
    path, target_rec, actor, victim = target
    read_path, read_token = _baseline_reader(scenario, target_rec, op_index, deps)
    before_state = (
        _read_snapshot(deps.http_client, read_path, read_token)
        if read_path is not None and op.method != "GET"
        else None
    )
    query, body = build_query_and_body(op, scenario, deps.world, llm=deps.llm)
    token = deps.sessions.token_for(actor)
    exchanges: list[HttpExchange] = []

    resp = deps.http_client.send(
        TargetHttpRequest(
            method=op.method, path=path, query=query, json_body=body, bearer_token=token
        )
    )
    exchanges.append(
        _to_exchange(op.method, path=path, query=query, account=actor, resp=resp, request_body=body)
    )

    if resp.status == _HTTP_UNPROCESSABLE and deps.llm is not None and op.request_body_fields:
        query, body = build_query_and_body(
            op,
            scenario,
            deps.world,
            llm=deps.llm,
            validation_error=resp.text,
            previous_body=body,
        )
        resp = deps.http_client.send(
            TargetHttpRequest(
                method=op.method, path=path, query=query, json_body=body, bearer_token=token
            )
        )
        exchanges.append(
            _to_exchange(
                op.method, path=path, query=query, account=actor, resp=resp, request_body=body
            )
        )

    if scenario.sub_check == "repeat_sensitive_op" and _is_ok(resp):
        repeat_resp = deps.http_client.send(
            TargetHttpRequest(
                method=op.method, path=path, query=query, json_body=body, bearer_token=token
            )
        )
        exchanges.append(
            _to_exchange(
                op.method,
                path=path,
                query=query,
                account=actor,
                resp=repeat_resp,
                request_body=body,
            )
        )

    after_state = _capture_after_state(
        scenario, deps.http_client, op=op, resp=resp, baseline=(read_path, read_token, before_state)
    )
    return ScenarioExecutionResult(
        scenario_id=scenario.id,
        status=_classify_result(exchanges),
        actor_account=actor,
        victim_account=victim,
        exchanges=exchanges,
        before_state=before_state,
        after_state=after_state,
    )


def _capture_after_state(
    scenario: SecurityScenario,
    http_client: TargetHttpClient,
    *,
    op: ApiOperation,
    resp: TargetHttpResponse,
    baseline: tuple[str | None, str | None, dict[str, Any] | None],
) -> dict[str, Any] | None:
    read_path, read_token, before_state = baseline
    wants_after = (
        before_state is not None
        or scenario.required_evidence.evidence_type in _STATE_EVIDENCE_TYPES
    )
    if read_path is not None and op.method != "GET" and _is_ok(resp) and wants_after:
        return _read_snapshot(http_client, read_path, read_token)
    return None


def _resolve_accounts(
    scenario: SecurityScenario, sessions: SessionManager
) -> tuple[str | None, str | None]:
    binding = scenario.api_binding
    actor: str | None = None
    victim: str | None = None
    if binding is not None:
        if binding.attacker_account and sessions.token_for(binding.attacker_account):
            actor = binding.attacker_account
        else:
            actor = next((u for u in binding.account_usernames if sessions.token_for(u)), None)
        if binding.victim_account and sessions.token_for(binding.victim_account):
            victim = binding.victim_account
        else:
            victim = next((u for u in binding.victim_account_usernames if u != actor), None)
    if actor is None:
        role_actor, role_victim = sessions.actor_and_victim(scenario.actor_role)
        actor = role_actor
        victim = victim or role_victim
    if victim is None and scenario.category == "B":
        _, role_victim = sessions.actor_and_victim(scenario.actor_role)
        if role_victim and role_victim != actor:
            victim = role_victim
    return actor, victim


def _baseline_reader(
    scenario: SecurityScenario,
    target_rec: DiscoveredRecord | None,
    op_index: dict[str, ApiOperation],
    deps: ExecutionDeps,
) -> tuple[str | None, str | None]:
    if target_rec is None:
        return None, None
    read_op_id = scenario.required_evidence.baseline_read_op
    observer_role: str | None = None
    for lc in deps.system_map.entity_lifecycles:
        if lc.resource_id == scenario.target_resource:
            read_op_id = read_op_id or lc.read_op
            observer_role = lc.observer_role
            break
    if not read_op_id or read_op_id not in op_index:
        return None, None
    read_op = op_index[read_op_id]
    if read_op.method != "GET":
        return None, None
    path = _fill_single_param(read_op.path, target_rec.record_id)
    if path is None:
        return None, None
    token = _observer_token(observer_role, target_rec.account, deps.sessions)
    return path, token


def _fill_single_param(path: str, record_id: str) -> str | None:
    if "{" not in path:
        return path
    params = [seg.strip("{}") for seg in path.split("/") if seg.startswith("{")]
    if len(params) != 1:
        return None
    return path.replace(f"{{{params[0]}}}", record_id)


def _observer_token(
    observer_role: str | None, fallback_account: str, sessions: SessionManager
) -> str | None:
    if observer_role:
        obs_accounts = sessions.accounts_for_role(observer_role)
        if obs_accounts:
            return sessions.token_for(obs_accounts[0])
    return sessions.token_for(fallback_account) if fallback_account else None


def _read_snapshot(
    http_client: TargetHttpClient, path: str, token: str | None
) -> dict[str, Any] | None:
    resp = http_client.send(TargetHttpRequest(method="GET", path=path, bearer_token=token))
    if _is_ok(resp) and isinstance(resp.json_data, dict):
        return resp.json_data
    return None


def _is_ok(resp: TargetHttpResponse) -> bool:
    return resp.status is not None and _HTTP_OK_MIN <= resp.status <= _HTTP_OK_MAX


def _sanitize_request_body(body: dict[str, Any]) -> dict[str, Any]:
    return {
        key: "***" if any(h in key.lower() for h in _SECRET_FIELD_HINTS) else value
        for key, value in body.items()
    }


def _to_exchange(
    method: str,
    *,
    path: str,
    query: dict[str, str],
    account: str,
    resp: TargetHttpResponse,
    request_body: dict[str, Any] | None = None,
) -> HttpExchange:
    req_preview = (
        json.dumps(_sanitize_request_body(request_body), ensure_ascii=False)[:_BODY_PREVIEW_LIMIT]
        if request_body is not None
        else ""
    )
    return HttpExchange(
        method=method,
        path=path,
        query=query,
        request_body_preview=req_preview,
        account=account,
        status=resp.status,
        content_type=resp.content_type,
        body_preview=resp.text[:_BODY_PREVIEW_LIMIT],
        blocked_by_safety=resp.blocked_reason,
        error=resp.error,
        duration_ms=resp.duration_ms,
    )


def _classify_result(exchanges: list[HttpExchange]) -> ExecutionStatus:
    if any(ex.blocked_by_safety for ex in exchanges):
        return "blocked_by_safety"
    if all(ex.error for ex in exchanges):
        return "error"
    return "executed"
