"""``NvidiaProvider``: the ``LlmProvider`` port on the NVIDIA API (OpenAI-compatible chat route).

The key travels in the ``Authorization`` header only. Error messages carry the HTTP status and
never the key or the response body, so a failure cannot leak either.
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

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
_HTTP_OK = 200
_HTTP_BAD_REQUEST = 400
_HTTP_SERVER_ERROR = 500
_UNAVAILABLE_STATUSES = frozenset({401, 403, 404, 429})
# Reasoning models spend the budget on thinking first; a small budget returns no answer at all.
_MAX_TOKENS = 8192


class NvidiaProvider:
    """Structured generation with an NVIDIA-hosted model, validated against the request schema.

    Args:
        api_key: NVIDIA API key (kept in memory only; never logged).
        model: Model id, for example ``nvidia/nemotron-3.5-lightning-30b-a3b``.
        client: HTTP client; a default one is created when omitted (tests inject a mock).
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        client: httpx.Client | None = None,
    ) -> None:
        """Store the key, the model id and the HTTP client."""
        self._api_key = api_key
        self._model = model
        self._client = client or httpx.Client(base_url=NVIDIA_BASE_URL, timeout=120.0)

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Call the chat route with a JSON-schema response format and validate the answer.

        Args:
            request: Prompts, response schema and temperature of one call.

        Returns:
            The validated payload with the raw text and the model metadata.

        Raises:
            LlmUnavailableError: Network failure, rate limit, bad key, unknown model or 5xx.
            LlmOutputInvalidError: The answer is missing or does not match the schema.
        """
        started = time.monotonic()
        try:
            response = self._client.post(
                "/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=self._body(request),
            )
        except httpx.HTTPError as exc:
            msg = f"nvidia request failed: {type(exc).__name__}"
            raise LlmUnavailableError(msg) from exc
        if (
            response.status_code in _UNAVAILABLE_STATUSES
            or response.status_code >= _HTTP_SERVER_ERROR
        ):
            msg = f"nvidia answered HTTP {response.status_code}"
            raise LlmUnavailableError(msg)
        if response.status_code == _HTTP_BAD_REQUEST:
            msg = "nvidia rejected the request (HTTP 400): check the model and the schema"
            raise LlmUnavailableError(msg)
        if response.status_code != _HTTP_OK:
            msg = f"nvidia answered unexpected HTTP {response.status_code}"
            raise LlmOutputInvalidError(msg)

        text, model_version = _extract_text(response.json())
        try:
            parsed = request.response_schema.model_validate_json(text)
        except ValidationError as exc:
            msg = f"answer does not match the schema: {exc.error_count()} error(s)"
            raise LlmOutputInvalidError(msg) from exc
        return LlmResponse(
            parsed=parsed,
            raw_text=text,
            model=self._model,
            model_version=model_version or self._model,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def close(self) -> None:
        """Close the HTTP connection pool."""
        self._client.close()

    def _body(self, request: LlmRequest[Any]) -> dict[str, Any]:
        return {
            "model": self._model,
            "temperature": request.temperature,
            "max_tokens": _MAX_TOKENS,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": request.response_schema.__name__,
                    "schema": request.response_schema.model_json_schema(),
                },
            },
        }


def _extract_text(payload: dict[str, Any]) -> tuple[str, str | None]:
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        msg = "nvidia answer has no message content"
        raise LlmOutputInvalidError(msg) from exc
    if not isinstance(content, str) or not content.strip():
        msg = "nvidia answer text is empty"
        raise LlmOutputInvalidError(msg)
    model = payload.get("model")
    return content, model if isinstance(model, str) else None
