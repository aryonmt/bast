"""A stage 4 model call must not hide additional network attempts."""

import httpx
import pytest
from pydantic import BaseModel

from bast_agent.adapters.llm.gemini import GeminiProvider
from bast_agent.ports.llm_provider import LlmError, LlmRequest

pytestmark = pytest.mark.unit


class Answer(BaseModel):
    value: str


@pytest.mark.parametrize("status", [429, 503])
def test_budgeted_stage4_request_makes_one_network_attempt(status: int) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status)

    client = httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler))
    provider = GeminiProvider(api_key="fake", model="fake", client=client, sleep=lambda _: None)
    request = LlmRequest(
        system_prompt="s",
        user_prompt="u",
        response_schema=Answer,
        purpose="review_business_document_source",
    )
    with pytest.raises(LlmError):
        provider.generate_structured(request)
    assert calls == 1
