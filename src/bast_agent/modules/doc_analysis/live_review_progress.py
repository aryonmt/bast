"""Record each stage 4 model request in the existing live console artifact."""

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
        self._counter_lock = Lock()

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Record an attempt and its outcome without storing document prompts."""
        with self._counter_lock:
            self.counter += 1
            call_id = self.counter
        index = self.progress.start(f"s04-{call_id:03d}", request.purpose, 1)
        try:
            response = self.provider.generate_structured(request)
        except LlmOutputInvalidError as exc:
            self.progress.finish(index, "invalid", str(exc))
            raise
        except LlmError as exc:
            self.progress.finish(index, "unavailable", str(exc))
            raise
        self.progress.finish(index, "ok")
        return response
