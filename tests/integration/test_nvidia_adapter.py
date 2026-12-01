"""NVIDIA adapter against a mocked HTTP transport: no network, no real key."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from bast_agent.adapters.llm.nvidia import NvidiaProvider
from bast_agent.ports.llm_provider import (
    LlmOutputInvalidError,
    LlmRequest,
    LlmUnavailableError,
)

pytestmark = pytest.mark.integration

FAKE_KEY = "nvapi-test-key-not-real-0001"


class Item(BaseModel):
    """One counted item."""

    name: str
    count: int


class Answer(BaseModel):
    """Answer schema of the adapter tests."""

    items: list[Item]


def provider(handler: Callable[[httpx.Request], httpx.Response]) -> NvidiaProvider:
    client = httpx.Client(
        base_url="https://nvidia.test/v1",
        transport=httpx.MockTransport(handler),
    )
    return NvidiaProvider(api_key=FAKE_KEY, model="model-x", client=client)


def request() -> LlmRequest[Answer]:
    return LlmRequest(
        system_prompt="system text",
        user_prompt="user text",
        response_schema=Answer,
        temperature=0.0,
    )


def ok_body(text: str) -> dict[str, Any]:
    return {
        "model": "model-x-2026",
        "choices": [{"message": {"role": "assistant", "content": text}}],
    }


def test_success_returns_the_validated_payload_and_sends_the_schema() -> None:
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["auth"] = req.headers.get("authorization")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=ok_body('{"items": [{"name": "apple", "count": 2}]}'))

    response = provider(handler).generate_structured(request())
    assert response.parsed == Answer(items=[Item(name="apple", count=2)])
    assert response.model == "model-x"
    assert response.model_version == "model-x-2026"
    assert seen["url"].endswith("/chat/completions")
    assert seen["auth"] == f"Bearer {FAKE_KEY}"
    body = seen["body"]
    assert body["model"] == "model-x"
    assert body["temperature"] == 0.0
    assert body["response_format"]["type"] == "json_schema"
    assert "items" in body["response_format"]["json_schema"]["schema"]["properties"]
    assert FAKE_KEY not in json.dumps(body)


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 503])
def test_unavailable_statuses_raise_unavailable_without_the_key(status: int) -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": FAKE_KEY})

    with pytest.raises(LlmUnavailableError) as exc:
        provider(handler).generate_structured(request())
    assert FAKE_KEY not in str(exc.value)


def test_bad_request_is_reported_as_unavailable_with_a_clear_message() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "schema not supported"})

    with pytest.raises(LlmUnavailableError, match="HTTP 400"):
        provider(handler).generate_structured(request())


def test_network_failure_raises_unavailable() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        msg = "no route"
        raise httpx.ConnectError(msg, request=req)

    with pytest.raises(LlmUnavailableError):
        provider(handler).generate_structured(request())


def test_an_item_that_breaks_the_schema_is_dropped_and_reported() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ok_body('{"items": [{"name": "apple"}]}'))

    result = provider(handler).generate_structured(request())
    assert result.parsed.items == []
    assert result.dropped
    assert "dropped" in result.dropped[0]


def test_answer_without_message_content_raises_invalid_output() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": ""}}]})

    with pytest.raises(LlmOutputInvalidError):
        provider(handler).generate_structured(request())
