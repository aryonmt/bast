"""Request guard of the debug console: refuse foreign hosts, origins and console tokens.

A page on another website can make the browser send requests to ``localhost``. The guard
refuses those requests, so only the console page served by this process can start runs.
"""

import secrets
from collections.abc import MutableMapping
from typing import Any

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})

Scope = MutableMapping[str, Any]


def request_error(scope: Scope, headers: dict[str, str], console_token: str) -> str | None:
    """Return the refusal code of a request that must not be served, or ``None``."""
    if not _is_local_host(headers.get("host")):
        return "forbidden_host"
    origin = headers.get("origin")
    if origin is not None and not _is_local_origin(origin):
        return "forbidden_origin"
    if scope["path"] == "/":
        # The page itself carries the token; other website cannot read it (same-origin policy).
        return None
    supplied = headers.get("x-console-token", "").encode()
    if not secrets.compare_digest(supplied, console_token.encode()):
        return "invalid_console_token"
    return None


def lower_headers(scope: Scope) -> dict[str, str]:
    """Return the request headers as ``name -> value`` with lower-case names (first wins)."""
    result: dict[str, str] = {}
    for raw_name, raw_value in scope.get("headers", []):
        name = raw_name.decode("latin-1").lower()
        result.setdefault(name, raw_value.decode("latin-1"))
    return result


def _host_name(authority: str) -> str:
    """Return the host part of ``host:port`` or ``[v6]:port`` (lower-cased, no port)."""
    value = authority.strip().lower()
    if value.startswith("["):
        return value[: value.find("]") + 1] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def _is_local_host(host_header: str | None) -> bool:
    """Whether a ``Host`` header names this machine (a missing header is refused)."""
    return host_header is not None and _host_name(host_header) in _LOCAL_HOSTS


def _is_local_origin(origin: str) -> bool:
    """Whether an ``Origin`` header (``scheme://host[:port]``) names this machine."""
    _, sep, rest = origin.partition("://")
    return bool(sep) and _is_local_host(rest.split("/", 1)[0])
