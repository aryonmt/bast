"""Integration tests for stage 2 (s02_extract) using a fake LlmProvider and RunStore."""

from __future__ import annotations

import hashlib
import json
import threading
from typing import TypeVar

import pytest
from pydantic import BaseModel

from src.domain.blocks import Block, DocumentBlocks
from src.domain.business_model import (
    BlockCoverage,
    BusinessField,
    BusinessModel,
    BusinessRole,
    Entity,
    ExplicitPrinciple,
    PrincipleScope,
    PrincipleStatement,
    SectionExtractionPayload,
)
from src.domain.cards import (
    BusinessAction,
    ConditionGroup,
    DataScope,
    DataScopePermissionCard,
    FieldScope,
    NumericLimitCard,
    NumericTarget,
    Restriction,
    RolePermissionCard,
    SourceLink,
    StateInCondition,
)
from src.domain.request import DocumentInput, RunRequest
from src.domain.run import ArtifactRef
from src.kernel.errors import BastError
from src.modules.doc_analysis.s2_extract import ExtractStage
from src.modules.doc_analysis.s2_extract_limits import ExtractLimits
from src.modules.doc_analysis.s2_pass1 import PASS1_WORKERS
from src.modules.stage import RunCancelled, StageContext
from src.ports.llm_provider import (
    LlmFailureLimitError,
    LlmOutputInvalidError,
    LlmRequest,
    LlmResponse,
    LlmUnavailableError,
)

T = TypeVar("T", bound=BaseModel)

_UNUSED_REQUEST = RunRequest(document=DocumentInput(doc_id="d", version="1", markdown=""))


@pytest.mark.integration
def test_extract_stage_rejects_another_runs_blocks_before_calling_model() -> None:
    store = _MemoryRunStore()
    store.write_json("current", "blocks.json", _sample_blocks())
    provider = _FakeLlmProvider([])
    stage = ExtractStage(provider, ExtractLimits(), lambda value: value)
    with pytest.raises(BastError) as error:
        stage.run(_UNUSED_REQUEST, StageContext(run_id="current", store=store))
    assert error.value.code == "STAGE2_DOCUMENT_MISMATCH"
    assert not provider.calls


class _MemoryRunStore:
    """In-memory RunStore double for offline integration tests."""

    def __init__(self) -> None:
        self.files: dict[tuple[str, str], str] = {}

    def write_json(self, run_id: str, name: str, data: object) -> ArtifactRef:
        if isinstance(data, BaseModel):
            text = data.model_dump_json(indent=2)
        else:
            text = json.dumps(data, ensure_ascii=False, indent=2)
        return self.write_text(run_id, name, text)

    def write_text(self, run_id: str, name: str, text: str) -> ArtifactRef:
        self.files[(run_id, name)] = text
        raw = text.encode("utf-8")
        return ArtifactRef(
            name=name,
            sha256=f"sha256:{hashlib.sha256(raw).hexdigest()}",
            size_bytes=len(raw),
        )

    def read_text(self, run_id: str, name: str) -> str:
        return self.files[(run_id, name)]

    def read_bytes(self, run_id: str, name: str) -> bytes:
        return self.read_text(run_id, name).encode("utf-8")

    def append_text(self, run_id: str, name: str, text: str) -> None:
        self.files[(run_id, name)] = self.files.get((run_id, name), "") + text


class _FakeLlmProvider:
    """Deterministic scripted LlmProvider double (zero network)."""

    def __init__(self, responses: list[SectionExtractionPayload | Exception]) -> None:
        self._responses = list(responses)
        self._lock = threading.Lock()
        self.calls: list[LlmRequest[BaseModel]] = []

    def _next_response(self, request: LlmRequest[T]) -> SectionExtractionPayload | Exception:
        """Pick the scripted answer for the section named in the prompt (pass 1 runs threaded)."""
        for index, candidate in enumerate(self._responses):
            if isinstance(candidate, Exception) or not candidate.block_coverage:
                continue
            if candidate.block_coverage[0].block_id in request.user_prompt:
                return self._responses.pop(index)
        return self._responses.pop(0)

    def generate_structured(self, request: LlmRequest[T]) -> LlmResponse[T]:
        with self._lock:
            self.calls.append(request)
        if request.response_schema.__name__ == "ConsolidationPatch":
            # Pass 2 asks for a patch; the scripted answers are section outputs only.
            parsed = request.response_schema()
            return LlmResponse(
                parsed=parsed,
                raw_text="{}",
                model="fake-model-a",
                model_version="2026-11",
                duration_ms=0,
            )
        with self._lock:
            nxt = self._next_response(request)
        if isinstance(nxt, Exception):
            raise nxt
        parsed = request.response_schema.model_validate(nxt.model_dump())
        return LlmResponse(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model="fake-model-a",
            model_version="2026-11",
            duration_ms=12,
        )


def _sample_blocks() -> DocumentBlocks:
    blocks = [
        Block(
            id="B-03-02",
            type="paragraph",
            text="مشتری فقط سفارش خودش را میبیند.",
            section_no="03",
            block_no="02",
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=50,
        ),
        Block(
            id="B-04-03",
            type="paragraph",
            text="فقط مدیر سفارش ثبتشده را تأیید میکند.",
            section_no="04",
            block_no="03",
            line_start=2,
            line_end=2,
            source_start_byte=51,
            source_end_byte=110,
        ),
        Block(
            id="B-04-04",
            type="paragraph",
            text="مبلغ سفارش برای تأیید نباید از ۱۰٬۰۰۰٬۰۰۰ ریال بیشتر باشد.",
            section_no="04",
            block_no="04",
            line_start=3,
            line_end=3,
            source_start_byte=111,
            source_end_byte=190,
        ),
        Block(
            id="B-07-01",
            type="paragraph",
            text="هیچکس سفارش خودش را تأیید نمیکند.",
            section_no="07",
            block_no="01",
            line_start=4,
            line_end=4,
            source_start_byte=191,
            source_end_byte=240,
        ),
    ]
    return DocumentBlocks(
        run_id="r17",
        document_hash="sha256:1234",
        document_bytes=240,
        unicode_policy_version="1.1",
        blocks=blocks,
    )


def _redact_secret(obj: object) -> object:
    if isinstance(obj, str):
        return obj.replace("SECRET_TOKEN_123", "[REDACTED]")
    if isinstance(obj, list):
        return [_redact_secret(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _redact_secret(v) for k, v in obj.items()}
    return obj


@pytest.mark.integration
def test_extract_stage_runs_two_passes_and_writes_artifacts() -> None:
    """Stage 2 executes Pass 1 per section, Pass 2 consolidation, and writes all 3 files."""
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())

    p_s03 = SectionExtractionPayload(
        entities=[
            Entity(
                local_id="entity_01",
                name="سفارش",
                description="سفارش SECRET_TOKEN_123",
                source_blocks=["B-03-02"],
            )
        ],
        business_roles=[
            BusinessRole(
                local_id="role_01",
                name="مشتری",
                description="مشتری",
                source_blocks=["B-03-02"],
            )
        ],
        cards=[
            DataScopePermissionCard(
                local_id="rule_01",
                actor_roles=["role_01"],
                resource_ref="entity_01",
                actions=["read"],
                effect="allow",
                scope=DataScope(kind="owned_by_actor"),
                fields=FieldScope(mode="all"),
                source_blocks=["B-03-02"],
                source_links=[SourceLink(block_id="B-03-02", relation="primary")],
            )
        ],
        block_coverage=[
            BlockCoverage(
                block_id="B-03-02",
                disposition="has_rules",
                rule_refs=["rule_01"],
                semantic_review="not_required",
            )
        ],
    )
    p_s04 = SectionExtractionPayload(
        entities=[
            Entity(
                local_id="entity_01",
                name="سفارش",
                description="سفارش",
                source_blocks=["B-04-03"],
            )
        ],
        business_roles=[
            BusinessRole(
                local_id="role_01",
                name="مدیر",
                description="مدیر",
                source_blocks=["B-04-03"],
            )
        ],
        business_fields=[
            BusinessField(
                local_id="field_01",
                entity_ref="entity_01",
                name="مبلغ کل",
                description="مبلغ سفارش",
                source_blocks=["B-04-04"],
            )
        ],
        cards=[
            RolePermissionCard(
                local_id="rule_01",
                actor_roles=["role_01"],
                business_actions=[
                    BusinessAction(verb="approve", resource_ref="entity_01", label="تأیید")
                ],
                effect="allow",
                restrictions=[Restriction(axis="actor_allowlist", closed=True)],
                conditions=ConditionGroup(
                    items=[StateInCondition(resource_ref="entity_01", states=["submitted"])]
                ),
                source_blocks=["B-04-03"],
                source_links=[SourceLink(block_id="B-04-03", relation="primary")],
            ),
            NumericLimitCard(
                local_id="rule_02",
                target=NumericTarget(
                    kind="resource_field",
                    resource_ref="entity_01",
                    field_ref="field_01",
                    business_action=BusinessAction(
                        verb="approve", resource_ref="entity_01", label="تأیید"
                    ),
                ),
                operator="lte",
                value=10000000,
                unit="IRR",
                aggregation="per_resource",
                applies_to_rule_refs=["rule_01"],
                source_blocks=["B-04-04"],
                source_links=[SourceLink(block_id="B-04-04", relation="primary")],
            ),
        ],
        block_coverage=[
            BlockCoverage(
                block_id="B-04-03",
                disposition="has_rules",
                rule_refs=["rule_01"],
                semantic_review="not_required",
            ),
            BlockCoverage(
                block_id="B-04-04",
                disposition="has_rules",
                rule_refs=["rule_02"],
                semantic_review="not_required",
            ),
        ],
    )
    p_s07 = SectionExtractionPayload(
        entities=[
            Entity(
                local_id="entity_01",
                name="سفارش",
                description="سفارش",
                source_blocks=["B-07-01"],
            )
        ],
        explicit_principles=[
            ExplicitPrinciple(
                local_id="principle_01",
                kind="separation_of_duties",
                statement=PrincipleStatement(
                    subject_ref="entity_01", invariant="creator_must_not_be_approver"
                ),
                scope=PrincipleScope(resource_ref="entity_01", actor_refs=[]),
                source_blocks=["B-07-01"],
            )
        ],
        block_coverage=[
            BlockCoverage(
                block_id="B-07-01",
                disposition="has_rules",
                principle_refs=["principle_01"],
                semantic_review="not_required",
            )
        ],
    )
    consolidated = SectionExtractionPayload(
        entities=[
            Entity(
                local_id="entity_01",
                name="سفارش",
                description="موجودیت سفارش SECRET_TOKEN_123",
                source_blocks=["B-03-02", "B-04-03", "B-07-01"],
            )
        ],
        business_roles=[
            BusinessRole(
                local_id="role_01",
                name="مدیر",
                description="مدیر",
                source_blocks=["B-04-03"],
            ),
            BusinessRole(
                local_id="role_02",
                name="مشتری",
                description="مشتری",
                source_blocks=["B-03-02"],
            ),
        ],
        business_fields=p_s04.business_fields,
        cards=[
            p_s04.cards[0],
            p_s04.cards[1],
            DataScopePermissionCard(
                local_id="rule_03",
                actor_roles=["role_02"],
                resource_ref="entity_01",
                actions=["read"],
                effect="allow",
                scope=DataScope(kind="owned_by_actor"),
                fields=FieldScope(mode="all"),
                source_blocks=["B-03-02"],
                source_links=[SourceLink(block_id="B-03-02", relation="primary")],
            ),
        ],
        explicit_principles=[
            ExplicitPrinciple(
                local_id="principle_01",
                kind="separation_of_duties",
                statement=PrincipleStatement(
                    subject_ref="entity_01", invariant="creator_must_not_be_approver"
                ),
                scope=PrincipleScope(resource_ref="entity_01", actor_refs=["role_01", "role_02"]),
                source_blocks=["B-07-01"],
            )
        ],
        block_coverage=[
            BlockCoverage(
                block_id="B-03-02",
                disposition="has_rules",
                rule_refs=["rule_03"],
                semantic_review="not_required",
            ),
            BlockCoverage(
                block_id="B-04-03",
                disposition="has_rules",
                rule_refs=["rule_01"],
                semantic_review="not_required",
            ),
            BlockCoverage(
                block_id="B-04-04",
                disposition="has_rules",
                rule_refs=["rule_02"],
                semantic_review="not_required",
            ),
            BlockCoverage(
                block_id="B-07-01",
                disposition="has_rules",
                principle_refs=["principle_01"],
                semantic_review="not_required",
            ),
        ],
    )

    llm = _FakeLlmProvider([p_s03, p_s04, p_s07, consolidated])
    stage = ExtractStage(llm=llm, limits=ExtractLimits(), redact=_redact_secret)
    ctx = StageContext(run_id="r17", store=store)

    result = stage.run(request=_UNUSED_REQUEST, ctx=ctx)

    assert result.stage == "s02_extract"
    assert set(result.artifact_paths()) == {"model.raw.json", "model.json", "model_report.md"}
    # Two passes, one patch, three vocabulary calls (entity, field, role), one card-link call.
    assert len(llm.calls) == 8
    model_raw = store.read_text("r17", "model.json")
    assert "SECRET_TOKEN_123" not in model_raw
    parsed = BusinessModel.model_validate_json(model_raw)
    assert len(parsed.cards) == 3
    assert len(parsed.explicit_principles) == 1
    assert len(parsed.block_coverage) == 4
    assert parsed.extraction_metadata.temperature == 0.0


@pytest.mark.integration
def test_extract_stage_marks_failed_section_as_unresolved_not_pass() -> None:
    """When one section fails schema validation after retries, its blocks become unresolved."""
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())

    valid_s03 = SectionExtractionPayload(
        block_coverage=[
            BlockCoverage(
                block_id="B-03-02",
                disposition="non_security",
                reason_code="GENERAL_OVERVIEW",
                reason="توضیح عمومی",
                semantic_review="pending",
            )
        ]
    )
    # s03 succeeds, s04 fails twice (max_retries=1), s07 succeeds, consolidation fails once
    llm = _FakeLlmProvider(
        [
            valid_s03,
            LlmOutputInvalidError("bad json 1"),
            LlmOutputInvalidError("bad json 2"),
            SectionExtractionPayload(
                block_coverage=[
                    BlockCoverage(
                        block_id="B-07-01",
                        disposition="non_security",
                        reason_code="GENERAL_OVERVIEW",
                        reason="توضیح عمومی",
                        semantic_review="pending",
                    )
                ]
            ),
            LlmOutputInvalidError("consolidation failed"),
            LlmOutputInvalidError("consolidation failed retry"),
        ]
    )
    stage = ExtractStage(
        llm=llm, limits=ExtractLimits(max_retries=1, max_failed_attempts=100), redact=_redact_secret
    )
    ctx = StageContext(run_id="r17", store=store)

    stage.run(request=_UNUSED_REQUEST, ctx=ctx)
    model = BusinessModel.model_validate_json(store.read_text("r17", "model.json"))
    cov = {c.block_id: c for c in model.block_coverage}

    assert cov["B-04-03"].disposition == "unresolved"
    assert cov["B-04-04"].disposition == "unresolved"
    assert len(model.unresolved_items) >= 1


@pytest.mark.integration
def test_stage_two_stops_after_three_failed_attempts_of_any_kind() -> None:
    """Three failed model calls stop the run; retries do not get a larger budget."""
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())
    llm = _AlwaysFails(LlmUnavailableError("gateway answered HTTP 503"))
    limits = ExtractLimits(max_retries=5, unavailable_retries=5)
    stage = ExtractStage(llm=llm, limits=limits, redact=_redact_secret)

    with pytest.raises(LlmFailureLimitError, match="3"):
        stage.run(request=_UNUSED_REQUEST, ctx=StageContext(run_id="r17", store=store))
    assert 3 <= llm.calls <= 3 + PASS1_WORKERS


def test_extract_stage_raises_when_llm_completely_unavailable() -> None:
    """If every Pass 1 batch fails because the LLM is unavailable, the stage fails explicitly."""
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())

    llm = _FakeLlmProvider(
        [
            LlmUnavailableError("timeout"),
            LlmUnavailableError("timeout"),
            LlmUnavailableError("timeout"),
        ]
    )
    limits = ExtractLimits(max_retries=0, unavailable_retries=0)
    stage = ExtractStage(llm=llm, limits=limits, redact=_redact_secret)
    ctx = StageContext(run_id="r17", store=store)

    with pytest.raises(LlmFailureLimitError):
        stage.run(request=_UNUSED_REQUEST, ctx=ctx)


class _AlwaysFails:
    """LLM double that answers every call with the same failure."""

    def __init__(self, error: Exception) -> None:
        self._error = error
        self.calls = 0
        self.call_refs: list[str | None] = []

    def generate_structured(self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.call_refs.append(request.call_ref)
        if request.on_key_error:
            request.on_key_error("BAST_GEMINI_API_KEY_7 · ReadTimeout")
        self.calls += 1
        raise self._error


@pytest.mark.integration
def test_invalid_answers_keep_the_raw_text_and_are_retried_three_times() -> None:
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())
    llm = _AlwaysFails(LlmOutputInvalidError("not json", raw_text="NOT JSON AT ALL"))
    stage = ExtractStage(llm=llm, limits=ExtractLimits(max_retries=2), redact=_redact_secret)

    with pytest.raises(LlmFailureLimitError):
        stage.run(request=_UNUSED_REQUEST, ctx=StageContext(run_id="r17", store=store))

    progress = json.loads(store.read_text("r17", "llm_progress.json"))["calls"]
    assert 3 <= llm.calls <= 3 + PASS1_WORKERS
    assert 3 <= len(progress) <= 3 + PASS1_WORKERS
    assert {c["state"] for c in progress} == {"invalid"}
    assert progress[0]["raw_output"] == "NOT JSON AT ALL"


@pytest.mark.integration
def test_timeouts_are_retried_then_the_stage_fails_with_live_progress_kept() -> None:
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())
    llm = _AlwaysFails(LlmUnavailableError("gateway request failed: ReadTimeout"))
    stage = ExtractStage(
        llm=llm, limits=ExtractLimits(unavailable_retries=2), redact=_redact_secret
    )

    with pytest.raises(LlmFailureLimitError):
        stage.run(request=_UNUSED_REQUEST, ctx=StageContext(run_id="r17", store=store))

    assert 3 <= llm.calls <= 3 + PASS1_WORKERS
    progress = json.loads(store.read_text("r17", "llm_progress.json"))["calls"]
    assert {c["state"] for c in progress} == {"unavailable"}
    assert [c["attempt"] for c in progress] == [1, 2, 3]
    assert [c["call_ref"] for c in progress] == ["r17/s02-001", "r17/s02-002", "r17/s02-003"]
    assert set(llm.call_refs) == {c["call_ref"] for c in progress}
    assert all(c["key_errors"] == ["BAST_GEMINI_API_KEY_7 · ReadTimeout"] for c in progress)


@pytest.mark.integration
def test_stage_two_stops_before_the_next_model_call_when_cancelled() -> None:
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())
    llm = _AlwaysFails(LlmUnavailableError("unused"))
    stage = ExtractStage(llm=llm, limits=ExtractLimits(), redact=_redact_secret)
    ctx = StageContext(run_id="r17", store=store, is_cancelled=lambda: True)

    with pytest.raises(RunCancelled):
        stage.run(request=_UNUSED_REQUEST, ctx=ctx)
    assert llm.calls == 0


@pytest.mark.integration
def test_failed_calls_record_the_configured_model_name() -> None:
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())
    llm = _AlwaysFails(LlmOutputInvalidError("bad", raw_text="x"))
    limits = ExtractLimits(max_retries=0, max_failed_attempts=10**6)
    stage = ExtractStage(llm=llm, limits=limits, redact=_redact_secret, model_name="gemini-test")

    stage.run(request=_UNUSED_REQUEST, ctx=StageContext(run_id="r17", store=store))

    raw = json.loads(store.read_text("r17", "model.raw.json"))
    assert raw["calls"][0]["model"] == "gemini-test"


@pytest.mark.integration
def test_a_stopped_stage_keeps_a_partial_raw_log() -> None:
    store = _MemoryRunStore()
    store.write_json("r17", "blocks.json", _sample_blocks())
    llm = _AlwaysFails(LlmUnavailableError("gateway answered HTTP 503"))
    stage = ExtractStage(llm=llm, limits=ExtractLimits(), redact=_redact_secret)

    with pytest.raises(LlmFailureLimitError):
        stage.run(request=_UNUSED_REQUEST, ctx=StageContext(run_id="r17", store=store))

    partial = json.loads(store.read_text("r17", "model.raw.partial.json"))
    assert "calls" in partial


@pytest.mark.integration
def test_failure_limit_keeps_the_failed_logical_calls_raw_answer() -> None:
    store = _MemoryRunStore()
    blocks = _sample_blocks()
    blocks = blocks.model_copy(update={"blocks": blocks.blocks[:1]})
    store.write_json("r17", "blocks.json", blocks)
    llm = _AlwaysFails(LlmOutputInvalidError("bad JSON", raw_text="SECRET_TOKEN_123"))
    stage = ExtractStage(llm=llm, limits=ExtractLimits(), redact=_redact_secret)
    with pytest.raises(LlmFailureLimitError):
        stage.run(_UNUSED_REQUEST, StageContext(run_id="r17", store=store))
    partial = json.loads(store.read_text("r17", "model.raw.partial.json"))
    assert len(partial["calls"]) == 1
    assert partial["calls"][0]["attempts"] == 3
    assert partial["calls"][0]["raw_output"] == "[REDACTED]"
    assert partial["calls"][0]["outcome"] == "invalid_output"


@pytest.mark.integration
def test_cancellation_keeps_completed_raw_model_calls() -> None:
    store = _MemoryRunStore()
    blocks = _sample_blocks()
    store.write_json("r17", "blocks.json", blocks.model_copy(update={"blocks": blocks.blocks[:1]}))
    llm = _FakeLlmProvider([SectionExtractionPayload()])
    stage = ExtractStage(llm=llm, limits=ExtractLimits(), redact=_redact_secret)
    ctx = StageContext(run_id="r17", store=store, is_cancelled=lambda: bool(llm.calls))
    with pytest.raises(RunCancelled):
        stage.run(_UNUSED_REQUEST, ctx)
    partial = json.loads(store.read_text("r17", "model.raw.partial.json"))
    assert len(partial["calls"]) == 1
    assert partial["calls"][0]["outcome"] == "ok"
