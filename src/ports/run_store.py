"""``RunStore`` port: artifacts in run folders (no database).

Layout of ``<runs_root>/<run_id>/`` is described in ``docs/reference/run-folder.md``. Writes
are atomic: a reader never sees a partial file.
"""

from typing import Protocol

from src.domain.run import ArtifactRef


class RunStore(Protocol):
    """Atomic artifact storage inside one run folder."""

    def write_json(self, run_id: str, name: str, data: object) -> ArtifactRef:
        """Store ``data`` (model or JSON value) as pretty JSON and return its reference."""
        ...

    def write_text(self, run_id: str, name: str, text: str) -> ArtifactRef:
        """Store UTF-8 text and return its reference."""
        ...

    def append_text(self, run_id: str, name: str, text: str) -> None:
        """Append UTF-8 text to an artifact, creating it if needed (for line-based journals)."""
        ...

    def read_text(self, run_id: str, name: str) -> str:
        """Return the stored text; raises ``RunNotFoundError`` if it does not exist."""
        ...

    def read_bytes(self, run_id: str, name: str) -> bytes:
        """Return the exact stored bytes for artifact integrity verification."""
        ...
