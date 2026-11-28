"""Gemini adapter against a mocked HTTP transport: no network, no real key."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from bast_agent.adapters.llm.gemini import GeminiProvider
from bast_agent.ports.llm_provider import (
    LlmOutputInvalidError,
    LlmRequest,
    LlmUnavailableError,
)

pytestmark = pytest.mark.integration

FAKE_KEY = "test-key-not-real-0001"


class Item(BaseModel):
    name: str
    count: int


class Answer(BaseModel):
    items: list[Item]


def provider(
    handler: Callable[[httpx.Request], httpx.Response],
    waits: list[float] | None = None,
) -> GeminiProvider:
    client = httpx.Client(
        base_url="https://gemini.test/v1beta",
        transport=httpx.MockTransport(handler),
    )
    recorded = waits if waits is not None else []
    return GeminiProvider(
        api_key=FAKE_KEY,
        model="model-x",
        client=client,
        sleep=recorded.append,
    )


def request() -> LlmRequest[Answer]:
    return LlmRequest(
        system_prompt="system text",
        user_prompt="user text",
        response_schema=Answer,
        temperature=0.0,
        purpose="pass1_section",
    )


def ok_body(text: str) -> dict[str, object]:
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}}],
        "modelVersion": "model-x-001",
    }


def test_success_returns_the_validated_payload_and_sends_the_schema() -> None:
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key_header"] = req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=ok_body('{"items": [{"name": "apple", "count": 2}]}'))

    response = provider(handler).generate_structured(request())
    assert response.parsed == Answer(items=[Item(name="apple", count=2)])
    assert response.model == "model-x"
    assert response.model_version == "model-x-001"
    assert seen["url"].endswith("/models/model-x:generateContent")
    assert seen["key_header"] == FAKE_KEY
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["generationConfig"]["temperature"] == 0.0
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "items" in body["generationConfig"]["responseJsonSchema"]["properties"]
    assert FAKE_KEY not in json.dumps(body)


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 503])
def test_unavailable_statuses_raise_unavailable_without_the_key(status: int) -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "x"}})

    with pytest.raises(LlmUnavailableError) as exc:
        provider(handler).generate_structured(request())
    assert FAKE_KEY not in str(exc.value)


def test_network_failure_raises_unavailable() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        msg = "no route"
        raise httpx.ConnectError(msg, request=req)

    with pytest.raises(LlmUnavailableError):
        provider(handler).generate_structured(request())


def test_answer_that_breaks_the_schema_raises_invalid_output() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ok_body('{"items": [{"name": "apple"}]}'))

    with pytest.raises(LlmOutputInvalidError):
        provider(handler).generate_structured(request())


def test_answer_that_is_not_json_raises_invalid_output() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ok_body("this is prose"))

    with pytest.raises(LlmOutputInvalidError):
        provider(handler).generate_structured(request())


def test_answer_without_candidates_raises_invalid_output() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": []})

    with pytest.raises(LlmOutputInvalidError):
        provider(handler).generate_structured(request())


def test_rate_limit_is_retried_after_the_advised_wait() -> None:
    calls: list[int] = []
    waits: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "7"})
        return httpx.Response(200, json=ok_body('{"items": []}'))

    response = provider(handler, waits).generate_structured(request())
    assert response.parsed == Answer(items=[])
    assert len(calls) == 2
    assert waits == [7.0]


def test_rate_limit_gives_up_after_bounded_retries_and_caps_the_wait() -> None:
    calls: list[int] = []
    waits: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "9999"})

    with pytest.raises(LlmUnavailableError):
        provider(handler, waits).generate_structured(request())
    assert len(calls) == 3
    assert waits == [60.0, 60.0]
