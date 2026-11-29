"""``OpenAICompatibleProvider``: the ``LlmProvider`` port over the OpenAI chat-completions protocol.

Works with any gateway that speaks ``POST {base_url}/chat/completions`` (for example the
arionhub gateway at ``https://arionhub.pro/v1``). The key travels only in the
``Authorization: Bearer`` header and is never part of an error message.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from bast_agent.ports.llm_provider import (
    LlmOutputInvalidError,
    LlmRequest,
    LlmResponse,
    LlmUnavailableError,
)

DEFAULT_TIMEOUT_SECONDS = 300.0
_HTTP_OK = 200
_HTTP_SERVER_ERROR = 500
_UNAVAILABLE_STATUSES = frozenset({401, 403, 404, 429})


class OpenAICompatibleProvider:
    """Structured generation over ``POST {base_url}/chat/completions``.

    Args:
        base_url: Gateway address including ``/v1``, for example ``https://arionhub.pro/v1``.
        api_key: Gateway key (kept in memory only; never logged).
        model: Model id served by the gateway, for example ``gpt-5.6-luna``.
        client: HTTP client; tests inject one built on ``httpx.MockTransport``.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        client: httpx.Client | None = None,
    ) -> None:
        """Store the address, the key, the model id and the HTTP client."""
        self._api_key = api_key
        self._model = model
        self._client = client or httpx.Client(base_url=base_url, timeout=DEFAULT_TIMEOUT_SECONDS)

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Call chat completions and validate the answer against ``request.response_schema``.

        Raises:
            LlmUnavailableError: Network failure, refusal (401/403/404/429) or 5xx.
            LlmOutputInvalidError: The answer is empty, not JSON, or breaks the schema.
        """
        started = time.monotonic()
        response = self._post(request)
        if response.status_code in _UNAVAILABLE_STATUSES or (
            response.status_code >= _HTTP_SERVER_ERROR
        ):
            msg = f"gateway answered HTTP {response.status_code}"
            raise LlmUnavailableError(msg)
        if response.status_code != _HTTP_OK:
            msg = f"gateway answered unexpected HTTP {response.status_code}"
            raise LlmOutputInvalidError(msg)

        text, answered_by = _extract_text(response)
        parsed = _parse_answer(request.response_schema, text)
        return LlmResponse(
            parsed=parsed,
            raw_text=text,
            model=self._model,
            model_version=answered_by or self._model,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def _post(self, request: LlmRequest[Any]) -> httpx.Response:
        try:
            return self._client.post(
                "/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=self._body(request),
            )
        except httpx.HTTPError as exc:
            msg = f"gateway request failed: {type(exc).__name__}"
            raise LlmUnavailableError(msg) from exc

    def _body(self, request: LlmRequest[Any]) -> dict[str, Any]:
        return {
            "model": self._model,
            "temperature": request.temperature,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "response_format": {"type": "json_object"},
        }

    def close(self) -> None:
        """Close the HTTP connection pool."""
        self._client.close()


def _parse_answer[T: BaseModel](schema: type[T], text: str) -> T:
    """Validate the answer; tolerate prose or code fences around one JSON object."""
    start, end = text.find("{"), text.rfind("}")
    candidates = [text] if start == -1 or end <= start else [text, text[start : end + 1]]
    error: Exception | None = None
    for candidate in candidates:
        try:
            return schema.model_validate_json(candidate)
        except (ValidationError, ValueError) as exc:
            error = exc
    msg = "answer does not match the schema or is not JSON"
    raise LlmOutputInvalidError(msg, raw_text=text) from error


def _extract_text(response: httpx.Response) -> tuple[str, str | None]:
    try:
        payload = response.json()
        text = payload["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        msg = "gateway answer has no message content"
        raise LlmOutputInvalidError(msg) from exc
    if not isinstance(text, str) or not text:
        msg = "gateway answer text is empty"
        raise LlmOutputInvalidError(msg)
    answered = payload.get("model")
    return text, answered if isinstance(answered, str) else None
