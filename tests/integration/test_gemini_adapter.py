"""Gemini adapter against a mocked HTTP transport: no network, no real key."""

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from src.adapters.llm.gemini import DEFAULT_RETRY_SECONDS, GeminiProvider
from src.ports.llm_provider import (
    LlmModelNotFoundError,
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
    *,
    key_label: str | None = None,
) -> GeminiProvider:
    client = httpx.Client(
        base_url="https://gemini.test/v1beta",
        transport=httpx.MockTransport(handler),
    )
    recorded = waits if waits is not None else []
    return GeminiProvider(
        api_key=FAKE_KEY,
        key_label=key_label,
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


def answer(
    parts: list[str],
    finish: str | None = "STOP",
    usage: dict[str, int] | None = None,
) -> dict[str, Any]:
    """One answer, as generateContent returns it."""
    candidate: dict[str, Any] = {"content": {"parts": [{"text": text} for text in parts]}}
    if finish is not None:
        candidate["finishReason"] = finish
    body: dict[str, Any] = {"candidates": [candidate], "modelVersion": "model-x-001"}
    if usage is not None:
        body["usageMetadata"] = usage
    return body


def json_response(body: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json=body)


def test_gemini_logs_each_transient_error_without_request_or_response_data(
    caplog: pytest.LogCaptureFixture,
) -> None:
    statuses = iter([429, 503, 200])
    waits: list[float] = []

    call_ref = "20261130T100000Z-000001/s04-011"
    key_errors: list[str] = []

    def handler(http_request: httpx.Request) -> httpx.Response:
        assert call_ref.encode() not in http_request.content
        status = next(statuses)
        if status == 200:
            return json_response(answer(['{"items": []}']))
        return httpx.Response(
            status,
            headers={"Retry-After": "9"},
            json={"error": {"message": "provider-secret-detail"}},
        )

    provider(handler, waits, key_label="BAST_GEMINI_API_KEY_2").generate_structured(
        replace(request(), call_ref=call_ref, on_key_error=key_errors.append)
    )

    assert waits == [9, 9]
    assert "purpose=pass1_section attempt=1 status=429" in caplog.text
    assert "purpose=pass1_section attempt=2 status=503" in caplog.text
    assert "elapsed_ms=" in caplog.text
    assert "retry_in_seconds=9 retry_delay_source=header" in caplog.text
    assert caplog.text.count(f"call_ref={call_ref}") == 2
    assert key_errors == ["BAST_GEMINI_API_KEY_2 · HTTP 429", "BAST_GEMINI_API_KEY_2 · HTTP 503"]
    assert caplog.text.count("key_slot=BAST_GEMINI_API_KEY_2") == 2
    for private in (FAKE_KEY, "system text", "user text", "provider-secret-detail"):
        assert private not in caplog.text


def test_gemini_logs_transport_timeout_without_exception_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        msg = "private transport detail"
        raise httpx.ReadTimeout(msg)

    with pytest.raises(LlmUnavailableError, match="ReadTimeout"):
        provider(handler).generate_structured(request())

    assert "purpose=pass1_section attempt=1 transport_error=ReadTimeout" in caplog.text
    assert "elapsed_ms=" in caplog.text
    assert "private transport detail" not in caplog.text


def test_gemini_records_only_normalized_quota_categories(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={
                "error": {
                    "message": "secret provider message",
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                            "violations": [
                                {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"},
                                {"quotaId": "GenerateContentInputTokensPerModelPerMinute-FreeTier"},
                                {"quotaId": "unknown-quota-id", "subject": "private-project-id"},
                            ],
                        }
                    ],
                }
            },
        )

    with pytest.raises(LlmUnavailableError, match=r"HTTP 429 \(quota=rpd,tpm,unknown\)"):
        provider(handler).generate_structured(request())

    assert "quota=rpd,tpm,unknown" in caplog.text
    for private in ("secret provider message", "unknown-quota-id", "private-project-id"):
        assert private not in caplog.text


def test_gemini_uses_default_wait_for_nonfinite_retry_after(
    caplog: pytest.LogCaptureFixture,
) -> None:
    statuses = iter([429, 200])
    waits: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        if next(statuses) == 429:
            return httpx.Response(429, headers={"Retry-After": "NaN"})
        return json_response(answer(['{"items": []}']))

    provider(handler, waits).generate_structured(request())

    assert waits == [DEFAULT_RETRY_SECONDS]
    assert "retry_in_seconds=5 retry_delay_source=default" in caplog.text


@pytest.mark.parametrize(
    ("retry_date", "seconds"),
    [
        ("Wed, 02 Dec 2026 12:00:20 GMT", 20),
        ("Wed, 02 Dec 2026 12:05:00 GMT", 60),
        ("Wed, 02 Dec 2026 11:59:55 GMT", 0),
    ],
)
def test_gemini_reads_retry_after_as_http_date(retry_date: str, seconds: int) -> None:
    statuses = iter([503, 200])
    waits: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        if next(statuses) == 503:
            return httpx.Response(
                503,
                headers={"Date": "Wed, 02 Dec 2026 12:00:00 GMT", "Retry-After": retry_date},
            )
        return json_response(answer(['{"items": []}']))

    provider(handler, waits).generate_structured(request())

    assert waits == [seconds]


def test_success_returns_the_validated_payload_and_sends_the_schema() -> None:
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key_header"] = req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return json_response(answer(['{"items": [{"name": "apple", "count": 2}]}']))

    response = provider(handler).generate_structured(request())
    assert response.parsed == Answer(items=[Item(name="apple", count=2)])
    assert response.model == "model-x"
    assert response.model_version == "model-x-001"
    assert seen["url"] == "https://gemini.test/v1beta/models/model-x:generateContent"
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


def test_an_item_that_breaks_the_schema_is_dropped_and_reported() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return json_response(answer(['{"items": [{"name": "apple"}]}']))

    result = provider(handler).generate_structured(request())
    assert result.parsed.items == []
    assert result.dropped
    assert "dropped" in result.dropped[0]


def test_answer_that_is_not_json_raises_invalid_output() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return json_response(answer(["this is prose"]))

    with pytest.raises(LlmOutputInvalidError):
        provider(handler).generate_structured(request())


def test_answer_without_candidates_raises_invalid_output() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return json_response({"candidates": []})

    with pytest.raises(LlmOutputInvalidError):
        provider(handler).generate_structured(request())


def test_rate_limit_is_retried_after_the_advised_wait() -> None:
    calls: list[int] = []
    waits: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        del req
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "7"})
        return json_response(answer(['{"items": []}']))

    response = provider(handler, waits).generate_structured(request())
    assert response.parsed == Answer(items=[])
    assert len(calls) == 2
    assert waits == [7.0]


def test_rate_limit_gives_up_after_bounded_retries_and_caps_the_wait() -> None:
    calls: list[int] = []
    waits: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        del req
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "9999"})

    with pytest.raises(LlmUnavailableError):
        provider(handler, waits).generate_structured(request())
    assert len(calls) == 3
    assert waits == [60.0, 60.0]


def test_text_parts_of_one_answer_are_joined() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return json_response(answer(['{"items": [{"name": "app', 'le", "count": 2}]}']))

    result = provider(handler).generate_structured(request())
    assert result.parsed.items[0].name == "apple"
    assert result.model_version == "model-x-001"


def test_an_answer_without_a_finish_reason_is_unavailable() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return json_response(answer(['{"items": []}'], finish=None))

    with pytest.raises(LlmUnavailableError) as exc:
        provider(handler).generate_structured(request())
    assert "finish reason" in str(exc.value)


def test_a_rejected_answer_reports_the_finish_reason_and_token_counts() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return json_response(
            answer(
                ['{"items": [{"name": "app'],
                finish="MAX_TOKENS",
                usage={"candidatesTokenCount": 2048, "thoughtsTokenCount": 1900},
            )
        )

    with pytest.raises(LlmOutputInvalidError) as exc:
        provider(handler).generate_structured(request())
    assert "finishReason=MAX_TOKENS" in str(exc.value)
    assert "candidatesTokenCount=2048" in str(exc.value)
    assert "thoughtsTokenCount=1900" in str(exc.value)


def test_a_transient_overload_is_retried_before_giving_up() -> None:
    calls: list[int] = []
    waits: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        del req
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503)
        return json_response(answer(['{"items": []}']))

    response = provider(handler, waits).generate_structured(request())
    assert response.parsed == Answer(items=[])
    assert len(calls) == 2
    assert waits == [DEFAULT_RETRY_SECONDS]


def test_model_not_found_raises_model_error_naming_the_model_without_the_key() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={"error": {"message": "models/model-x is not found for API version v1beta"}},
        )

    with pytest.raises(LlmModelNotFoundError) as exc:
        provider(handler).generate_structured(request())

    assert "model-x" in str(exc.value)
    assert "not found" in str(exc.value)
    assert FAKE_KEY not in str(exc.value)
    assert isinstance(exc.value, LlmUnavailableError)
