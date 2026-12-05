"""Independent source review does not accept invented or absent evidence."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, Lock
from typing import Any

import pytest
from pydantic import BaseModel

from bast_agent.adapters.llm.throttled import KeyPool, ThrottledProvider
from bast_agent.domain.blocks import Block
from bast_agent.domain.document_review import WindowAnswer
from bast_agent.modules.doc_analysis.call_progress import CallProgress
from bast_agent.modules.doc_analysis.live_review_progress import ProgressProvider
from bast_agent.modules.doc_analysis.source_review import SourceReviewer
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse, LlmUnavailableError
from tests.fakes.run_store import InMemoryRunStore
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.unit


class Reviewer:
    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        payload = json.loads(request.user_prompt)
        self.payloads.append(payload)
        if len(self.payloads) == 2:
            msg = "offline"
            raise LlmUnavailableError(msg)
        target = payload["windows"][0]
        span = target["review"]["target"]["span"]
        span["end"] += 1
        answer = request.response_schema.model_validate(
            {
                "items": [
                    {
                        "window_id": target["window_id"],
                        "answer": {
                            "disposition": "claims",
                            "claims": [
                                {
                                    "text": "invented",
                                    "kind": "rule",
                                    "evidence": [span],
                                    "semantic_status": "supported",
                                    "relevance": "permission",
                                    "encoding_status": "structured",
                                    "policy_draft": None,
                                }
                            ],
                        },
                    }
                ]
            }
        )
        return LlmResponse(
            parsed=answer, raw_text="", model="test", model_version="1", duration_ms=0
        )


def test_invalid_citation_and_provider_error_remain_unreviewed() -> None:
    block = Block(
        id="b",
        type="paragraph",
        text="abcdef",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=6,
    )
    reviewer = Reviewer()
    result = SourceReviewer(reviewer, FakeClock(), max_chars=3, batch_size=1).review([block])
    assert [entry.outcome for entry in result] == ["invalid_answer", "provider_error"]
    assert all(entry.answer is None for entry in result)
    assert all("candidates" not in payload for payload in reviewer.payloads)


def test_source_windows_are_batched_but_each_target_keeps_its_own_result() -> None:
    class BatchReviewer:
        def __init__(self) -> None:
            self.calls = 0

        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            self.calls += 1
            payload = json.loads(request.user_prompt)
            items = [
                {
                    "window_id": item["window_id"],
                    "answer": {"disposition": "context_only", "claims": []},
                }
                for item in payload["windows"]
            ]
            parsed = request.response_schema.model_validate({"items": items})
            return LlmResponse(
                parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=1
            )

    blocks = [
        Block(
            id=f"b{index}",
            type="paragraph",
            text="short",
            section_no="1",
            block_no=str(index),
            line_start=index,
            line_end=index,
            source_start_byte=0,
            source_end_byte=5,
        )
        for index in range(5)
    ]
    reviewer = BatchReviewer()
    result = SourceReviewer(reviewer, FakeClock(), batch_size=3).review(blocks)
    assert reviewer.calls == 2
    assert len(result) == 5
    assert [item.target.block_id for item in result] == [f"b{i}" for i in range(5)]
    assert all(item.outcome == "reviewed" for item in result)
    assert [item.batch_id for item in result] == [1, 1, 1, 2, 2]


def test_source_review_reanchors_an_exact_claim_with_bad_but_in_bounds_offsets() -> None:
    sentence = "فقط کارشناس می‌تواند پرونده را تأیید کند."
    prefix = "شرح کلی سامانه. "
    text = f"{prefix}{sentence} گزارش برای ممیزی ذخیره می‌شود."
    block = Block(
        id="b",
        type="paragraph",
        text=text,
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=len(text.encode()),
    )

    class OffsetReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            [window] = json.loads(request.user_prompt)["windows"]
            cited = {**window["review"]["target"]["span"], "start": 2, "end": 18}
            result = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "window_id": window["window_id"],
                            "answer": {
                                "disposition": "claims",
                                "claims": [
                                    {
                                        "text": sentence,
                                        "evidence": [cited],
                                        "kind": "rule",
                                        "semantic_status": "supported",
                                        "encoding_status": "unresolved",
                                        "relevance": "permission",
                                        "policy_draft": None,
                                    }
                                ],
                            },
                        }
                    ]
                }
            )
            return LlmResponse(
                parsed=result, raw_text="", model="test", model_version="1", duration_ms=0
            )

    [audit] = SourceReviewer(OffsetReviewer(), FakeClock()).review((block,))

    assert audit.answer is not None
    [claim] = audit.answer.claims
    [cited] = claim.evidence
    assert cited.start == len(prefix)
    assert text[cited.start : cited.end] == sentence


def test_uncertain_answer_can_include_claims_without_being_treated_as_context() -> None:
    answer = WindowAnswer.model_validate(
        {
            "disposition": "uncertain",
            "claims": [
                {
                    "text": "محدوده مبهم است",
                    "kind": "ambiguity",
                    "evidence": [
                        {"block_id": "b", "start": 0, "end": 1, "evidence_hash": "sha256:test"}
                    ],
                    "semantic_status": "provisional",
                    "relevance": "unknown",
                    "encoding_status": "unresolved",
                    "policy_draft": None,
                }
            ],
        }
    )
    assert answer.disposition == "uncertain"
    assert len(answer.claims) == 1


def test_source_review_splits_and_recovers_failed_batch() -> None:
    class FlakyBatchReviewer:
        def __init__(self) -> None:
            self.sizes: list[int] = []

        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            windows = payload["windows"]
            self.sizes.append(len(windows))
            if len(windows) > 1:
                msg = "connection error on large batch"
                raise LlmUnavailableError(msg)
            answer = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "window_id": item["window_id"],
                            "answer": {"disposition": "context_only", "claims": []},
                        }
                        for item in windows
                    ]
                }
            )
            return LlmResponse(
                parsed=answer, raw_text="", model="test", model_version="1", duration_ms=0
            )

    block = Block(
        id="b1",
        type="paragraph",
        text="abcdef",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=6,
    )
    reviewer = FlakyBatchReviewer()
    result = SourceReviewer(reviewer, FakeClock(), max_chars=3, batch_size=2).review([block])
    assert reviewer.sizes == [2, 1, 1]
    assert [entry.outcome for entry in result] == ["reviewed", "reviewed"]


def test_source_review_runs_three_batches_concurrently() -> None:
    """Independent batches enter the provider together and retain their original ordering."""
    barrier = Barrier(3, timeout=5)
    lock = Lock()
    active = 0
    peak = 0

    class ConcurrentReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            barrier.wait()
            payload = json.loads(request.user_prompt)
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "window_id": item["window_id"],
                            "answer": {"disposition": "context_only", "claims": []},
                        }
                        for item in payload["windows"]
                    ]
                }
            )
            with lock:
                active -= 1
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="1", duration_ms=0
            )

    blocks = [
        Block(
            id=f"b{i}",
            type="paragraph",
            text="x",
            section_no="1",
            block_no=str(i),
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=1,
        )
        for i in range(3)
    ]
    result = SourceReviewer(ConcurrentReviewer(), FakeClock(), batch_size=1).review(blocks)
    assert peak == 3
    assert [entry.target.block_id for entry in result] == ["b0", "b1", "b2"]
    assert all(entry.outcome == "reviewed" for entry in result)


def test_concurrent_review_preserves_unsent_windows_at_call_limit() -> None:
    """The request limit covers all workers and every skipped span has an audit."""

    class Provider:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "window_id": item["window_id"],
                            "answer": {"disposition": "context_only", "claims": []},
                        }
                        for item in payload["windows"]
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="1", duration_ms=0
            )

    blocks = [
        Block(
            id=f"b{i}",
            type="paragraph",
            text="x",
            section_no="1",
            block_no=str(i),
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=1,
        )
        for i in range(20)
    ]
    result = SourceReviewer(Provider(), FakeClock(), batch_size=1).review(blocks)
    assert len(result) == 20
    assert sum(item.outcome == "reviewed" for item in result) == 16
    assert sum(item.outcome == "not_sent" for item in result) == 4
    assert [item.target.block_id for item in result] == [f"b{i}" for i in range(20)]


def test_source_review_three_workers_through_progress_and_key_pool() -> None:
    """Three queued batches reach distinct keys while live progress stays consistent."""
    barrier = Barrier(3, timeout=5)

    class BlockingProvider:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            barrier.wait()
            payload = json.loads(request.user_prompt)
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "window_id": item["window_id"],
                            "answer": {"disposition": "context_only", "claims": []},
                        }
                        for item in payload["windows"]
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="1", duration_ms=0
            )

    store = InMemoryRunStore()
    keys = KeyPool([BlockingProvider() for _ in range(3)])
    model = ProgressProvider(
        ThrottledProvider(keys, min_interval_seconds=0),
        CallProgress(store, "20261130T100000Z-000001"),
    )
    blocks = [
        Block(
            id=f"b{i}",
            type="paragraph",
            text="x",
            section_no="1",
            block_no=str(i),
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=1,
        )
        for i in range(3)
    ]
    result = SourceReviewer(model, FakeClock(), batch_size=1).review(blocks)
    calls = json.loads(store.read_text("20261130T100000Z-000001", "llm_progress.json"))["calls"]
    assert all(item.outcome == "reviewed" for item in result)
    assert {item["batch_id"] for item in calls} == {"s04-001", "s04-002", "s04-003"}
    assert all(item["state"] == "ok" for item in calls)


def test_cancellation_keeps_completed_batches_and_marks_queued_unsent() -> None:
    """Cancelling while three calls run leaves the remaining windows unsent."""
    started = Barrier(4, timeout=5)
    release = Event()
    cancelled = Event()

    class BlockingReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            started.wait()
            if not release.wait(5):
                raise TimeoutError
            payload = json.loads(request.user_prompt)
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "window_id": item["window_id"],
                            "answer": {"disposition": "context_only", "claims": []},
                        }
                        for item in payload["windows"]
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="1", duration_ms=0
            )

    blocks = [
        Block(
            id=f"b{i}",
            type="paragraph",
            text="x",
            section_no="1",
            block_no=str(i),
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=1,
        )
        for i in range(5)
    ]
    reviewer = SourceReviewer(BlockingReviewer(), FakeClock(), batch_size=1)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(reviewer.review, blocks, cancelled=cancelled.is_set)
        started.wait()
        cancelled.set()
        release.set()
        result = future.result(timeout=5)
    assert [item.outcome for item in result] == ["reviewed"] * 3 + ["not_sent"] * 2
