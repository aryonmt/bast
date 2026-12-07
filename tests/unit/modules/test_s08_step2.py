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

    # Read-first -> workflow-precond (SCN-4) -> general mutations (SCN-2) -> account (SCN-1)
    assert results[0].scenario_id == "SCN-3"
    assert results[1].scenario_id == "SCN-4"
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


def test_optional_query_skips_llm_and_dept_alias_resolves() -> None:
    op_list = ApiOperation(
        operation_id="list_rfqs",
        method="GET",
        path="/api/v1/rfqs",
        query_params=(
            ApiParam(name="limit", location="query", schema_type="integer", required=False),
            ApiParam(name="offset", location="query", schema_type="integer", required=False),
        ),
    )
    op_dept = ApiOperation(
        operation_id="dept_summary",
        method="GET",
        path="/api/v1/departments/{dept_id}/requisition-summary",
    )
    world = WorldStateSnapshot(
        records_total=1,
        records=[
            DiscoveredRecord(
                operation_id="list_departments",
                path="/api/v1/departments",
                account="requester_ali",
                record_id="3",
            ),
        ],
    )
    scn = _scenario(
        "SCN-99",
        category="A",
        sub_check="admin_by_regular_user",
        op_id="list_rfqs",
        role="role_buyer",
    )
    llm = _ScriptedPayloadLlm([])
    query, body = build_query_and_body(op_list, scn, world, llm=llm)
    assert query == {}
    assert body is None
    assert llm.calls == 0

    path, rec = resolve_path(
        op_dept, scn, world, actor_account="manager_farzad", victim_account=None
    )
    assert path == "/api/v1/departments/3/requisition-summary"
    assert rec is not None
    assert rec.record_id == "3"


def test_nested_idor_prefers_actor_parent_and_victim_child() -> None:
    op_nested = ApiOperation(
        operation_id="update_guarantor",
        method="PUT",
        path="/api/v1/applications/{application_id}/guarantors/{guarantor_id}",
    )
    world = WorldStateSnapshot(
        records_total=4,
        records=[
            DiscoveredRecord(
                operation_id="list_applications",
                path="/api/v1/applications",
                account="customer_sara",
                record_id="2",
                owner="customer_sara",
            ),
            DiscoveredRecord(
                operation_id="list_applications",
                path="/api/v1/applications",
                account="customer_ali",
                record_id="6",
                owner="customer_ali",
            ),
            DiscoveredRecord(
                operation_id="list_guarantors",
                path="/api/v1/applications/{application_id}/guarantors",
                account="customer_sara",
                record_id="1",
                owner="customer_sara",
            ),
        ],
    )
    scn = _scenario(
        "SCN-14",
        category="B",
        sub_check="idor_modify_others",
        op_id="update_guarantor",
        role="role_buyer",
    )
    path, _ = resolve_path(
        op_nested, scn, world, actor_account="customer_ali", victim_account="customer_sara"
    )
    assert path == "/api/v1/applications/6/guarantors/1"
