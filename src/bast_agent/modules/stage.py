"""The ``Stage`` protocol and the ``StageContext`` every stage receives.

A stage is a callable ``run(request, ctx) -> StageResult``. Its collaborators are injected
through its constructor; ``ctx`` carries only the run id and the run store. Stages report
what they did through their return value; the runner writes the trace events.
"""

from dataclasses import dataclass
from typing import Protocol

from bast_agent.domain.request import RunRequest
from bast_agent.domain.run import ArtifactRef, StageResult
from bast_agent.ports.run_store import RunStore


@dataclass(frozen=True, slots=True)
class StageContext:
    """Run-scoped facts and helpers handed to a stage."""

    run_id: str
    store: RunStore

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
