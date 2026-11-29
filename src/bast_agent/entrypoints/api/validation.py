"""Security and input validation helpers for the REST API."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from bast_agent.entrypoints.api.errors import ApiError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from bast_agent.entrypoints.api.schemas import AccountInput

_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_DEFAULT_PORTS = {"https": 443, "http": 80}


@dataclass(frozen=True, slots=True)
class AllowlistEntry:
    """Normalized allowlist entry specifying permitted scheme, host, and port."""

    scheme: str
    host: str
    port: int


@dataclass(frozen=True, slots=True)
class ValidatedTarget:
    """Validated target origin written to ``target.json``."""

    base_url: str
    scheme: str
    host: str
    port: int


def parse_allowlist(raw_entries: Sequence[str]) -> tuple[AllowlistEntry, ...]:
    """Parse ``BAST_TARGET_ALLOWLIST`` entries into normalized ``AllowlistEntry`` tuples.

    Entries without a scheme (``host:port``) allow ``https`` only. Prefix with ``http://``
    explicitly to permit plain HTTP for a local or internal test target.

    Args:
        raw_entries: Configured allowlist strings.

    Returns:
        Tuple of normalized allowlist entries.

    Raises:
        ValueError: If an allowlist entry is malformed or omits a port.
    """
    parsed: list[AllowlistEntry] = []
    for raw in raw_entries:
        item = raw.strip()
        if not item:
            continue
        candidate = item if "://" in item else f"https://{item}"
        parts = urlsplit(candidate)
        if parts.scheme not in _DEFAULT_PORTS or not parts.hostname:
            msg = f"Invalid allowlist entry: {raw!r}"
            raise ValueError(msg)
        port = parts.port or _DEFAULT_PORTS[parts.scheme]
        parsed.append(AllowlistEntry(scheme=parts.scheme, host=parts.hostname.lower(), port=port))
    return tuple(parsed)


def _parse_absolute_url(url: str, *, field_name: str) -> tuple[str, str, int]:
    try:
        parts = urlsplit(url)
        port = parts.port or _DEFAULT_PORTS.get(parts.scheme, 0)
    except ValueError as exc:
        raise ApiError(422, "VALIDATION_ERROR", f"{field_name} is not a valid URL.") from exc
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname:
        raise ApiError(422, "VALIDATION_ERROR", f"{field_name} must be an absolute http(s) URL.")
    if parts.username is not None or parts.password is not None:
        raise ApiError(422, "VALIDATION_ERROR", f"{field_name} must not contain credentials.")
    return parts.scheme, parts.hostname.lower(), port


def _canonical_origin(scheme: str, host: str, port: int) -> str:
    """Return ``scheme://host:port`` with IPv6 literals bracketed, the form the probe uses."""
    shown = f"[{host}]" if ":" in host else host
    return f"{scheme}://{shown}:{port}"


def validate_target_url(
    base_url: str,
    allowlist: Sequence[AllowlistEntry],
) -> ValidatedTarget:
    """Validate ``target.base_url`` against the configured allowlist.

    Args:
        base_url: Submitted target URL.
        allowlist: Parsed allowlist entries.

    Returns:
        Normalized ``ValidatedTarget`` record.

    Raises:
        ApiError: 422 if malformed, or 403 ``TARGET_NOT_ALLOWED`` if not allowlisted.
    """
    scheme, host, port = _parse_absolute_url(base_url, field_name="target.base_url")
    if urlsplit(base_url).path not in ("", "/") or any(part for part in urlsplit(base_url)[3:]):
        raise ApiError(422, "VALIDATION_ERROR", "target.base_url must be an origin without a path.")
    candidate = AllowlistEntry(scheme=scheme, host=host, port=port)
    if candidate not in allowlist:
        raise ApiError(
            403,
            "TARGET_NOT_ALLOWED",
            f"Target {scheme}://{host}:{port} is not in the configured allowlist.",
        )
    return ValidatedTarget(
        base_url=_canonical_origin(scheme, host, port), scheme=scheme, host=host, port=port
    )


def validate_openapi_url(openapi_url: str, target: ValidatedTarget) -> str:
    """Ensure ``api_docs.openapi_url`` points to the exact same allowlisted origin as target."""
    scheme, host, port = _parse_absolute_url(openapi_url, field_name="api_docs.openapi_url")
    if (scheme, host, port) != (target.scheme, target.host, target.port):
        raise ApiError(
            403,
            "TARGET_NOT_ALLOWED",
            "api_docs.openapi_url must match the allowlisted target scheme, host, and port.",
        )
    return openapi_url


def validate_accounts(
    accounts: Sequence[AccountInput],
    *,
    prefix: str,
    env: Mapping[str, str],
) -> None:
    """Verify every account's ``password_env`` prefix and presence in process environment.

    Never reads or includes secret values in error messages.
    """
    for account in accounts:
        var_name = account.password_env
        if not var_name.startswith(prefix) or not _ENV_NAME_RE.match(var_name):
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                f"password_env '{var_name}' must be an uppercase env var starting with '{prefix}'.",
            )
        if not env.get(var_name):
            raise ApiError(
                422,
                "ACCOUNT_SECRET_MISSING",
                f"Required password environment variable is not set: {var_name}",
            )


def validate_target_token(token_env: str | None, *, prefix: str, env: Mapping[str, str]) -> None:
    """Verify the probe token variable has the allowed prefix and is set.

    Never reads or includes the token value in error messages.
    """
    if token_env is None:
        return
    if not token_env.startswith(prefix) or not _ENV_NAME_RE.match(token_env):
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            f"token_env '{token_env}' must be an uppercase env var starting with '{prefix}'.",
        )
    if not env.get(token_env):
        raise ApiError(
            422,
            "TARGET_TOKEN_MISSING",
            f"Required target token environment variable is not set: {token_env}",
        )


def validate_document(markdown: str, *, max_bytes: int) -> None:
    """Validate that Markdown content is non-empty UTF-8 within ``max_bytes``."""
    try:
        encoded = markdown.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ApiError(422, "VALIDATION_ERROR", "document.markdown must be valid UTF-8.") from exc
    if not markdown.strip():
        raise ApiError(422, "DOCUMENT_EMPTY", "document.markdown must not be empty.")
    if len(encoded) > max_bytes:
        raise ApiError(
            422,
            "DOCUMENT_TOO_LARGE",
            f"document.markdown exceeds maximum size of {max_bytes} bytes.",
        )


def validate_run_id(run_id: str) -> str:
    """Reject path traversal or malformed run identifiers."""
    if not _RUN_ID_RE.match(run_id):
        raise ApiError(404, "RUN_NOT_FOUND", "Run not found.")
    return run_id
