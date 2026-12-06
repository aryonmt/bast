"""Integration tests for stage 6 (``s06_system_map``) over a verified stage-5 package."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from src.domain.system_map import (
    AccountRef,
    AuthMapping,
    EntityLifecycle,
    OperationMapping,
    RoleMapping,
    SystemMapDraft,
)
from src.kernel.errors import OpenApiMissingError
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis.analysis_package import publish_manifest
from src.modules.scenario_gen.s06_system_map import SystemMapStage
from src.modules.stage import StageContext
from src.ports.llm_provider import LlmOutputInvalidError, LlmRequest, LlmResponse
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FixedMapLlm:
    def __init__(self, draft: SystemMapDraft) -> None:
        self._draft = draft
        self.calls: list[LlmRequest[BaseModel]] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.calls.append(request)
        parsed = request.response_schema.model_validate(self._draft.model_dump(mode="json"))
        return LlmResponse(
            parsed=parsed,
            raw_text=self._draft.model_dump_json(),
            model="fake",
            model_version="fake-1",
            duration_ms=1,
        )


def _seed_stage5_package(ctx: StageContext) -> None:
    doc_hash = "sha256:doc123"
    snap_id = "snap-01"
    blocks = {
        "schema_version": "1.1",
        "run_id": ctx.run_id,
        "document_hash": doc_hash,
        "blocks": [],
    }
    model = {
        "schema_version": "1.0",
        "run_id": ctx.run_id,
        "document_hash": doc_hash,
        "entities": [
            {
                "local_id": "entity_01",
                "name": "Property",
                "aliases": ["ملک"],
                "source_blocks": ["B-01-01"],
            }
        ],
        "business_roles": [
            {"local_id": "role_01", "name": "Owner", "source_blocks": ["B-01-01"]},
            {"local_id": "role_02", "name": "Reviewer", "source_blocks": ["B-01-01"]},
        ],
        "business_fields": [],
    }
    ctx.write_json("blocks.json", blocks)
    ctx.write_json("model.json", model)
    inputs = {
        name: f"sha256:{sha256_hex(ctx.store.read_bytes(ctx.run_id, name))}"
        for name in ("blocks.json", "model.json")
    }
    ctx.write_json(
        "analysis_intake.json",
        {
            "schema_version": "1.0",
            "run_id": ctx.run_id,
            "document_hash": doc_hash,
            "inputs": inputs,
            "override_digest": None,
        },
    )
    intake_digest = f"sha256:{sha256_hex(ctx.store.read_bytes(ctx.run_id, 'analysis_intake.json'))}"
    ctx.write_json(
        "source_review.json",
        {
            "schema_version": "1.1",
            "run_id": ctx.run_id,
            "document_hash": doc_hash,
            "intake_digest": intake_digest,
            "coverage_complete": True,
        },
    )
    source_digest = f"sha256:{sha256_hex(ctx.store.read_bytes(ctx.run_id, 'source_review.json'))}"
    ctx.write_json(
        "semantic_model.json",
        {
            "schema_version": "1.1",
            "run_id": ctx.run_id,
            "document_hash": doc_hash,
            "snapshot_id": snap_id,
            "snapshot": {"snapshot_id": snap_id, "claims": []},
        },
    )
    ctx.write_json(
        "semantic_review.json",
        {
            "schema_version": "1.1",
            "run_id": ctx.run_id,
            "document_hash": doc_hash,
            "snapshot_id": snap_id,
            "source_review_digest": source_digest,
            "coverage_complete": True,
            "semantic_complete": True,
        },
    )
    ctx.write_json(
        "matrix.json",
        {
            "schema_version": "1.0",
            "run_id": ctx.run_id,
            "document_hash": doc_hash,
            "snapshot_id": snap_id,
            "claims": [],
            "rule_candidates": [
                {
                    "claim_id": "claim_01",
                    "affected_scope": {"resource_id": "entity_01", "action": "publish"},
                }
            ],
            "uncertainties": [],
            "dispositions": [],
            "family_readiness": [
                {
                    "resource_id": "entity_01",
                    "action": "create",
                    "reasons": [],
                }
            ],
        },
    )
    publish_manifest(ctx, document_hash=doc_hash, snapshot_id=snap_id, complete=True)


def _real_estate_openapi() -> dict[str, Any]:
    path = REPO_ROOT / "test-systems" / "03-real-estate" / "docs" / "api" / "openapi.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def test_stage6_maps_real_estate_openapi_and_includes_rule_candidates() -> None:
    store = InMemoryRunStore()
    ctx = StageContext(run_id="20261205T100000Z-000001", store=store)
    _seed_stage5_package(ctx)

    draft = SystemMapDraft(
        auth=AuthMapping(
            operation_id="login_api_v1_auth_login_post",
            username_field="username",
            status="mapped",
        ),
        operation_mappings=[
            OperationMapping(
                resource_id="entity_01",
                action="create",
                operation_ids=["create_property_api_v1_properties_post"],
                status="mapped",
            ),
        ],
        entity_lifecycles=[
            EntityLifecycle(
                resource_id="entity_01",
                create_op="create_property_api_v1_properties_post",
                list_search_ops=["list_properties_api_v1_properties_get"],
                observer_role="Reviewer",
            ),
        ],
        role_mappings=[
            RoleMapping(
                role_id="role_01",
                role_name="Owner",
                account_usernames=["owner_ali"],
                status="mapped",
            ),
        ],
    )
    llm = _FixedMapLlm(draft)
    stage = SystemMapStage(
        llm=llm,
        redact=lambda x: x,
        openapi=_real_estate_openapi(),
        accounts=(AccountRef(role="owner", username="owner_ali"),),
        require_openapi=True,
    )

    result = stage.run(object(), ctx)
    assert result.stage == "s06_system_map"
    assert len(llm.calls) == 1
    assert "ملک" in llm.calls[0].user_prompt
    saved = json.loads(store.read_bytes("20261205T100000Z-000001", "system_map.json"))
    assert saved["auth"]["operation_id"] == "login_api_v1_auth_login_post"
    assert saved["summary"]["operations_mapped"] == 1
    assert saved["summary"]["operations_unmapped"] == 1  # publish from rule_candidates preserved
    assert saved["summary"]["roles_mapped"] == 1
    assert saved["summary"]["roles_unmapped"] == 1


def test_stage6_skips_cleanly_without_target_and_fails_when_required() -> None:
    store = InMemoryRunStore()
    ctx = StageContext(run_id="20261205T100000Z-000002", store=store)
    _seed_stage5_package(ctx)

    llm = _FixedMapLlm(SystemMapDraft())
    optional_stage = SystemMapStage(
        llm=llm, redact=lambda x: x, openapi=None, require_openapi=False
    )
    res = optional_stage.run(object(), ctx)
    assert res.summary == {"skipped": "no_target"}
    assert len(llm.calls) == 0

    strict_stage = SystemMapStage(llm=llm, redact=lambda x: x, openapi=None, require_openapi=True)
    with pytest.raises(OpenApiMissingError):
        strict_stage.run(object(), ctx)


class _ScriptedLlm:
    def __init__(self, steps: list[SystemMapDraft | Exception]) -> None:
        self._steps = steps
        self.calls: list[LlmRequest[BaseModel]] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        step = self._steps[min(len(self.calls), len(self._steps) - 1)]
        self.calls.append(request)
        if isinstance(step, Exception):
            raise step
        return LlmResponse(
            parsed=request.response_schema.model_validate(step.model_dump(mode="json")),
            raw_text="",
            model="fake",
            model_version="fake-1",
            duration_ms=1,
        )


def _partly_invalid_draft() -> SystemMapDraft:
    return SystemMapDraft(
        operation_mappings=[
            OperationMapping(
                resource_id="entity_01",
                action="create",
                operation_ids=["create_property_api_v1_properties_post", "no_such_operation"],
                status="mapped",
            )
        ]
    )


@pytest.mark.parametrize(
    "repair", [SystemMapDraft(), LlmOutputInvalidError("bad json", raw_text="x")]
)
def test_stage6_repair_never_replaces_map_with_a_worse_one(
    repair: SystemMapDraft | Exception,
) -> None:
    store = InMemoryRunStore()
    run_id = "20261205T100000Z-000003"
    ctx = StageContext(run_id=run_id, store=store)
    _seed_stage5_package(ctx)
    llm = _ScriptedLlm([_partly_invalid_draft(), repair])
    stage = SystemMapStage(
        llm=llm, redact=lambda x: x, openapi=_real_estate_openapi(), require_openapi=True
    )

    stage.run(object(), ctx)

    saved = json.loads(store.read_bytes(run_id, "system_map.json"))
    [create] = [m for m in saved["operation_mappings"] if m["action"] == "create"]
    assert create["operation_ids"] == ["create_property_api_v1_properties_post"]
    assert saved["summary"]["rejected_mappings"] == 1
