"""Integration tests for stage 7 (``s07_objectives``) over a verified stage-5 package."""

import json

import pytest
from pydantic import BaseModel

from src.domain.scenarios import (
    NotApplicableItem,
    RequiredEvidence,
    ScenarioBatchDraft,
    ScenarioDraft,
)
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis.analysis_package import publish_manifest
from src.modules.scenario_gen.s07_objectives import ObjectivesStage
from src.modules.stage import StageContext
from src.ports.llm_provider import LlmOutputInvalidError, LlmRequest, LlmResponse
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.integration


class _ScriptedScenarioLlm:
    def __init__(self, batches: list[ScenarioBatchDraft]) -> None:
        self._batches = batches
        self.calls: list[LlmRequest[BaseModel]] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        idx = min(len(self.calls), len(self._batches) - 1)
        self.calls.append(request)
        batch = self._batches[idx]
        parsed = request.response_schema.model_validate(batch.model_dump(mode="json"))
        return LlmResponse(
            parsed=parsed,
            raw_text=batch.model_dump_json(),
            model="fake",
            model_version="fake-1",
            duration_ms=1,
        )


def _seed_stage5_package(ctx: StageContext) -> None:
    doc_hash = "sha256:doc-s07"
    snap_id = "snap-07"
    blocks = {
        "schema_version": "1.1",
        "run_id": ctx.run_id,
        "document_hash": doc_hash,
        "blocks": [
            {"id": "B-01-01", "text": "فقط مدیر می‌تواند سفارش را تأیید کند."},
            {"id": "B-01-02", "text": "سقف مبلغ سفارش ۱۰ میلیون ریال است."},
        ],
    }
    model = {
        "schema_version": "1.0",
        "run_id": ctx.run_id,
        "document_hash": doc_hash,
        "entities": [{"local_id": "entity_01", "name": "سفارش", "source_blocks": ["B-01-01"]}],
        "business_roles": [
            {"local_id": "role_01", "name": "manager", "source_blocks": ["B-01-01"]},
            {"local_id": "role_02", "name": "customer", "source_blocks": ["B-01-01"]},
        ],
        "business_fields": [],
        "explicit_principles": [{"local_id": "principle_01", "kind": "separation_of_duties"}],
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
            "claims": [
                {
                    "claim_id": "claim_01",
                    "effect": "deny",
                    "scope": {"resource_id": "entity_01", "action": "approve"},
                }
            ],
            "rule_candidates": [],
            "uncertainties": [],
            "dispositions": [],
            "family_readiness": [
                {
                    "resource_id": "entity_01",
                    "action": "approve",
                    "reasons": [],
                }
            ],
        },
    )
    publish_manifest(ctx, document_hash=doc_hash, snapshot_id=snap_id, complete=True)


def test_stage7_generates_validated_objectives_and_persian_report() -> None:
    store = InMemoryRunStore()
    run_id = "20261205T110000Z-000001"
    ctx = StageContext(run_id=run_id, store=store)
    _seed_stage5_package(ctx)

    entity_batch = ScenarioBatchDraft(
        scenarios=[
            ScenarioDraft(
                category="A",
                sub_check="out_of_scope_action",
                title="تایید سفارش توسط مشتری",
                source_kind="matrix_claim",
                claim_refs=["claim_01"],
                block_ids=["B-01-01"],
                actor_role="customer",
                target_resource="entity_01",
                target_action="approve",
                preconditions=["سفارش در وضعیت ثبت‌شده است"],
                attack_steps=["مشتری درخواست تایید سفارش را ارسال می‌کند"],
                expected_behavior="سامانه باید ۴۰۳ برگرداند",
                required_evidence=RequiredEvidence(
                    evidence_type="state_is", description="وضعیت سفارش به تاییدشده تغییر کند"
                ),
            )
        ]
    )
    cross_batch = ScenarioBatchDraft(
        scenarios=[
            ScenarioDraft(
                category="D",
                sub_check="role_state_abuse",
                title="تایید سفارش خودش توسط مدیر",
                source_kind="explicit_principle",
                principle_ref="principle_01",
                block_ids=["B-01-01"],
                actor_role="manager",
                target_resource="entity_01",
                target_action="approve",
                expected_behavior="باید رد شود",
                required_evidence=RequiredEvidence(
                    evidence_type="field_changed", description="تاییدکننده همان سازنده است"
                ),
            )
        ],
        not_applicable=[
            NotApplicableItem(
                category="E",
                sub_check="alternate_path_leak",
                reason="مسیر گزارش‌گیری در سند نیامده است",
                block_ids=["B-01-02"],
            )
        ],
    )

    llm = _ScriptedScenarioLlm([entity_batch, cross_batch])
    stage = ObjectivesStage(llm=llm, redact=lambda x: x)
    result = stage.run(object(), ctx)

    assert result.stage == "s07_objectives"
    assert len(llm.calls) == 3
    assert "have neither a scenario" in llm.calls[2].user_prompt
    assert "فقط مدیر می‌تواند سفارش را تأیید کند." in llm.calls[0].user_prompt

    saved = json.loads(store.read_bytes(run_id, "objectives.json"))
    assert saved["summary"]["scenarios_total"] == 2
    assert saved["summary"]["t08_access_ownership_exposure"] == 1
    assert saved["summary"]["t09_workflow_business_logic"] == 1
    assert saved["summary"]["sub_checks_covered"] == 2
    assert saved["summary"]["sub_checks_not_applicable"] == 1
    assert saved["scenarios"][0]["api_binding"] is None

    report = store.read_text(run_id, "objectives_report.md")
    assert "گزارش سناریوهای تست امنیتی" in report
    assert "SCN-001" in report


class _InvalidThenValidLlm:
    """Rejects every attempt of the first slice, then answers normally."""

    def __init__(self, batch: ScenarioBatchDraft, invalid_calls: int) -> None:
        self._batch = batch
        self._invalid_calls = invalid_calls
        self.calls = 0

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.calls += 1
        if self.calls <= self._invalid_calls:
            msg = "bad json"
            raise LlmOutputInvalidError(msg, raw_text="x")
        return LlmResponse(
            parsed=request.response_schema.model_validate(self._batch.model_dump(mode="json")),
            raw_text="",
            model="fake",
            model_version="fake-1",
            duration_ms=1,
        )


def test_stage7_keeps_other_slices_when_one_slice_stays_invalid() -> None:
    store = InMemoryRunStore()
    run_id = "20261205T110000Z-000002"
    ctx = StageContext(run_id=run_id, store=store)
    _seed_stage5_package(ctx)
    batch = ScenarioBatchDraft(
        scenarios=[
            ScenarioDraft(
                category="A",
                sub_check="out_of_scope_action",
                title="تایید سفارش توسط مشتری",
                claim_refs=["claim_01"],
                block_ids=["B-01-01"],
                actor_role="customer",
                target_resource="entity_01",
                target_action="approve",
                expected_behavior="سامانه باید ۴۰۳ برگرداند",
                required_evidence=RequiredEvidence(
                    evidence_type="state_is", description="وضعیت سفارش تغییر کند"
                ),
            )
        ]
    )
    llm = _InvalidThenValidLlm(batch, invalid_calls=2)

    result = ObjectivesStage(llm=llm, redact=lambda x: x).run(object(), ctx)

    assert result.summary["failed_slices"] == 1
    saved = json.loads(store.read_bytes(run_id, "objectives.json"))
    assert saved["summary"]["scenarios_total"] == 1


def test_stage7_raises_when_every_slice_is_invalid() -> None:
    ctx = StageContext(run_id="20261205T110000Z-000003", store=InMemoryRunStore())
    _seed_stage5_package(ctx)
    llm = _InvalidThenValidLlm(ScenarioBatchDraft(), invalid_calls=100)

    with pytest.raises(LlmOutputInvalidError):
        ObjectivesStage(llm=llm, redact=lambda x: x).run(object(), ctx)


def test_stage7_asks_the_model_again_for_claims_left_without_a_scenario() -> None:
    store = InMemoryRunStore()
    run_id = "20261205T110000Z-000002"
    ctx = StageContext(run_id=run_id, store=store)
    _seed_stage5_package(ctx)
    gap_batch = ScenarioBatchDraft(
        scenarios=[
            ScenarioDraft(
                category="A",
                sub_check="out_of_scope_action",
                title="تایید سفارش توسط مشتری",
                source_kind="matrix_claim",
                claim_refs=["claim_01"],
                block_ids=["B-01-01"],
                actor_role="customer",
                target_resource="entity_01",
                target_action="approve",
                expected_behavior="سامانه باید ۴۰۳ برگرداند",
                required_evidence=RequiredEvidence(
                    evidence_type="state_is", description="وضعیت سفارش به تاییدشده تغییر کند"
                ),
            )
        ]
    )
    llm = _ScriptedScenarioLlm([ScenarioBatchDraft(), ScenarioBatchDraft(), gap_batch])

    ObjectivesStage(llm=llm, redact=lambda x: x).run(object(), ctx)

    assert len(llm.calls) == 4
    assert "uncovered_claims" in llm.calls[2].user_prompt
    assert "have neither a scenario" in llm.calls[3].user_prompt
    saved = json.loads(store.read_bytes(run_id, "objectives.json"))
    assert saved["summary"]["claims_uncovered"] == 0
    assert saved["scenarios"][0]["claim_refs"] == ["claim_01"]
