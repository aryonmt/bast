"""Stage-8 session manager (T11): authenticate test accounts and cache tokens in memory."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.domain.s08_execution import SessionRecord
from src.ports.s08_http_client import TargetHttpClient, TargetHttpRequest

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from src.domain.system_map import AccountRef, ApiCatalog, ApiOperation, SystemMap

_TOKEN_KEYS = ("access_token", "token", "bearer_token", "jwt")
_SECRET_SUBSTRINGS = ("token", "password", "secret", "jwt", "credential", "key", "refresh")
_PROFILE_NESTED_KEYS = ("user", "account", "profile", "actor")
_PROFILE_PATH_SUFFIXES = ("/me", "/profile")
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_MIN_PAIR_ACCOUNTS = 2


class SessionManager:
    """Authenticates mapped test accounts and manages in-memory bearer tokens per username."""

    def __init__(
        self,
        *,
        http_client: TargetHttpClient,
        catalog: ApiCatalog,
        system_map: SystemMap,
        accounts: Sequence[AccountRef],
        secret_lookup: Callable[[str], str | None] | None = None,
    ) -> None:
        """Store references needed for login; no network request is sent in ``__init__``."""
        self._http = http_client
        self._catalog = catalog
        self._system_map = system_map
        self._accounts = {acc.username: acc for acc in accounts}
        self._secret_lookup = secret_lookup
        self._tokens: dict[str, str] = {}
        self._profiles: dict[str, dict[str, Any]] = {}
        self._records: list[SessionRecord] = []
        self._role_accounts: dict[str, tuple[str, ...]] = {
            rm.role_id: tuple(rm.account_usernames)
            for rm in system_map.role_mappings
            if rm.account_usernames
        }
        self._role_names: dict[str, str] = {
            rm.role_id: rm.role_name for rm in system_map.role_mappings
        }

    def authenticate_all(self) -> list[SessionRecord]:
        """Authenticate every mapped test account once and return sanitized session records."""
        auth_op = self._find_auth_operation()
        seen: set[str] = set()
        for role_id, usernames in self._role_accounts.items():
            role_name = self._role_names.get(role_id, "")
            for username in usernames:
                if username in seen:
                    continue
                seen.add(username)
                record = self._login_one(auth_op, username, role_id, role_name)
                self._records.append(record)
        return list(self._records)

    def token_for(self, username: str) -> str | None:
        """Return the cached bearer token for ``username``, or ``None`` if unauthenticated."""
        return self._tokens.get(username)

    def profile_for(self, username: str) -> dict[str, Any]:
        """Return cached non-secret identity attributes for ``username``."""
        return dict(self._profiles.get(username, {}))

    def refresh_token(self, username: str) -> str | None:
        """Re-authenticate ``username`` after a 401 token expiry and return the fresh token."""
        auth_op = self._find_auth_operation()
        if auth_op is None:
            return None
        record = self._login_one(auth_op, username, role_id="", role_name="")
        if record.authenticated:
            return self._tokens.get(username)
        return None

    def accounts_for_role(self, role_id: str) -> tuple[str, ...]:
        """Return authenticated usernames mapped to ``role_id``."""
        return tuple(u for u in self._role_accounts.get(role_id, ()) if u in self._tokens)

    def actor_and_victim(self, role_id: str) -> tuple[str | None, str | None]:
        """Return two distinct authenticated accounts for ``role_id`` when available."""
        active = self.accounts_for_role(role_id)
        if len(active) >= _MIN_PAIR_ACCOUNTS:
            return active[0], active[1]
        if active:
            return active[0], None
        return None, None

    def _find_auth_operation(self) -> ApiOperation | None:
        op_id = self._system_map.auth.operation_id
        if not op_id:
            return None
        return next((op for op in self._catalog.operations if op.operation_id == op_id), None)

    def _login_one(
        self,
        auth_op: ApiOperation | None,
        username: str,
        role_id: str,
        role_name: str,
    ) -> SessionRecord:
        if auth_op is None:
            return SessionRecord(
                username=username, role_id=role_id, role_name=role_name, error="auth_unmapped"
            )
        payload, missing = self._build_login_payload(username)
        if missing:
            return SessionRecord(
                username=username, role_id=role_id, role_name=role_name, error=missing
            )
        resp = self._http.send(
            TargetHttpRequest(method=auth_op.method, path=auth_op.path, json_body=payload)
        )
        if resp.blocked_reason or resp.error:
            return SessionRecord(
                username=username,
                role_id=role_id,
                role_name=role_name,
                status_code=resp.status,
                error=resp.blocked_reason or resp.error,
            )
        token = _extract_token(resp.json_data, self._system_map.auth.auth_response_field)
        ok = resp.status is not None and _HTTP_OK_MIN <= resp.status <= _HTTP_OK_MAX and bool(token)
        profile: dict[str, Any] = {}
        if ok and token is not None:
            self._tokens[username] = token
            profile = _extract_safe_profile(resp.json_data)
            if "id" not in profile and "user_id" not in profile:
                fetched = self._fetch_self_profile(token)
                for key, val in fetched.items():
                    profile.setdefault(key, val)
            if profile:
                self._profiles[username] = profile
        return SessionRecord(
            username=username,
            role_id=role_id,
            role_name=role_name,
            authenticated=ok,
            status_code=resp.status,
            error=None if ok else "token_missing_or_rejected",
            profile=profile,
        )

    def _build_login_payload(self, username: str) -> tuple[dict[str, Any], str | None]:
        auth = self._system_map.auth
        user_field = auth.username_field or "username"
        payload: dict[str, Any] = {user_field: username}
        cred_field = auth.credential_field
        if cred_field:
            acc = self._accounts.get(username)
            env_name = acc.password_env if acc else ""
            password = self._secret_lookup(env_name) if (env_name and self._secret_lookup) else None
            if not password:
                return payload, f"missing_password_env:{env_name or 'unset'}"
            payload[cred_field] = password
        return payload, None

    def _fetch_self_profile(self, token: str) -> dict[str, Any]:
        profile_op = next(
            (
                op
                for op in self._catalog.operations
                if op.method == "GET"
                and not op.path_params
                and op.path.rstrip("/").lower().endswith(_PROFILE_PATH_SUFFIXES)
            ),
            None,
        )
        if profile_op is None:
            return {}
        resp = self._http.send(
            TargetHttpRequest(method="GET", path=profile_op.path, bearer_token=token)
        )
        if resp.status is None or not (_HTTP_OK_MIN <= resp.status <= _HTTP_OK_MAX):
            return {}
        return _extract_safe_profile(resp.json_data)


def _extract_safe_profile(data: object) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    sources: list[dict[str, Any]] = [data]
    for nested_key in _PROFILE_NESTED_KEYS:
        nested = data.get(nested_key)
        if isinstance(nested, dict):
            sources.append(nested)
    out: dict[str, Any] = {}
    for src in sources:
        for key, val in src.items():
            low = str(key).lower()
            if any(bad in low for bad in _SECRET_SUBSTRINGS):
                continue
            if not isinstance(val, (str, int, bool)) or (isinstance(val, bool) and low == "ok"):
                continue
            if low in {"id", "user_id", "username", "role", "status"} or low.endswith(
                ("_id", "_code")
            ):
                out.setdefault(str(key), val)
    return out


def _extract_token(data: object, preferred_field: str | None) -> str | None:
    if not isinstance(data, dict):
        return None
    candidates = (preferred_field, *_TOKEN_KEYS) if preferred_field else _TOKEN_KEYS
    for key in candidates:
        if key and isinstance(value := data.get(key), str) and value:
            return value
    return None
