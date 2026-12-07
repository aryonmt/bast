"""Stage-8 execution ordering, snapshot fallback reads, and live world-state sync."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from src.domain.s08_execution import DiscoveredRecord
from src.ports.s08_http_client import TargetHttpRequest

if TYPE_CHECKING:
    from src.domain.scenarios import SecurityScenario
    from src.domain.system_map import ApiOperation
    from src.modules.execution.s08_session_manager import SessionManager
    from src.ports.s08_http_client import TargetHttpClient, TargetHttpResponse

_TIER_GET = 0
_TIER_CREATE = 1
_TIER_AUTHZ_PROBE = 2
_TIER_ADDITIVE_EDIT = 3
_TIER_TRANSITION = 4
_TIER_TERMINAL = 5
_TIER_ACCOUNT = 6
_TIER_OTHER = 7
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_ACCOUNT_MUTATION_SEGMENTS = frozenset({"me", "profile", "users", "password"})
_WORKFLOW_PRECOND_CHECKS = frozenset(
    {"skip_mandatory_step", "out_of_order_action", "post_reject_cancel_action"}
)
_TERMINAL_ACTION_RE = re.compile(
    r"(?:^|/)(?:cancel|close|force[-_]?close|reject|revoke|"
    r"withdraw|archive|deactivate|delete|reset|wipe|seed|truncate|drop)(?:/|$)",
    re.IGNORECASE,
)
_STATE_KEYS = ("status", "state", "stage", "phase")
_SCALAR_SUMMARY_LIMIT = 8


def execution_tier(scenario: SecurityScenario, op: ApiOperation | None) -> int:
    """Order scenarios: reads -> creates -> authz -> edits -> transitions -> terminal -> account."""
    if op is None:
        return _TIER_OTHER
    if op.method in {"GET", "HEAD"}:
        return _TIER_GET
    segments = {seg.lower() for seg in op.path.split("/") if seg}
    if scenario.sub_check == "privilege_escalation" or bool(segments & _ACCOUNT_MUTATION_SEGMENTS):
        return _TIER_ACCOUNT
    if op.method == "DELETE" or bool(_TERMINAL_ACTION_RE.search(op.path)):
        return _TIER_TERMINAL
    return _write_tier(scenario, op)


def _write_tier(scenario: SecurityScenario, op: ApiOperation) -> int:
    if op.method == "POST" and "{" not in op.path:
        return _TIER_CREATE
    if scenario.category == "A":
        return _TIER_AUTHZ_PROBE
    if op.method in {"PATCH", "PUT"} or scenario.sub_check in _WORKFLOW_PRECOND_CHECKS:
        return _TIER_ADDITIVE_EDIT
    return _TIER_TRANSITION


def collection_segment_for(path: str) -> str:
    """Return the first non-version resource collection segment of a path."""
    for seg in path.split("/"):
        low = seg.strip().lower()
        if not low or low.startswith("{") or low in {"api", "v1", "v2", "v3", "portal"}:
            continue
        return low
    return ""


def read_snapshot_with_fallback(
    http_client: TargetHttpClient,
    path: str,
    tokens: tuple[str | None, ...],
) -> tuple[dict[str, Any] | None, str | None]:
    """Read a JSON object snapshot trying candidate bearer tokens until one succeeds."""
    for token in tokens:
        resp = http_client.send(TargetHttpRequest(method="GET", path=path, bearer_token=token))
        if (
            resp.status is not None
            and _HTTP_OK_MIN <= resp.status <= _HTTP_OK_MAX
            and isinstance(resp.json_data, dict)
        ):
            return resp.json_data, token
    return None, tokens[0] if tokens else None


def sync_world_after_write(  # noqa: PLR0913 - explicit write-sync context
    world_records: list[DiscoveredRecord],
    dirty_records: set[tuple[str, str]],
    *,
    op: ApiOperation,
    actor: str,
    target_rec: DiscoveredRecord | None,
    resp: TargetHttpResponse,
    after_state: dict[str, Any] | None,
) -> None:
    """Update in-memory world_state and dirty_records after a 2xx mutating response."""
    payload = after_state or (resp.json_data if isinstance(resp.json_data, dict) else None)
    col = collection_segment_for(op.path)
    if resp.status == 201 and isinstance(resp.json_data, dict):  # noqa: PLR2004 - HTTP 201 Created
        created = resp.json_data
        rec_id = _extract_id(created)
        if rec_id is not None:
            world_records.append(
                DiscoveredRecord(
                    operation_id=op.operation_id,
                    path=op.path,
                    account=actor,
                    record_id=rec_id,
                    owner=actor,
                    state=_extract_state(created),
                    summary_fields=_compact_summary(created),
                )
            )
        return
    if target_rec is not None:
        dirty_records.add((col or collection_segment_for(target_rec.path), target_rec.record_id))
        _update_matching_records(world_records, target_rec.record_id, col, payload)
        return


def _update_matching_records(
    world_records: list[DiscoveredRecord],
    record_id: str,
    col: str,
    payload: dict[str, Any] | None,
) -> None:
    if not isinstance(payload, dict):
        return
    new_state = _extract_state(payload)
    new_summary = _compact_summary(payload)
    for idx, rec in enumerate(world_records):
        if rec.record_id != record_id:
            continue
        if col and collection_segment_for(rec.path) != col:
            continue
        merged = dict(rec.summary_fields)
        merged.update(new_summary)
        world_records[idx] = rec.model_copy(
            update={"state": new_state or rec.state, "summary_fields": merged}
        )


def _extract_id(payload: dict[str, Any]) -> str | None:
    raw = payload.get("id")
    if isinstance(raw, (str, int)) and not isinstance(raw, bool):
        return str(raw)
    return None


def _extract_state(payload: dict[str, Any]) -> str | None:
    for key in _STATE_KEYS:
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _compact_summary(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in payload.items():
        if len(out) >= _SCALAR_SUMMARY_LIMIT:
            break
        if isinstance(val, (str, int, float, bool)):
            out[str(key)] = val
    return out


def matching_detail_get(op_index: dict[str, ApiOperation], target_col: str) -> ApiOperation | None:
    """Return a single-parameter GET operation matching ``target_col``, if any."""
    if not target_col:
        return None
    return next(
        (
            cand
            for cand in op_index.values()
            if cand.method == "GET"
            and collection_segment_for(cand.path) == target_col
            and cand.path.rstrip("/").endswith("}")
            and cand.path.count("{") == 1
        ),
        None,
    )


def observer_tokens(
    observer_role: str | None,
    target_rec: DiscoveredRecord,
    actor: str | None,
    sessions: SessionManager,
) -> tuple[str | None, ...]:
    """Return deduplicated candidate bearer tokens for reading a record snapshot."""
    accounts: list[str] = []
    if observer_role:
        accounts.extend(sessions.accounts_for_role(observer_role)[:1])
    for acct in (target_rec.account, target_rec.owner or "", actor or ""):
        if acct and acct not in accounts:
            accounts.append(acct)
    tokens = [tok for acct in accounts if (tok := sessions.token_for(acct))]
    return tuple(dict.fromkeys(tokens)) or (None,)
