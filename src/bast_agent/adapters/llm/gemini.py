"""``GeminiProvider``: the ``LlmProvider`` port on the Google Gemini REST API (generateContent).

The API key travels in the ``x-goog-api-key`` header only. Error messages never contain the key
or the response body, so a failed call cannot leak either into a log or a run folder.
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

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_UNAVAILABLE_STATUSES = frozenset({401, 403, 404, 429})
_HTTP_OK = 200
_HTTP_SERVER_ERROR = 500


class GeminiProvider:
    """Structured generation with Gemini, validated against the request's Pydantic schema.

    Args:
        api_key: Gemini API key (kept in memory only; never logged).
        model: Model name, for example ``gemini-3.5-flash-lite``.
        client: HTTP client; a default one is created when omitted (tests inject a mock).
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        client: httpx.Client | None = None,
    ) -> None:
        """Store the key, the model name and the HTTP client."""
        self._api_key = api_key
        self._model = model
        self._client = client or httpx.Client(base_url=GEMINI_BASE_URL, timeout=120.0)

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Call ``generateContent`` and validate the answer against ``request.response_schema``.

        Args:
            request: Prompts, response schema and temperature of one call.

        Returns:
            The validated payload with the raw text and the model metadata.

        Raises:
            LlmUnavailableError: Network failure, rate limit, retired model, bad key, or 5xx.
            LlmOutputInvalidError: The answer is missing or does not match the schema.
        """
        started = time.monotonic()
        try:
            response = self._client.post(
                f"/models/{self._model}:generateContent",
                headers={"x-goog-api-key": self._api_key},
                json=self._body(request),
            )
        except httpx.HTTPError as exc:
            msg = f"gemini request failed: {type(exc).__name__}"
            raise LlmUnavailableError(msg) from exc
        if (
            response.status_code in _UNAVAILABLE_STATUSES
            or response.status_code >= _HTTP_SERVER_ERROR
        ):
            msg = f"gemini answered HTTP {response.status_code}"
            raise LlmUnavailableError(msg)
        if response.status_code != _HTTP_OK:
            msg = f"gemini answered unexpected HTTP {response.status_code}"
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
            "systemInstruction": {"parts": [{"text": request.system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": request.user_prompt}]}],
            "generationConfig": {
                "temperature": request.temperature,
                "responseMimeType": "application/json",
                "responseJsonSchema": request.response_schema.model_json_schema(),
            },
        }


def _extract_text(payload: dict[str, Any]) -> tuple[str, str | None]:
    try:
        parts = payload["candidates"][0]["content"]["parts"]
        text = "".join(part["text"] for part in parts if "text" in part)
    except (KeyError, IndexError, TypeError) as exc:
        msg = "gemini answer has no text candidate"
        raise LlmOutputInvalidError(msg) from exc
    if not text:
        msg = "gemini answer text is empty"
        raise LlmOutputInvalidError(msg)
    version = payload.get("modelVersion")
    return text, version if isinstance(version, str) else None
