"""Stage 4 requests appear individually in the live run progress artifact."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from pydantic import BaseModel

from bast_agent.modules.doc_analysis.call_progress import CallProgress
from bast_agent.modules.doc_analysis.live_review_progress import ProgressProvider
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse, LlmUnavailableError
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.unit
RUN_ID = "20261130T100000Z-000001"


class Answer(BaseModel):
    value: str


class Provider:
    def __init__(self, store: InMemoryRunStore) -> None:
        self.store = store

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        calls = json.loads(self.store.read_text(RUN_ID, "llm_progress.json"))["calls"]
        assert calls[-1]["state"] == "running"
        assert request.on_key_error is not None
        request.on_key_error("BAST_GEMINI_API_KEY_2 · HTTP 429")
        request.on_key_error("BAST_GEMINI_API_KEY_2 · HTTP 429")
        msg = "offline"
        raise LlmUnavailableError(msg)


def test_live_review_preserves_previous_stage_and_records_failure() -> None:
    store = InMemoryRunStore()
    store.write_json(RUN_ID, "llm_progress.json", {"calls": [{"batch_id": "old"}]})
    progress = CallProgress(store, RUN_ID, preserve_existing=True)
    provider = ProgressProvider(Provider(store), progress)
    request = LlmRequest(
        system_prompt="s", user_prompt="u", response_schema=Answer, purpose="reconcile_candidates"
    )
    with pytest.raises(LlmUnavailableError):
        provider.generate_structured(request)
    calls = json.loads(store.read_text(RUN_ID, "llm_progress.json"))["calls"]
    assert calls[0]["batch_id"] == "old"
    assert calls[1]["pass"] == "reconcile_candidates"
    assert calls[1]["state"] == "unavailable"
    assert calls[1]["key_errors"] == ["BAST_GEMINI_API_KEY_2 · HTTP 429"]
    assert provider.counter == 1


def test_concurrent_calls_have_unique_live_entries() -> None:
    """All three concurrent calls remain visible with distinct identifiers."""
    barrier = Barrier(3, timeout=5)

    class ConcurrentProvider:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            barrier.wait()
            assert request.call_ref is not None
            assert request.call_ref.startswith(f"{RUN_ID}/s04-")
            return LlmResponse(
                parsed=request.response_schema.model_validate({"value": "ok"}),
                raw_text="",
                model="test",
                model_version="1",
                duration_ms=0,
            )

    store = InMemoryRunStore()
    store.write_json(RUN_ID, "llm_progress.json", {"calls": [{"batch_id": "s04-011"}]})
    progress = CallProgress(store, RUN_ID, preserve_existing=True)
    reviewer = ProgressProvider(ConcurrentProvider(), progress)
    proposer = ProgressProvider(ConcurrentProvider(), progress)
    request = LlmRequest(system_prompt="s", user_prompt="u", response_schema=Answer, purpose="test")
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [
            pool.submit(provider.generate_structured, request)
            for provider in (reviewer, proposer, reviewer)
        ]
        for future in futures:
            future.result()
    calls = json.loads(store.read_text(RUN_ID, "llm_progress.json"))["calls"]
    assert [call["batch_id"] for call in calls] == ["s04-011", "s04-012", "s04-013", "s04-014"]
    assert all(call["state"] == "ok" for call in calls[1:])
    assert (reviewer.counter, proposer.counter) == (2, 1)
