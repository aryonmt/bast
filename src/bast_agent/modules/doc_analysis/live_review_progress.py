"""Record each stage 4 model request in the existing live console artifact."""

from collections import Counter
from dataclasses import replace
from functools import partial
from threading import Lock

from pydantic import BaseModel

from bast_agent.modules.doc_analysis.call_progress import CallProgress
from bast_agent.ports.llm_provider import (
    LlmError,
    LlmOutputInvalidError,
    LlmProvider,
    LlmRequest,
    LlmResponse,
)


class ProgressProvider:
    """Wrap a model provider with per-request start and finish reporting."""

    def __init__(self, provider: LlmProvider, progress: CallProgress) -> None:
        """Bind a provider to the run's progress log."""
        self.provider = provider
        self.progress = progress
        self.counter = 0
        self._purposes: Counter[str] = Counter()
        self._counter_lock = Lock()

    def calls_for(self, purpose: str) -> int:
        """Return the number of logical provider requests for the given purpose."""
        with self._counter_lock:
            return self._purposes[purpose]

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Record an attempt and its outcome without storing document prompts."""
        with self._counter_lock:
            self.counter += 1
            self._purposes[request.purpose] += 1
        index, call_ref = self.progress.start_review(request.purpose)
        try:
            response = self.provider.generate_structured(
                replace(
                    request, call_ref=call_ref, on_key_error=partial(self.progress.key_error, index)
                )
            )
        except LlmOutputInvalidError as exc:
            self.progress.finish(index, "invalid", str(exc))
            raise
        except LlmError as exc:
            self.progress.finish(index, "unavailable", str(exc))
            raise
        self.progress.finish(index, "ok")
        return response
