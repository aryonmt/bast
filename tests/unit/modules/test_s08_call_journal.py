"""Unit tests for the stage-8 call journal: HTTP and LLM calls are logged before they run."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import BaseModel

from src.kernel.hashing import sha256_hex
from src.kernel.redaction import Redactor
from src.modules.execution.s08_call_journal import (
    CallJournal,
    RecordingHttpClient,
    RecordingLlmProvider,
)
from src.ports.llm_provider import LlmOutputInvalidError, LlmRequest, LlmResponse
from src.ports.s08_http_client import TargetHttpRequest, TargetHttpResponse
from tests.fakes.llm import ScriptedLlm

pytestmark = pytest.mark.unit

TOKEN = "tok-SECRET-123456"


class _Answer(BaseModel):
    value: str = ""


class _FakeHttp:
    """Answers every request with a scripted response and reports what the journal saw."""

    def __init__(self, response: TargetHttpResponse | None = None, error: Exception | None = None):
        self._response = response or TargetHttpResponse(status=200, text="{}", json_data={})
        self._error = error
        self.journal_lines_at_send: list[int] = []
        self._lines: list[str] | None = None

    def watch(self, lines: list[str]) -> None:
        self._lines = lines

    def send(self, request: TargetHttpRequest) -> TargetHttpResponse:
        if self._lines is not None:
            self.journal_lines_at_send.append(len(self._lines))
        if self._error is not None:
            raise self._error
        return self._response

    def stats(self) -> dict[str, int]:
        return {"sent": 0}

    def close(self) -> None:
        return None


def _journal(lines: list[str]) -> CallJournal:
    return CallJournal(lines.append, redact=Redactor())


def _parse(lines: list[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in lines]


def test_request_line_is_written_before_the_call_is_sent() -> None:
    lines: list[str] = []
    inner = _FakeHttp()
    inner.watch(lines)
    client = RecordingHttpClient(inner, _journal(lines))

    client.send(TargetHttpRequest(method="GET", path="/api/orders"))

    assert inner.journal_lines_at_send == [1]
    assert _parse(lines)[0]["phase"] == "request"
    assert len(lines) == 2


def test_request_and_response_share_seq_and_secrets_are_masked() -> None:
    lines: list[str] = []
    client = RecordingHttpClient(_FakeHttp(), _journal(lines))

    client.send(
        TargetHttpRequest(
            method="POST",
            path="/api/login",
            json_body={"username": "alice", "password": "hunter2-very-secret"},
            bearer_token=TOKEN,
        )
    )

    request_line, response_line = _parse(lines)
    assert request_line["seq"] == response_line["seq"]
    assert request_line["kind"] == "http"
    assert request_line["data"]["body"]["password"] == "[REDACTED]"
    assert request_line["data"]["body"]["username"] == "alice"
    assert request_line["data"]["auth"] is True
    assert response_line["data"]["status"] == 200
    raw = "\n".join(lines)
    assert "hunter2-very-secret" not in raw
    assert TOKEN not in raw


def test_failed_call_is_recorded_then_reraised() -> None:
    lines: list[str] = []
    client = RecordingHttpClient(_FakeHttp(error=ConnectionError("refused")), _journal(lines))

    with pytest.raises(ConnectionError):
        client.send(TargetHttpRequest(method="GET", path="/api/orders"))

    response_line = _parse(lines)[1]
    assert response_line["phase"] == "response"
    assert response_line["data"]["error"] == "ConnectionError"


def test_blocked_request_is_recorded_with_its_reason() -> None:
    lines: list[str] = []
    blocked = TargetHttpResponse(blocked_reason="destructive_endpoint_blocked")
    client = RecordingHttpClient(_FakeHttp(response=blocked), _journal(lines))

    client.send(TargetHttpRequest(method="POST", path="/api/reset"))

    assert _parse(lines)[1]["data"]["blocked_by_safety"] == "destructive_endpoint_blocked"


def test_llm_call_records_prompt_and_parsed_answer() -> None:
    lines: list[str] = []
    llm = RecordingLlmProvider(ScriptedLlm(), _journal(lines))
    request = LlmRequest(
        system_prompt="system text",
        user_prompt="user text",
        response_schema=_Answer,
        purpose="s08_body",
        call_ref="call-7",
    )

    llm.generate_structured(request)

    request_line, response_line = _parse(lines)
    assert request_line["kind"] == "llm"
    assert request_line["data"]["purpose"] == "s08_body"
    assert request_line["data"]["call_ref"] == "call-7"
    assert request_line["data"]["user_prompt"] == "user text"
    assert "system text" not in "\n".join(lines)
    assert request_line["data"]["system_prompt_sha256"] == sha256_hex("system text")
    assert response_line["seq"] == request_line["seq"]
    assert response_line["data"]["parsed"] == {"value": ""}
    assert response_line["data"]["model"] == "scripted"


class _InvalidOutputLlm:
    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        msg = "schema mismatch"
        raise LlmOutputInvalidError(msg, raw_text='{"value": 3')


def test_invalid_llm_output_keeps_raw_text_for_diagnosis() -> None:
    lines: list[str] = []
    llm = RecordingLlmProvider(_InvalidOutputLlm(), _journal(lines))
    request = LlmRequest(system_prompt="s", user_prompt="u", response_schema=_Answer)

    with pytest.raises(LlmOutputInvalidError):
        llm.generate_structured(request)

    response_line = _parse(lines)[1]
    assert response_line["data"]["error_class"] == "LlmOutputInvalidError"
    assert response_line["data"]["raw_text"] == '{"value": 3'


def test_response_preview_masks_secret_fields_in_json_bodies() -> None:
    lines: list[str] = []
    body = {"user": "alice", "password": "hunter2-very-secret"}
    inner = _FakeHttp(response=TargetHttpResponse(status=200, json_data=body, text=""))
    client = RecordingHttpClient(inner, _journal(lines))

    client.send(TargetHttpRequest(method="GET", path="/api/me"))

    raw = "\n".join(lines)
    assert "hunter2-very-secret" not in raw
    assert _parse(lines)[1]["data"]["body_preview"].count("alice") == 1


def test_text_body_preview_masks_secret_fields() -> None:
    lines: list[str] = []
    text = '{"access_token": "abc.def.ghi-secret", "ok": true}'
    inner = _FakeHttp(response=TargetHttpResponse(status=200, text=text))
    client = RecordingHttpClient(inner, _journal(lines))

    client.send(TargetHttpRequest(method="POST", path="/api/login"))

    assert "abc.def.ghi-secret" not in "\n".join(lines)


def test_llm_raw_text_masks_secret_fields_in_json() -> None:
    lines: list[str] = []
    llm = RecordingLlmProvider(_RawFailingLlm(), _journal(lines))
    request = LlmRequest(system_prompt="s", user_prompt="u", response_schema=_Answer)

    with pytest.raises(LlmOutputInvalidError):
        llm.generate_structured(request)

    assert "sk-leaked-value-123" not in "\n".join(lines)


class _RawFailingLlm:
    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        msg = "schema mismatch"
        raise LlmOutputInvalidError(msg, raw_text='{"api_key": "sk-leaked-value-123"')
