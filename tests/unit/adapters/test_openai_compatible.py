"""Unit tests for ``OpenAICompatibleProvider``: the OpenAI chat-completions protocol, offline.

``httpx.MockTransport`` replaces the network. The key must travel only in the Authorization header.
"""

import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import BaseModel

from bast_agent.adapters.llm.openai_compatible import (
    DEFAULT_TIMEOUT_SECONDS,
    OpenAICompatibleProvider,
)
from bast_agent.ports.llm_provider import LlmOutputInvalidError, LlmRequest, LlmUnavailableError

pytestmark = pytest.mark.unit

BASE = "https://gateway.example/v1"
KEY = "sk-test-not-a-real-key"


class _Answer(BaseModel):
    verdict: str
    count: int


def _request() -> LlmRequest[_Answer]:
    return LlmRequest(
        system_prompt="Answer as JSON.",
        user_prompt="Count the rules.",
        response_schema=_Answer,
        temperature=0.0,
        purpose="test",
    )


def _provider(
    handler: Callable[[httpx.Request], httpx.Response],
) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        base_url=BASE,
        api_key=KEY,
        model="gpt-5.6-luna",
        client=httpx.Client(base_url=BASE, transport=httpx.MockTransport(handler)),
    )


def _ok(content: str, model: str = "gpt-5.6-luna") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"message": {"role": "assistant", "content": content}}],
        },
    )


def test_request_goes_to_chat_completions_with_bearer_key_and_model():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok('{"verdict": "pass", "count": 2}')

    _provider(handler).generate_structured(_request())

    sent = seen[0]
    assert str(sent.url) == f"{BASE}/chat/completions"
    assert sent.method == "POST"
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(sent.content)
    assert body["model"] == "gpt-5.6-luna"
    assert body["temperature"] == 0.0
    assert body["messages"][0] == {"role": "system", "content": "Answer as JSON."}
    assert body["messages"][1] == {"role": "user", "content": "Count the rules."}


def test_valid_answer_is_parsed_and_reports_the_model_that_answered():
    provider = _provider(lambda request: _ok('{"verdict": "pass", "count": 2}', "gpt-5.6-luna"))

    result = provider.generate_structured(_request())

    assert result.parsed == _Answer(verdict="pass", count=2)
    assert result.model == "gpt-5.6-luna"
    assert result.raw_text == '{"verdict": "pass", "count": 2}'


def test_answer_that_breaks_the_schema_is_invalid_output():
    provider = _provider(lambda request: _ok('{"verdict": "pass"}'))
    with pytest.raises(LlmOutputInvalidError, match="schema"):
        provider.generate_structured(_request())


def test_answer_that_is_not_json_is_invalid_output():
    provider = _provider(lambda request: _ok("sorry, no JSON here"))
    with pytest.raises(LlmOutputInvalidError):
        provider.generate_structured(_request())


def test_empty_content_is_invalid_output():
    provider = _provider(lambda request: _ok(""))
    with pytest.raises(LlmOutputInvalidError, match="empty"):
        provider.generate_structured(_request())


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 503])
def test_gateway_refusals_and_outages_are_unavailable(status):
    provider = _provider(lambda request: httpx.Response(status, text="no"))
    with pytest.raises(LlmUnavailableError):
        provider.generate_structured(_request())


def test_connection_failure_is_unavailable_and_never_shows_the_key():
    def handler(request: httpx.Request) -> httpx.Response:
        msg = f"refused for {request.headers['authorization']}"
        raise httpx.ConnectError(msg, request=request)

    provider = _provider(handler)
    with pytest.raises(LlmUnavailableError) as info:
        provider.generate_structured(_request())
    assert KEY not in str(info.value)


def test_non_json_answer_keeps_its_text_for_diagnosis():
    provider = _provider(lambda request: _ok("sorry, no JSON here"))
    with pytest.raises(LlmOutputInvalidError) as failed:
        provider.generate_structured(_request())
    assert failed.value.raw_text == "sorry, no JSON here"


def test_gateway_timeout_is_five_minutes():
    assert DEFAULT_TIMEOUT_SECONDS == 300.0


def test_json_wrapped_in_a_code_fence_or_prose_is_accepted():
    fenced = 'Here you go:\n```json\n{"verdict": "ok", "count": 2}\n```'
    provider = _provider(lambda request: _ok(fenced))
    result = provider.generate_structured(_request())
    assert result.parsed == _Answer(verdict="ok", count=2)
