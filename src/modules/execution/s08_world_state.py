"""Stage-8 world-state discovery: read-only GET inventory of seeded target records."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from src.domain.s08_execution import DiscoveredRecord, WorldStateSnapshot
from src.ports.s08_http_client import TargetHttpClient, TargetHttpRequest

if TYPE_CHECKING:
    from src.domain.system_map import ApiCatalog, ApiOperation, SystemMap
    from src.modules.execution.s08_session_manager import SessionManager

_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_MAX_DISCOVERY_ACCOUNTS = 16
_MAX_RECORDS_PER_ENDPOINT = 25
_MAX_SUMMARY_FIELDS = 6
_PEER_SAMPLE_COUNT = 2
_MAX_PARENT_PROBES_PER_SUB_OP = 3
_MAX_NESTED_PROBES = 24
_MAX_FK_PROBES = 20
_NON_RECORD_ID_KEYS = frozenset({"national_id", "tax_id", "ssn_id", "citizen_id"})
_LIST_WRAPPER_KEYS = ("items", "data", "results", "records")
_GENERIC_OWNER_KEYS = (
    "owner",
    "owner_id",
    "owner_username",
    "user_id",
    "created_by",
    "creator",
    "account_id",
    "customer_id",
    "username",
)
_STATE_KEYS = ("status", "state", "stage")
_SKIP_PATH_FRAGMENTS = ("/health", "/auth/", "/login", "/openapi", "/audit", "/reports/")
_SKIP_PATH_SUFFIXES = ("/me", "/profile", "/config")
_PATH_PARAM_RE = re.compile(r"\{([^}]+)\}")


def discover_world_state(
    *,
    http_client: TargetHttpClient,
    catalog: ApiCatalog,
    system_map: SystemMap,
    sessions: SessionManager,
) -> WorldStateSnapshot:
    """Probe parameter-less and 1-level nested GET operations to discover real seeded IDs."""
    get_ops = _discoverable_get_operations(catalog)
    accounts = _select_discovery_accounts(system_map, sessions)
    known_users = frozenset(
        user for rm in system_map.role_mappings for user in rm.account_usernames
    )
    records: list[DiscoveredRecord] = []
    seen_keys: set[tuple[str, str, str]] = set()
    errors: list[str] = []
    probed = 0

    for op in get_ops:
        targets: list[str | None] = list(accounts) if accounts else [None]
        for username in targets:
            token = sessions.token_for(username) if username else None
            resp = http_client.send(
                TargetHttpRequest(method="GET", path=op.path, bearer_token=token)
            )
            probed += 1
            if resp.blocked_reason:
                errors.append(f"{op.path}:{resp.blocked_reason}")
                break
            if resp.error:
                errors.append(f"{op.path}:{resp.error}")
                continue
            if resp.status is None or not (_HTTP_OK_MIN <= resp.status <= _HTTP_OK_MAX):
                continue
            _collect_records(
                op,
                account=username or "",
                payload=resp.json_data,
                known_users=known_users,
                out=records,
                seen=seen_keys,
            )

    probed += _discover_nested_records(
        catalog=catalog,
        http_client=http_client,
        sessions=sessions,
        known_users=known_users,
        state=(records, seen_keys, errors),
    )
    probed += _discover_referenced_records(
        catalog=catalog,
        http_client=http_client,
        sessions=sessions,
        known_users=known_users,
        state=(records, seen_keys, errors),
    )
    return WorldStateSnapshot(
        endpoints_probed=probed,
        records_total=len(records),
        records=records,
        errors=errors,
    )


def _is_skipped_path(path: str) -> bool:
    lower = path.lower().rstrip("/")
    return any(frag in lower for frag in _SKIP_PATH_FRAGMENTS) or lower.endswith(
        _SKIP_PATH_SUFFIXES
    )


def _discoverable_get_operations(catalog: ApiCatalog) -> list[ApiOperation]:
    return [
        op
        for op in catalog.operations
        if op.method == "GET" and "{" not in op.path and not _is_skipped_path(op.path)
    ]


def _append_unique(selected: list[str], users: list[str]) -> None:
    for user in users:
        if user not in selected:
            selected.append(user)


def _select_discovery_accounts(system_map: SystemMap, sessions: SessionManager) -> list[str]:
    """Select peer accounts first for accurate ownership tagging, then remaining roles/observers."""
    selected: list[str] = []
    observer_roles = {lc.observer_role for lc in system_map.entity_lifecycles if lc.observer_role}
    for rm in system_map.role_mappings:
        if rm.role_id in observer_roles:
            continue
        active = sessions.accounts_for_role(rm.role_id)
        if len(active) >= _PEER_SAMPLE_COUNT:
            _append_unique(selected, list(active[:_PEER_SAMPLE_COUNT]))
    for rm in system_map.role_mappings:
        active = sessions.accounts_for_role(rm.role_id)
        if active:
            _append_unique(selected, [active[0]])
    for role_id in observer_roles:
        _append_unique(selected, list(sessions.accounts_for_role(role_id)))
    return selected[:_MAX_DISCOVERY_ACCOUNTS]


def _collect_records(
    op: ApiOperation,
    *,
    account: str,
    payload: object,
    known_users: frozenset[str],
    out: list[DiscoveredRecord],
    seen: set[tuple[str, str, str]],
) -> None:
    items = _extract_items(payload)[:_MAX_RECORDS_PER_ENDPOINT]
    for item in items:
        rec_id = _extract_id(item)
        if not rec_id:
            continue
        key = (op.operation_id, rec_id, account)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            DiscoveredRecord(
                operation_id=op.operation_id,
                path=op.path,
                account=account,
                record_id=rec_id,
                owner=_extract_owner(item, known_users),
                state=_first_scalar(item, _STATE_KEYS),
                summary_fields=_compact_fields(item),
            )
        )


def _extract_owner(item: dict[str, Any], known_users: frozenset[str]) -> str | None:
    explicit = _first_scalar(item, _GENERIC_OWNER_KEYS)
    if explicit:
        return explicit
    for value in item.values():
        if isinstance(value, str) and value in known_users:
            return value
    return None


def _extract_items(payload: object) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in _LIST_WRAPPER_KEYS:
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        if _extract_id(payload) is not None:
            return [payload]
    return []


def _extract_id(item: dict[str, Any]) -> str | None:
    raw = item.get("id")
    if isinstance(raw, (str, int)) and not isinstance(raw, bool):
        return str(raw)
    for key, value in item.items():
        if (
            key.endswith("_id")
            and key.lower() not in _NON_RECORD_ID_KEYS
            and isinstance(value, (str, int))
            and not isinstance(value, bool)
        ):
            return str(value)
    return None


def _first_scalar(item: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = item.get(key)
        if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value):
            return str(value)
    return None


def _compact_fields(item: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for key, value in item.items():
        if len(summary) >= _MAX_SUMMARY_FIELDS:
            break
        if isinstance(value, (str, int, float, bool)):
            summary[key] = value
    return summary


def _nested_get_operations(catalog: ApiCatalog) -> list[tuple[ApiOperation, str]]:
    found: list[tuple[ApiOperation, str]] = []
    for op in catalog.operations:
        if op.method != "GET" or _is_skipped_path(op.path):
            continue
        params = _PATH_PARAM_RE.findall(op.path)
        if len(params) == 1 and not op.path.rstrip("/").endswith("}"):
            found.append((op, params[0]))
    return found


def _parent_segment(path: str, param: str) -> str:
    segments = [seg for seg in path.split("/") if seg]
    placeholder = f"{{{param}}}"
    for idx, seg in enumerate(segments):
        if seg == placeholder and idx > 0 and not segments[idx - 1].startswith("{"):
            return segments[idx - 1].lower()
    return ""


def _parent_records_for(
    op_path: str, param_name: str, records: list[DiscoveredRecord]
) -> list[DiscoveredRecord]:
    parent_seg = _parent_segment(op_path, param_name)
    stem = param_name.lower().removesuffix("_id")
    plural = f"{stem[:-1]}ies" if stem.endswith("y") else f"{stem}s"
    matched: list[DiscoveredRecord] = []
    for rec in records:
        segs = [seg.lower() for seg in rec.path.split("/") if seg]
        if (parent_seg and segs and segs[-1] == parent_seg) or (
            stem and (stem in rec.path.lower() or plural in rec.path.lower())
        ):
            matched.append(rec)
    return matched[:_MAX_PARENT_PROBES_PER_SUB_OP]


def _discover_nested_records(
    *,
    catalog: ApiCatalog,
    http_client: TargetHttpClient,
    sessions: SessionManager,
    known_users: frozenset[str],
    state: tuple[list[DiscoveredRecord], set[tuple[str, str, str]], list[str]],
) -> int:
    records, seen, errors = state
    probed = 0
    parent_snapshot = list(records)
    probed_nested: set[tuple[str, str]] = set()
    for op, param in _nested_get_operations(catalog):
        for parent in _parent_records_for(op.path, param, parent_snapshot):
            if probed >= _MAX_NESTED_PROBES:
                return probed
            nested_key = (op.operation_id, parent.record_id)
            if nested_key in probed_nested:
                continue
            probed_nested.add(nested_key)
            resolved_path = op.path.replace(f"{{{param}}}", parent.record_id)
            token = sessions.token_for(parent.account) if parent.account else None
            resp = http_client.send(
                TargetHttpRequest(method="GET", path=resolved_path, bearer_token=token)
            )
            probed += 1
            if resp.blocked_reason:
                errors.append(f"{resolved_path}:{resp.blocked_reason}")
                break
            if (
                resp.error
                or resp.status is None
                or not (_HTTP_OK_MIN <= resp.status <= _HTTP_OK_MAX)
            ):
                continue
            _collect_records(
                op,
                account=parent.account,
                payload=resp.json_data,
                known_users=known_users,
                out=records,
                seen=seen,
            )
    return probed


def _detail_get_operations(catalog: ApiCatalog) -> list[tuple[ApiOperation, str]]:
    found: list[tuple[ApiOperation, str]] = []
    for op in catalog.operations:
        if op.method != "GET" or _is_skipped_path(op.path):
            continue
        params = _PATH_PARAM_RE.findall(op.path)
        if len(params) == 1 and op.path.rstrip("/").endswith(f"{{{params[0]}}}"):
            found.append((op, params[0]))
    return found


def _referenced_fk_values(
    records: list[DiscoveredRecord], param: str, existing_ids: set[str]
) -> list[tuple[str, str]]:
    param_low = param.lower()
    seen_pairs: set[str] = set()
    found: list[tuple[str, str]] = []
    for rec in records:
        for key, val in rec.summary_fields.items():
            if key.lower() != param_low or not isinstance(val, (str, int)) or isinstance(val, bool):
                continue
            rid = str(val)
            if not rid or rid in existing_ids or rid in seen_pairs:
                continue
            seen_pairs.add(rid)
            found.append((rid, rec.account))
    return found


def _discover_referenced_records(
    *,
    catalog: ApiCatalog,
    http_client: TargetHttpClient,
    sessions: SessionManager,
    known_users: frozenset[str],
    state: tuple[list[DiscoveredRecord], set[tuple[str, str, str]], list[str]],
) -> int:
    """Probe single-item GET endpoints for foreign-key IDs referenced by discovered children."""
    records, seen, errors = state
    probed = 0
    snapshot = list(records)
    for op, param in _detail_get_operations(catalog):
        seg = _parent_segment(op.path, param)
        existing_ids = {r.record_id for r in records if seg and seg in r.path.lower()}
        for rid, acct in _referenced_fk_values(snapshot, param, existing_ids):
            if probed >= _MAX_FK_PROBES:
                return probed
            resolved = op.path.replace(f"{{{param}}}", rid)
            token = sessions.token_for(acct) if acct else None
            resp = http_client.send(
                TargetHttpRequest(method="GET", path=resolved, bearer_token=token)
            )
            probed += 1
            if resp.blocked_reason:
                errors.append(f"{resolved}:{resp.blocked_reason}")
                break
            if (
                resp.error
                or resp.status is None
                or not (_HTTP_OK_MIN <= resp.status <= _HTTP_OK_MAX)
            ):
                continue
            _collect_records(
                op,
                account=acct,
                payload=resp.json_data,
                known_users=known_users,
                out=records,
                seen=seen,
            )
    return probed
