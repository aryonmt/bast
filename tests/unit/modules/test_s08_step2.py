"""Unit tests for stage 8 step 2: ordering, deterministic fast path, 422 repair and safety."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from src.adapters.http.s08_safety_http import HttpxSafetyClient
from src.domain.s08_execution import DiscoveredRecord, WorldStateSnapshot
from src.domain.scenarios import ApiBinding, RequiredEvidence, SecurityScenario
from src.domain.system_map import (
    AccountRef,
    ApiCatalog,
    ApiField,
    ApiOperation,
    ApiParam,
    AuthMapping,
    EntityLifecycle,
    RoleMapping,
    SystemMap,
)
from src.modules.execution.s08_payload_builder import (
    RequestPlanDraft,
    build_query_and_body,
    resolve_path,
)
from src.modules.execution.s08_scenario_executor import ExecutionDeps, execute_scenarios
from src.modules.execution.s08_session_manager import SessionManager
from src.modules.execution.s08_world_state import discover_world_state
from src.ports.llm_provider import LlmRequest, LlmResponse

pytestmark = pytest.mark.unit


class _ScriptedPayloadLlm:
    def __init__(self, drafts: list[RequestPlanDraft]) -> None:
        self._drafts = list(drafts)
        self.calls = 0
        self.prompts: list[str] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.calls += 1
        self.prompts.append(request.user_prompt)
        draft = self._drafts.pop(0)
        parsed = request.response_schema.model_validate(draft.model_dump())
        return LlmResponse(
            parsed=parsed,
            raw_text="{}",
            model="fake",
            model_version="1",
            duration_ms=1,
        )


def _catalog_and_map() -> tuple[ApiCatalog, SystemMap, tuple[AccountRef, ...]]:
    catalog = ApiCatalog(
        openapi_version="3.1.0",
        openapi_hash="sha256:t",
        operations=(
            ApiOperation(operation_id="login", method="POST", path="/api/v1/auth/login"),
            ApiOperation(operation_id="get_offer", method="GET", path="/api/v1/offers/{offer_id}"),
            ApiOperation(
                operation_id="accept_offer",
                method="POST",
                path="/api/v1/offers/{offer_id}/accept",
            ),
            ApiOperation(
                operation_id="create_offer",
                method="POST",
                path="/api/v1/properties/{property_id}/offers",
                request_body_fields=(
                    ApiField(name="amount", schema_type="integer", required=True),
                ),
            ),
            ApiOperation(operation_id="update_me", method="PATCH", path="/api/v1/users/me"),
            ApiOperation(operation_id="reset_all", method="POST", path="/api/v1/admin/reset"),
        ),
    )
    system_map = SystemMap(
        run_id="r1",
        document_hash="sha256:d",
        snapshot_id="s1",
        openapi_hash="sha256:t",
        catalog_operation_count=6,
        auth=AuthMapping(
            operation_id="login",
            username_field="username",
            credential_field=None,
            auth_response_field="access_token",
            status="mapped",
        ),
        entity_lifecycles=(
            EntityLifecycle(resource_id="offer", read_op="get_offer", observer_role="role_owner"),
        ),
        role_mappings=(
            RoleMapping(
                role_id="role_buyer",
                role_name="buyer",
                account_usernames=["buyer_nima", "buyer_leyla"],
                status="mapped",
            ),
            RoleMapping(
                role_id="role_owner",
                role_name="owner",
                account_usernames=["owner_ali"],
                status="mapped",
            ),
        ),
    )
    accounts = (
        AccountRef(role="buyer", username="buyer_nima"),
        AccountRef(role="buyer", username="buyer_leyla"),
        AccountRef(role="owner", username="owner_ali"),
    )
    return catalog, system_map, accounts


def _scenario(
    scn_id: str,
    *,
    category: Any,
    sub_check: Any,
    op_id: str,
    role: str,
    binding_status: Any = "bound",
) -> SecurityScenario:
    return SecurityScenario(
        id=scn_id,
        category=category,
        sub_check=sub_check,
        title=f"Scenario {scn_id}",
        source_kind="matrix_claim",
        actor_role=role,
        target_resource="offer",
        target_action="read",
        expected_behavior="denied",
        required_evidence=RequiredEvidence(
            evidence_type="state_is", description="check", baseline_read_op="get_offer"
        ),
        severity="high",
        api_binding=ApiBinding(
            operation_ids=[op_id] if op_id else [],
            binding_status=binding_status,
        ),
    )


def test_read_first_ordering_repeat_op_422_repair_and_safety() -> None:
    call_log: list[tuple[str, str]] = []
    create_attempts = 0
    offer_state = {"status": "pending"}

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal create_attempts
        if req.url.path == "/api/v1/auth/login":
            body = json.loads(req.content)
            return httpx.Response(200, json={"access_token": f"tok-{body['username']}"})
        call_log.append((req.method, req.url.path))
        if req.url.path == "/api/v1/offers/2" and req.method == "GET":
            return httpx.Response(200, json={"id": 2, **offer_state})
        if req.url.path == "/api/v1/offers/2/accept":
            offer_state["status"] = "accepted"
            return httpx.Response(200, json={"status": "accepted"})
        if req.url.path == "/api/v1/properties/10/offers":
            create_attempts += 1
            if create_attempts == 1:
                return httpx.Response(422, json={"detail": "amount must be positive"})
            return httpx.Response(201, json={"id": 99})
        return httpx.Response(403, json={"detail": "forbidden"})

    catalog, system_map, accounts = _catalog_and_map()
    client = HttpxSafetyClient("http://127.0.0.1:8083", transport=httpx.MockTransport(handler))
    sessions = SessionManager(
        http_client=client, catalog=catalog, system_map=system_map, accounts=accounts
    )
    sessions.authenticate_all()
    world = WorldStateSnapshot(
        records_total=2,
        records=[
            DiscoveredRecord(
                operation_id="list_offers",
                path="/api/v1/offers",
                account="buyer_leyla",
                record_id="2",
                owner="buyer_leyla",
                state="pending",
            ),
            DiscoveredRecord(
                operation_id="list_properties",
                path="/api/v1/properties",
                account="owner_ali",
                record_id="10",
                owner="owner_ali",
                state="published",
            ),
        ],
    )
    llm = _ScriptedPayloadLlm(
        [
            RequestPlanDraft(json_body={"amount": -5}),
            RequestPlanDraft(json_body={"amount": 5000}),
        ]
    )
    scenarios = [
        _scenario(
            "SCN-1",
            category="A",
            sub_check="privilege_escalation",
            op_id="update_me",
            role="role_buyer",
        ),
        _scenario(
            "SCN-2",
            category="D",
            sub_check="repeat_sensitive_op",
            op_id="accept_offer",
            role="role_owner",
        ),
        _scenario(
            "SCN-3",
            category="B",
            sub_check="idor_read_others",
            op_id="get_offer",
            role="role_buyer",
        ),
        _scenario(
            "SCN-4",
            category="C",
            sub_check="skip_mandatory_step",
            op_id="create_offer",
            role="role_buyer",
        ),
        _scenario(
            "SCN-5",
            category="A",
            sub_check="admin_by_regular_user",
            op_id="reset_all",
            role="role_buyer",
        ),
        _scenario(
            "SCN-6",
            category="E",
            sub_check="alternate_path_leak",
            op_id="",
            role="role_buyer",
            binding_status="unmapped",
        ),
    ]
    deps = ExecutionDeps(
        catalog=catalog,
        system_map=system_map,
        sessions=sessions,
        world=world,
        http_client=client,
        llm=llm,
    )
    results = execute_scenarios(scenarios, deps)
    by_id = {r.scenario_id: r for r in results}

    # Read-first: SCN-3 (GET) runs before mutating SCN-2/SCN-4, and update_me runs after mutating
    assert results[0].scenario_id == "SCN-3"
    assert results[-2].scenario_id == "SCN-1"
    assert by_id["SCN-3"].status == "executed"
    assert by_id["SCN-3"].victim_account == "buyer_leyla"
    assert by_id["SCN-2"].status == "executed"
    assert len(by_id["SCN-2"].exchanges) == 2
    assert by_id["SCN-2"].before_state == {"id": 2, "status": "pending"}
    assert by_id["SCN-2"].after_state == {"id": 2, "status": "accepted"}
    assert by_id["SCN-4"].status == "executed"
    assert [ex.status for ex in by_id["SCN-4"].exchanges] == [422, 201]
    assert '"amount": -5' in by_id["SCN-4"].exchanges[0].request_body_preview
    assert "previous_request_body" in llm.prompts[1]
    assert llm.calls == 2
    assert by_id["SCN-5"].status == "blocked_by_safety"
    assert by_id["SCN-6"].status == "skipped"


def test_generic_owner_detection_parent_segment_and_zero_llm_optional_query() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/auth/login":
            body = json.loads(req.content)
            return httpx.Response(200, json={"access_token": f"tok-{body['username']}"})
        if req.url.path == "/api/v1/tickets":
            return httpx.Response(
                200,
                json=[
                    {"id": 1, "assignee_ref": "user_a", "status": "open"},
                    {"id": 2, "assignee_ref": "user_b", "status": "open"},
                ],
            )
        return httpx.Response(404)

    catalog = ApiCatalog(
        openapi_version="3.1.0",
        openapi_hash="sha256:g",
        operations=(
            ApiOperation(operation_id="login", method="POST", path="/api/v1/auth/login"),
            ApiOperation(
                operation_id="list_tickets",
                method="GET",
                path="/api/v1/tickets",
                query_params=(
                    ApiParam(name="limit", location="query", schema_type="integer", required=False),
                ),
            ),
            ApiOperation(
                operation_id="get_ticket_note",
                method="GET",
                path="/api/v1/tickets/{tkt_id}/notes",
            ),
        ),
    )
    system_map = SystemMap(
        run_id="r2",
        document_hash="sha256:d",
        snapshot_id="s2",
        openapi_hash="sha256:g",
        catalog_operation_count=3,
        auth=AuthMapping(
            operation_id="login",
            username_field="username",
            credential_field=None,
            auth_response_field="access_token",
            status="mapped",
        ),
        role_mappings=(
            RoleMapping(
                role_id="role_u",
                role_name="member",
                account_usernames=["user_a", "user_b"],
                status="mapped",
            ),
        ),
    )
    accounts = (
        AccountRef(role="member", username="user_a"),
        AccountRef(role="member", username="user_b"),
    )
    client = HttpxSafetyClient("http://127.0.0.1:8089", transport=httpx.MockTransport(handler))
    sessions = SessionManager(
        http_client=client, catalog=catalog, system_map=system_map, accounts=accounts
    )
    sessions.authenticate_all()
    world = discover_world_state(
        http_client=client, catalog=catalog, system_map=system_map, sessions=sessions
    )
    assert [r.owner for r in world.records] == ["user_a", "user_b"]

    scn_idor = _scenario(
        "SCN-99",
        category="B",
        sub_check="idor_read_others",
        op_id="get_ticket_note",
        role="role_u",
    )
    path, rec = resolve_path(
        catalog.operations[2], scn_idor, world, actor_account="user_a", victim_account="user_b"
    )
    assert path == "/api/v1/tickets/2/notes"
    assert rec is not None
    assert rec.owner == "user_b"

    llm = _ScriptedPayloadLlm([])
    query, body = build_query_and_body(catalog.operations[1], scn_idor, world, llm=llm)
    assert query == {}
    assert body is None
    assert llm.calls == 0
