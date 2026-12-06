"""Unit tests for stage 8 step 1: SafetyHttpClient, SessionManager and WorldState."""

from __future__ import annotations

import json
import threading
from typing import Any

import httpx
import pytest

from src.adapters.http.s08_safety_http import HttpxSafetyClient, SafetyLimits
from src.domain.system_map import (
    AccountRef,
    ApiCatalog,
    ApiOperation,
    AuthMapping,
    EntityLifecycle,
    RoleMapping,
    SystemMap,
)
from src.modules.execution.s08_session_manager import SessionManager
from src.modules.execution.s08_world_state import discover_world_state
from src.ports.s08_http_client import TargetHttpRequest

pytestmark = pytest.mark.unit


def _make_client(
    handler: Any,
    *,
    limits: SafetyLimits | None = None,
    cancel_event: threading.Event | None = None,
) -> HttpxSafetyClient:
    return HttpxSafetyClient(
        "http://127.0.0.1:8084",
        limits=limits,
        cancel_event=cancel_event,
        transport=httpx.MockTransport(handler),
    )


def test_safety_client_blocks_destructive_paths_but_allows_business_delete() -> None:
    seen: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path))
        return httpx.Response(200, json={"ok": True})

    client = _make_client(handler)
    r_reset = client.send(TargetHttpRequest(method="POST", path="/api/v1/admin/test-data/reset"))
    r_deact = client.send(TargetHttpRequest(method="POST", path="/api/v1/users/1/deactivate"))
    r_del = client.send(TargetHttpRequest(method="DELETE", path="/api/v1/bids/42"))

    assert r_reset.blocked_reason == "destructive_endpoint_blocked"
    assert r_deact.blocked_reason == "destructive_endpoint_blocked"
    assert r_del.blocked_reason is None
    assert r_del.status == 200
    assert seen == [("DELETE", "/api/v1/bids/42")]
    assert client.stats()["blocked"] == 2
    assert client.stats()["sent"] == 1


def test_safety_client_enforces_read_only_budget_cancel_and_csv() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/reports":
            return httpx.Response(
                200,
                headers={"content-type": "text/csv"},
                content=b"id,national_id\n1,0012345678\n",
            )
        return httpx.Response(200, json={"ok": True})

    cancel = threading.Event()
    client = _make_client(
        handler,
        limits=SafetyLimits(max_total_requests=2, read_only=True),
        cancel_event=cancel,
    )
    assert client.send(TargetHttpRequest(method="POST", path="/api/v1/offers")).blocked_reason == (
        "read_only_mode"
    )
    csv_resp = client.send(
        TargetHttpRequest(method="GET", path="/api/v1/reports", query={"format": "csv"})
    )
    assert csv_resp.status == 200
    assert "0012345678" in csv_resp.text
    assert csv_resp.json_data is None

    assert client.send(TargetHttpRequest(method="GET", path="/api/v1/items")).status == 200
    assert client.send(TargetHttpRequest(method="GET", path="/api/v1/items")).blocked_reason == (
        "budget_exhausted"
    )
    cancel.set()
    assert client.send(TargetHttpRequest(method="GET", path="/api/v1/items")).blocked_reason == (
        "cancelled"
    )


def test_session_manager_and_world_state_discovery() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/auth/login":
            body = json.loads(req.content)
            return httpx.Response(200, json={"access_token": f"tok-{body['username']}"})
        if req.url.path == "/api/v1/surveys":
            auth = req.headers.get("authorization", "")
            if auth == "Bearer tok-reviewer_mina":
                return httpx.Response(
                    200,
                    json=[{"id": "S-1", "owner": "surveyor_sara", "status": "draft"}],
                )
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    catalog = ApiCatalog(
        openapi_version="3.1.0",
        openapi_hash="sha256:test",
        operations=(
            ApiOperation(operation_id="login", method="POST", path="/api/v1/auth/login"),
            ApiOperation(operation_id="list_surveys", method="GET", path="/api/v1/surveys"),
        ),
    )
    system_map = SystemMap(
        run_id="r1",
        document_hash="sha256:d",
        snapshot_id="s1",
        openapi_hash="sha256:test",
        catalog_operation_count=2,
        auth=AuthMapping(
            operation_id="login",
            username_field="username",
            credential_field=None,
            auth_response_field="access_token",
            status="mapped",
        ),
        entity_lifecycles=(
            EntityLifecycle(
                resource_id="survey",
                list_search_ops=["list_surveys"],
                observer_role="role_reviewer",
            ),
        ),
        role_mappings=(
            RoleMapping(
                role_id="role_surveyor",
                role_name="surveyor",
                account_usernames=["surveyor_ali", "surveyor_sara"],
                status="mapped",
            ),
            RoleMapping(
                role_id="role_reviewer",
                role_name="reviewer",
                account_usernames=["reviewer_mina"],
                status="mapped",
            ),
        ),
    )
    accounts = (
        AccountRef(role="surveyor", username="surveyor_ali"),
        AccountRef(role="surveyor", username="surveyor_sara"),
        AccountRef(role="reviewer", username="reviewer_mina"),
    )
    client = _make_client(handler)
    sessions = SessionManager(
        http_client=client, catalog=catalog, system_map=system_map, accounts=accounts
    )
    records = sessions.authenticate_all()

    assert len(records) == 3
    assert all(r.authenticated for r in records)
    assert sessions.actor_and_victim("role_surveyor") == ("surveyor_ali", "surveyor_sara")
    assert all("tok-" not in json.dumps(r.model_dump()) for r in records)

    world = discover_world_state(
        http_client=client, catalog=catalog, system_map=system_map, sessions=sessions
    )
    assert world.records_total == 1
    assert world.records[0].record_id == "S-1"
    assert world.records[0].owner == "surveyor_sara"
    assert world.records[0].state == "draft"
