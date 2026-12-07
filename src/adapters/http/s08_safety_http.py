"""``HttpxSafetyClient``: safety-gated ``TargetHttpClient`` over HTTPX (T14).

Enforces:
- plain absolute path only (cannot leave ``base_url``; no redirects);
- destructive system-operation deny-list (blocks reset/wipe/seed/deactivate while allowing
  normal business ``DELETE`` calls unless read-only mode is requested);
- total request budget, per-request timeout and cooperative cancellation;
- JSON and raw text/CSV response capture bounded by ``max_body_bytes``;
- zero token/secret leakage in error messages.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

import httpx

from src.ports.s08_http_client import TargetHttpRequest, TargetHttpResponse

if TYPE_CHECKING:
    import threading

DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_TOTAL_REQUESTS = 900
DEFAULT_MAX_BODY_BYTES = 512_000
_ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
_READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_DESTRUCTIVE_PATH = re.compile(
    r"(?:^|/)(?:reset|test[-_]?data|wipe|truncate|drop|seed|deactivate)(?:/|$)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class SafetyLimits:
    """Hard safety limits for stage-8 HTTP execution."""

    max_total_requests: int = DEFAULT_MAX_TOTAL_REQUESTS
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    read_only: bool = False


class HttpxSafetyClient:
    """Safety-gated HTTP client targeting one allowlisted local test system."""

    def __init__(
        self,
        base_url: str,
        *,
        limits: SafetyLimits | None = None,
        cancel_event: threading.Event | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Initialize the HTTPX client without sending any network traffic."""
        self._limits = limits or SafetyLimits()
        self._cancel_event = cancel_event
        self._client = httpx.Client(
            base_url=base_url,
            timeout=self._limits.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )
        self._sent = 0
        self._blocked = 0
        self._errors = 0

    def send(self, request: TargetHttpRequest) -> TargetHttpResponse:
        """Validate safety constraints, send one HTTP request, and return a bounded response."""
        method = request.method.upper()
        if reason := self._safety_block_reason(method, request.path):
            self._blocked += 1
            return TargetHttpResponse(blocked_reason=reason)
        self._sent += 1
        started = time.monotonic()
        headers = dict(request.headers)
        if request.bearer_token:
            headers["Authorization"] = f"Bearer {request.bearer_token}"
        try:
            with self._client.stream(
                method,
                request.path,
                params=request.query or None,
                json=request.json_body,
                headers=headers or None,
            ) as response:
                raw = _read_bounded_bytes(response, self._limits.max_body_bytes)
                status_code = response.status_code
                content_type = response.headers.get("content-type", "")
        except httpx.HTTPError as exc:
            self._errors += 1
            elapsed = int((time.monotonic() - started) * 1000)
            return TargetHttpResponse(duration_ms=elapsed, error=type(exc).__name__)
        elapsed = int((time.monotonic() - started) * 1000)
        return _decode_bounded_response(raw, status_code, content_type, elapsed)

    def stats(self) -> dict[str, int]:
        """Return safety and budget counters for audit reporting."""
        remaining = max(0, self._limits.max_total_requests - self._sent)
        return {
            "sent": self._sent,
            "blocked": self._blocked,
            "errors": self._errors,
            "remaining_budget": remaining,
        }

    def close(self) -> None:
        """Close the underlying HTTPX client."""
        self._client.close()

    def _safety_block_reason(self, method: str, path: str) -> str | None:
        decoded_path = _normalize_request_path(path)
        bad_path = (
            not path.startswith("/")
            or "://" in path
            or path.startswith("//")
            or ".." in path
            or ".." in decoded_path
        )
        checks = (
            (self._cancel_event is not None and self._cancel_event.is_set(), "cancelled"),
            (self._sent >= self._limits.max_total_requests, "budget_exhausted"),
            (method not in _ALLOWED_METHODS, "unsupported_method"),
            (bad_path, "invalid_path"),
            (self._limits.read_only and method not in _READ_ONLY_METHODS, "read_only_mode"),
            (bool(_DESTRUCTIVE_PATH.search(decoded_path)), "destructive_endpoint_blocked"),
        )
        return next((reason for failed, reason in checks if failed), None)


_MAX_UNQUOTE_PASSES = 2


def _normalize_request_path(path: str) -> str:
    clean = urlsplit(path).path
    for _ in range(_MAX_UNQUOTE_PASSES):
        unquoted = unquote(clean)
        if unquoted == clean:
            break
        clean = unquoted
    return clean


def _read_bounded_bytes(response: httpx.Response, max_bytes: int) -> bytes:
    buf = bytearray()
    for chunk in response.iter_bytes():
        remaining = max_bytes - len(buf)
        if remaining <= 0:
            break
        buf.extend(chunk[:remaining])
    return bytes(buf)


def _decode_bounded_response(
    raw: bytes, status_code: int, content_type: str, elapsed_ms: int
) -> TargetHttpResponse:
    text = raw.decode("utf-8", errors="replace")
    json_data: Any = None
    if "json" in content_type.lower() or text.lstrip().startswith(("{", "[")):
        try:
            json_data = json.loads(text)
        except json.JSONDecodeError:
            json_data = None
    return TargetHttpResponse(
        status=status_code,
        content_type=content_type,
        text=text,
        json_data=json_data,
        duration_ms=elapsed_ms,
    )
