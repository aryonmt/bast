"""Stage 4 requests appear individually in the live run progress artifact."""

import json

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
    assert provider.counter == 1
