"""Integration: ``run_stage8`` journals its HTTP calls to ``s08_calls.jsonl`` before sending."""

from __future__ import annotations

import json

import httpx
import pytest

from src.adapters.http.s08_safety_http import HttpxSafetyClient
from src.modules.execution.s08_call_journal import CALL_JOURNAL_ARTIFACT
from src.modules.execution.s08_runner import run_stage8
from src.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore
from tests.unit.modules.test_s08_step2 import _catalog_and_map

pytestmark = pytest.mark.integration

RUN_ID = "20261125T101500Z-000002"


def test_run_stage8_journals_login_calls_before_their_responses() -> None:
    store = InMemoryRunStore()
    catalog, system_map, accounts = _catalog_and_map()
    store.write_json(RUN_ID, "api_catalog.json", catalog.model_dump(mode="json"))
    store.write_json(RUN_ID, "system_map.json", system_map.model_dump(mode="json"))
    ctx = StageContext(run_id=RUN_ID, store=store)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "denied"})

    client = HttpxSafetyClient(
        "http://target.test",
        transport=httpx.MockTransport(handler),
    )

    run_stage8(ctx=ctx, http_client=client, accounts=accounts)

    lines = [
        json.loads(line)
        for line in store.read_text(RUN_ID, CALL_JOURNAL_ARTIFACT).splitlines()
        if line
    ]
    assert lines, "stage 8 must journal at least the login calls"
    requests = [line for line in lines if line["phase"] == "request"]
    responses = [line for line in lines if line["phase"] == "response"]
    assert len(requests) == len(responses)
    assert [r["seq"] for r in requests] == [r["seq"] for r in responses]
    assert all(line["kind"] == "http" for line in lines)
    assert requests[0]["data"]["path"] == "/api/v1/auth/login"
    assert responses[0]["data"]["status"] == 401
