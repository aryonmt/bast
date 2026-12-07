"""Stage-8 scenario executor (T12-T13): ordered execution and structured evidence capture."""

from __future__ import annotations

import json
import re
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
from src.modules.execution.s08_state_tracker import (
    collection_segment_for,
    execution_tier,
    matching_detail_get,
    observer_tokens,
    read_snapshot_with_fallback,
    sync_world_after_write,
)
from src.ports.s08_http_client import TargetHttpClient, TargetHttpRequest, TargetHttpResponse

if TYPE_CHECKING:
    from collections.abc import Sequence

    from src.domain.scenarios import SecurityScenario
    from src.domain.system_map import ApiCatalog, ApiOperation, SystemMap
    from src.modules.execution.s08_session_manager import SessionManager
    from src.ports.llm_provider import LlmProvider

DEFAULT_MAX_SCENARIOS = 200
_BODY_PREVIEW_LIMIT = 400
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_HTTP_UNAUTHORIZED = 401
_HTTP_UNPROCESSABLE = 422
_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_DEFAULT_SEVERITY_RANK = 3
_HTTP_CONFLICT = 409
_MAX_CONFLICT_ROTATIONS = 2
_STATE_EVIDENCE_TYPES = frozenset({"state_is", "field_changed"})
_SECRET_FIELD_HINTS = (
    "password",
    "secret",
    "token",
    "credential",
    "api_key",
    "apikey",
    "private_key",
)
_RAW_SECRET_RE = re.compile(
    r'("(?:[^"]*(?:password|secret|token|credential|api_key|apikey|private_key)[^"]*)"'
    r'\s*:\s*")([^"]*)(")',
    re.IGNORECASE,
)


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
    selected_ids = {scn.id for scn in ordered}
    dirty_records: set[tuple[str, str]] = set()
    results = [_execute_one(scn, op_index, deps, dirty_records) for scn in ordered]
    results.extend(
        ScenarioExecutionResult(
            scenario_id=scn.id,
            status="skipped",
            notes="exceeded_max_scenarios",
        )
        for scn in scenarios
        if scn.id not in selected_ids
    )
    return results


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
        if scn.id not in chosen_ids and _is_runnable(scn):
            selected.append(scn)
            chosen_ids.add(scn.id)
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
    return execution_tier(scenario, _primary_operation(scenario, op_index))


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
    dirty_records: set[tuple[str, str]],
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
    return _execute_with_state_rotation(
        scenario, op_index, deps, op=op, accounts=(actor, victim), dirty_records=dirty_records
    )


def _execute_with_state_rotation(
    scenario: SecurityScenario,
    op_index: dict[str, ApiOperation],
    deps: ExecutionDeps,
    *,
    op: ApiOperation,
    accounts: tuple[str, str | None],
    dirty_records: set[tuple[str, str]],
) -> ScenarioExecutionResult:
    actor, victim = accounts
    excluded_ids: set[str] = set()
    excluded_states: set[str] = set()
    last_result: ScenarioExecutionResult | None = None
    attempts = 1 + (_MAX_CONFLICT_ROTATIONS if op.method != "GET" and op.path_params else 0)
    for _ in range(attempts):
        path, target_rec = resolve_path(
            op,
            scenario,
            deps.world,
            actor_account=actor,
            victim_account=victim,
            dirty_records=frozenset(dirty_records),
            excluded_ids=frozenset(excluded_ids),
            excluded_states=frozenset(excluded_states),
        )
        if path is None:
            if last_result is not None:
                return last_result
            return ScenarioExecutionResult(
                scenario_id=scenario.id,
                status="setup_failed",
                actor_account=actor,
                victim_account=victim,
                notes=f"unresolved_path_params:{op.path}",
            )
        result = _run_bound_call(
            scenario,
            op_index,
            deps,
            op=op,
            target=(path, target_rec, actor, victim),
            dirty_records=dirty_records,
        )
        last_result = result
        last_status = result.exchanges[-1].status if result.exchanges else None
        if last_status != _HTTP_CONFLICT or target_rec is None:
            return result
        excluded_ids.add(target_rec.record_id)
        if target_rec.state:
            excluded_states.add(target_rec.state.strip().lower())
    return last_result or ScenarioExecutionResult(scenario_id=scenario.id, status="setup_failed")


def _run_bound_call(
    scenario: SecurityScenario,
    op_index: dict[str, ApiOperation],
    deps: ExecutionDeps,
    *,
    op: ApiOperation,
    target: tuple[str, DiscoveredRecord | None, str, str | None],
    dirty_records: set[tuple[str, str]],
) -> ScenarioExecutionResult:
    path, target_rec, actor, victim = target
    read_path, read_tokens = _baseline_reader(scenario, target_rec, op_index, deps, actor=actor)
    before_state, read_token = (
        read_snapshot_with_fallback(deps.http_client, read_path, read_tokens)
        if read_path is not None and op.method != "GET"
        else (None, read_tokens[0] if read_tokens else None)
    )
    query, body = build_query_and_body(op, scenario, deps.world, llm=deps.llm)
    token = deps.sessions.token_for(actor)
    exchanges: list[HttpExchange] = []

    resp, token = _send_with_refresh(
        deps,
        actor,
        TargetHttpRequest(
            method=op.method, path=path, query=query, json_body=body, bearer_token=token
        ),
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
    if op.method != "GET" and _is_ok(resp):
        sync_world_after_write(
            deps.world.records,
            dirty_records,
            op=op,
            actor=actor,
            target_rec=target_rec,
            resp=resp,
            after_state=after_state,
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
    *,
    actor: str | None = None,
) -> tuple[str | None, tuple[str | None, ...]]:
    if target_rec is None:
        return None, ()
    read_op_id = scenario.required_evidence.baseline_read_op
    observer_role: str | None = None
    for lc in deps.system_map.entity_lifecycles:
        if lc.resource_id == scenario.target_resource:
            read_op_id = read_op_id or lc.read_op
            observer_role = lc.observer_role
            break
    target_col = collection_segment_for(target_rec.path)
    read_op = op_index.get(read_op_id) if read_op_id else None
    bad_col = bool(target_col and read_op and collection_segment_for(read_op.path) != target_col)
    if read_op is None or read_op.method != "GET" or bad_col:
        read_op = matching_detail_get(op_index, target_col)
    if read_op is None:
        return None, ()
    path = _fill_single_param(read_op.path, target_rec.record_id)
    if path is None:
        return None, ()
    tokens = observer_tokens(observer_role, target_rec, actor, deps.sessions)
    return path, tokens


def _fill_single_param(path: str, record_id: str) -> str | None:
    if "{" not in path:
        return path
    params = [seg.strip("{}") for seg in path.split("/") if seg.startswith("{")]
    if len(params) != 1:
        return None
    return path.replace(f"{{{params[0]}}}", record_id)


def _read_snapshot(
    http_client: TargetHttpClient, path: str, token: str | None
) -> dict[str, Any] | None:
    resp = http_client.send(TargetHttpRequest(method="GET", path=path, bearer_token=token))
    if _is_ok(resp) and isinstance(resp.json_data, dict):
        return resp.json_data
    return None


def _send_with_refresh(
    deps: ExecutionDeps, actor: str, request: TargetHttpRequest
) -> tuple[TargetHttpResponse, str | None]:
    resp = deps.http_client.send(request)
    if resp.status == _HTTP_UNAUTHORIZED and request.bearer_token:
        fresh = deps.sessions.refresh_token(actor)
        if fresh:
            retry_req = TargetHttpRequest(
                method=request.method,
                path=request.path,
                query=request.query,
                json_body=request.json_body,
                bearer_token=fresh,
            )
            return deps.http_client.send(retry_req), fresh
    return resp, request.bearer_token


def _is_ok(resp: TargetHttpResponse) -> bool:
    return resp.status is not None and _HTTP_OK_MIN <= resp.status <= _HTTP_OK_MAX


def _sanitize_json_value(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: (
                "***"
                if any(h in str(key).lower() for h in _SECRET_FIELD_HINTS)
                else _sanitize_json_value(val)
            )
            for key, val in value.items()
        }
    if isinstance(value, list):
        return [_sanitize_json_value(item) for item in value]
    return value


def _sanitize_body_preview(resp: TargetHttpResponse) -> str:
    if resp.json_data is not None:
        cleaned = _sanitize_json_value(resp.json_data)
        return json.dumps(cleaned, ensure_ascii=False)[:_BODY_PREVIEW_LIMIT]
    return _RAW_SECRET_RE.sub(r"\1***\3", resp.text)[:_BODY_PREVIEW_LIMIT]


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
        json.dumps(_sanitize_json_value(request_body), ensure_ascii=False)[:_BODY_PREVIEW_LIMIT]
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
        body_preview=_sanitize_body_preview(resp),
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
