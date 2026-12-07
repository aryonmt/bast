"""The ``Stage`` protocol and the ``StageContext`` every stage receives.

A stage is a callable ``run(request, ctx) -> StageResult``. Its collaborators are injected
through its constructor; ``ctx`` carries only the run id and the run store. Stages report
what they did through their return value; the runner writes the trace events.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from src.domain.request import RunRequest
from src.domain.run import ArtifactRef, StageResult
from src.ports.run_store import RunStore


class RunCancelled(BaseException):
    """Raised inside a stage when the caller asks the run to stop; the run records CANCELLED."""


@dataclass(frozen=True, slots=True)
class StageContext:
    """Run-scoped facts and helpers handed to a stage.

    Attributes:
        run_id: Identifier of the run.
        store: Run folder store.
        is_cancelled: Polled by long stages between model calls; ``None`` when not cancellable.
    """

    run_id: str
    store: RunStore
    is_cancelled: Callable[[], bool] | None = None
    log_activity: Callable[..., None] | None = None

    def log(
        self,
        stage: str,
        message: str,
        *,
        level: str = "info",
        details: Mapping[str, object] | None = None,
    ) -> None:
        """Emit a live activity entry for the debug console (no-op when disabled)."""
        if self.log_activity is not None:
            self.log_activity(stage, message, level=level, details=details)

    def write_json(self, name: str, data: object) -> ArtifactRef:
        """Store a JSON artifact in the run folder.

        Args:
            name: Run-relative artifact name, for example ``blocks.json``.
            data: Model or JSON value to store.

        Returns:
            Reference with the stored size and SHA-256.
        """
        return self.store.write_json(self.run_id, name, data)

    def write_text(self, name: str, text: str) -> ArtifactRef:
        """Store a UTF-8 text artifact in the run folder.

        Args:
            name: Run-relative artifact name, for example ``document.md``.
            text: Text to store.

        Returns:
            Reference with the stored size and SHA-256.
        """
        return self.store.write_text(self.run_id, name, text)


class Stage(Protocol):
    """One pipeline stage."""

    name: str

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        """Execute the stage and return what it produced."""
        ...
