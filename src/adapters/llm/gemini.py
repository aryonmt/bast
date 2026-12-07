"""``GeminiProvider``: the ``LlmProvider`` port on the Google Gemini REST API (generateContent).

The API key travels in the ``x-goog-api-key`` header only. Error messages never contain the key
or the response body, so a failed call cannot leak either into a log or a run folder.

The answer comes back in one piece with its finish reason. The streaming endpoint was tried first,
but it cut long answers off with no finish reason and no error, so streaming is not used.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any

import httpx
from pydantic import BaseModel

from src.adapters.llm.answers import parse_answer
from src.adapters.llm.gemini_diagnostics import quota_categories
from src.ports.llm_provider import (
    LlmModelNotFoundError,
    LlmOutputInvalidError,
    LlmRequest,
    LlmResponse,
    LlmUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
logger = logging.getLogger(__name__)
_UNAVAILABLE_STATUSES = frozenset({401, 403, 404, 429})
_HTTP_OK = 200
_HTTP_RATE_LIMITED = 429
_HTTP_NOT_FOUND = 404
_ERROR_TEXT_LIMIT = 300
_HTTP_SERVER_ERROR = 500
# Overload and gateway errors are transient: they are retried with the same bounded backoff.
_TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
_USAGE_KEYS = ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount", "totalTokenCount")
DEFAULT_RETRY_SECONDS = 5.0
MAX_RETRY_SECONDS = 60.0
_SLOW_REQUEST_MS = 60_000
_REQUEST_TIMEOUT_SECONDS = 150.0


@dataclass(frozen=True)
class _Answer:
    """One HTTP answer, with the finish reason and the token counts the API reported."""

    status: int
    text: str = ""
    version: str | None = None
    retry_after: float | None = None
    quota: str | None = None
    finish_reason: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    error_message: str = ""

    def diagnostic(self) -> str:
        """Describe how the answer ended, for the error of a rejected answer."""
        parts = [f"finishReason={self.finish_reason or 'none'}"]
        parts.extend(f"{key}={self.usage[key]}" for key in _USAGE_KEYS if key in self.usage)
        return ", ".join(parts)


class GeminiProvider:
    """Structured generation with Gemini, validated against the request's Pydantic schema.

    Args:
        api_key: Gemini API key (kept in memory only; never logged).
        key_label: Non-secret configuration name for local diagnostics.
        model: Model name, for example ``gemini-3.5-flash-lite``.
        client: HTTP client; a default one is created when omitted (tests inject a mock).
        max_rate_limit_retries: How many times an HTTP 429 is retried before giving up.
        sleep: Wait function used between 429 retries (tests replace it).
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        key_label: str | None = None,
        client: httpx.Client | None = None,
        max_rate_limit_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Store the key, the model name, the HTTP client and the retry policy."""
        self._api_key = api_key
        self._key_label = key_label
        self._model = model
        self._client = client or httpx.Client(
            base_url=GEMINI_BASE_URL, timeout=_REQUEST_TIMEOUT_SECONDS
        )
        self._max_rate_limit_retries = max_rate_limit_retries
        self._sleep = sleep

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Send one request and validate the answer against the request's schema.

        Args:
            request: Prompts, response schema and temperature of one call.

        Returns:
            The validated payload with the raw text and the model metadata.

        Raises:
            LlmUnavailableError: Network failure, rate limit, retired model, bad key, 5xx, or an
                answer that ends without a finish reason (it was cut off).
            LlmOutputInvalidError: The answer is missing or does not match the schema.
        """
        started = time.monotonic()
        result = self._call_with_rate_limit_retry(request)
        if result.status == _HTTP_NOT_FOUND:
            detail = f": {result.error_message}" if result.error_message else ""
            msg = f"gemini model '{self._model}' not found (HTTP 404){detail}"
            raise LlmModelNotFoundError(msg)
        if result.status in _UNAVAILABLE_STATUSES or result.status >= _HTTP_SERVER_ERROR:
            suffix = f" (quota={result.quota})" if result.quota is not None else ""
            msg = f"gemini answered HTTP {result.status}{suffix}"
            raise LlmUnavailableError(msg)
        if result.status != _HTTP_OK:
            msg = f"gemini answered unexpected HTTP {result.status}"
            raise LlmOutputInvalidError(msg)
        if not result.text:
            msg = f"gemini answer text is empty ({result.diagnostic()})"
            raise LlmOutputInvalidError(msg)
        if result.finish_reason is None:
            # A complete answer always carries a finish reason. Without one it was cut off, so the
            # same request is sent again instead of asking the model to repair its JSON.
            msg = f"gemini answer ended before its finish reason ({result.diagnostic()})"
            raise LlmUnavailableError(msg)
        if result.finish_reason == "MAX_TOKENS":
            msg = f"gemini answer truncated at MAX_TOKENS [{result.diagnostic()}]"
            raise LlmOutputInvalidError(msg, raw_text=result.text)
        try:
            parsed, dropped = parse_answer(request.response_schema, result.text)
        except LlmOutputInvalidError as exc:
            msg = f"{exc} [{result.diagnostic()}]"
            raise LlmOutputInvalidError(msg, raw_text=exc.raw_text) from exc
        return LlmResponse(
            parsed=parsed,
            raw_text=result.text,
            model=self._model,
            model_version=result.version or self._model,
            duration_ms=int((time.monotonic() - started) * 1000),
            dropped=tuple(dropped),
        )

    def _call_with_rate_limit_retry(self, request: LlmRequest[Any]) -> _Answer:
        retries = 0
        while True:
            started = time.monotonic()
            attempt = retries + 1
            try:
                result = self._call_once(request)
            except LlmUnavailableError as exc:
                logger.warning(
                    "Gemini purpose=%s attempt=%d transport_error=%s elapsed_ms=%d "
                    "call_ref=%s key_slot=%s",
                    request.purpose,
                    attempt,
                    type(exc.__cause__).__name__,
                    _elapsed_ms(started),
                    request.call_ref,
                    self._key_label,
                )
                raise
            retrying = (
                result.status in _TRANSIENT_STATUSES and retries < self._max_rate_limit_retries
            )
            elapsed_ms = _elapsed_ms(started)
            retry_delay = (
                DEFAULT_RETRY_SECONDS if result.retry_after is None else result.retry_after
            )
            if result.status != _HTTP_OK or elapsed_ms >= _SLOW_REQUEST_MS:
                logger.warning(
                    "Gemini purpose=%s attempt=%d status=%d elapsed_ms=%d "
                    "retry_in_seconds=%s retry_delay_source=%s call_ref=%s quota=%s key_slot=%s",
                    request.purpose,
                    attempt,
                    result.status,
                    elapsed_ms,
                    f"{retry_delay:g}" if retrying else None,
                    ("default" if result.retry_after is None else "header") if retrying else None,
                    request.call_ref,
                    result.quota,
                    self._key_label,
                )
            if not retrying:
                return result
            retries += 1
            self._sleep(retry_delay)

    def _call_once(self, request: LlmRequest[Any]) -> _Answer:
        try:
            response = self._client.post(
                f"/models/{self._model}:generateContent",
                headers={"x-goog-api-key": self._api_key},
                json=self._body(request),
            )
        except httpx.HTTPError as exc:
            if self._key_label and request.on_key_error:
                request.on_key_error(f"{self._key_label} · {type(exc).__name__}")
            msg = f"gemini request failed: {type(exc).__name__}"
            raise LlmUnavailableError(msg) from exc
        if response.status_code != _HTTP_OK:
            if self._key_label and request.on_key_error:
                request.on_key_error(f"{self._key_label} · HTTP {response.status_code}")
            return _Answer(
                status=response.status_code,
                error_message=_error_message(response),
                retry_after=_retry_after_seconds(response),
                quota=(
                    quota_categories(response.content)
                    if response.status_code == _HTTP_RATE_LIMITED
                    else None
                ),
            )
        try:
            data = response.json()
        except ValueError as exc:
            msg = "gemini answer is not JSON"
            raise LlmOutputInvalidError(msg) from exc
        if not isinstance(data, dict):
            msg = "gemini answer is not a JSON object"
            raise LlmOutputInvalidError(msg)
        text, version = _answer_text(data)
        return _Answer(
            status=_HTTP_OK,
            text=text,
            version=version,
            finish_reason=_answer_finish_reason(data),
            usage=_answer_usage(data),
        )

    def disable_rate_limit_retries(self) -> None:
        """Fail fast on HTTP 429/5xx so an outer key pool rotates immediately."""
        self._max_rate_limit_retries = 0

    def close(self) -> None:
        """Close the HTTP connection pool."""
        self._client.close()

    def _body(self, request: LlmRequest[Any]) -> dict[str, Any]:
        return {
            "systemInstruction": {"parts": [{"text": request.system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": request.user_prompt}]}],
            "generationConfig": {
                "temperature": request.temperature,
                "responseMimeType": "application/json",
                "responseJsonSchema": request.response_schema.model_json_schema(),
            },
        }


def _error_message(response: httpx.Response) -> str:
    """Return the API's short error text (no request data, no key), bounded in length."""
    try:
        data = response.json()
    except ValueError:
        return ""
    error = data.get("error") if isinstance(data, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    return message[:_ERROR_TEXT_LIMIT] if isinstance(message, str) else ""


def _http_date(raw: str) -> datetime | None:
    try:
        date = parsedate_to_datetime(raw)
    except (ValueError, OverflowError):
        return None
    return date if date.tzinfo is not None else date.replace(tzinfo=UTC)


def _retry_after_seconds(response: httpx.Response) -> float | None:
    """Return the bounded server delay, if it supplied a usable Retry-After header."""
    raw = response.headers.get("retry-after")
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        deadline = _http_date(raw)
        if deadline is None:
            return None
        reference = _http_date(response.headers.get("date", "")) or datetime.now(UTC)
        seconds = (deadline - reference).total_seconds()
    if not math.isfinite(seconds):
        return None
    return min(max(seconds, 0.0), MAX_RETRY_SECONDS)


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _first_candidate(data: dict[str, Any]) -> dict[str, Any]:
    candidates = data.get("candidates") or []
    if candidates and isinstance(candidates[0], dict):
        return candidates[0]
    return {}


def _answer_text(data: dict[str, Any]) -> tuple[str, str | None]:
    """The text of the first candidate and the model version, when the answer carries them."""
    parts = (_first_candidate(data).get("content") or {}).get("parts") or []
    text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
    version = data.get("modelVersion")
    return text, version if isinstance(version, str) else None


def _answer_finish_reason(data: dict[str, Any]) -> str | None:
    reason = _first_candidate(data).get("finishReason")
    return reason if isinstance(reason, str) else None


def _answer_usage(data: dict[str, Any]) -> dict[str, int]:
    usage = data.get("usageMetadata")
    if not isinstance(usage, dict):
        return {}
    return {key: value for key, value in usage.items() if isinstance(value, int)}
