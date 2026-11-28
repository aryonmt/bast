"""``FsRunStore``: ``RunStore`` on the local file system.

Layout: ``<root>/<run_id>/<artifact name>``; the root is created on demand. Every write is
atomic (see ``atomic_write``). Run ids and artifact names are validated, so a caller can
never escape the run folder.
"""

from collections.abc import Callable
from pathlib import Path

from bast_agent.adapters.storage.atomic_write import atomic_write_bytes
from bast_agent.domain.run import ArtifactRef
from bast_agent.kernel.errors import RunNotFoundError
from bast_agent.kernel.hashing import HASH_PREFIX, dump_artifact_json, sha256_hex
from bast_agent.kernel.ids import validate_artifact_name, validate_run_id


class FsRunStore:
    """Artifact store rooted at ``root``.

    Args:
        root: Folder holding one sub-folder per run.
        writer: Atomic byte writer (injectable for tests).
    """

    def __init__(
        self,
        root: Path,
        *,
        writer: Callable[[Path, bytes], None] = atomic_write_bytes,
    ) -> None:
        """Remember the root folder and the writer."""
        self._root = root
        self._writer = writer

    def path_for(self, run_id: str, name: str) -> Path:
        """Return the absolute path of an artifact (it may not exist yet).

        Args:
            run_id: Valid run id.
            name: Valid artifact name.

        Returns:
            Path inside ``<root>/<run_id>``.
        """
        return self._root / validate_run_id(run_id) / validate_artifact_name(name)

    def write_json(self, run_id: str, name: str, data: object) -> ArtifactRef:
        """Store ``data`` as pretty JSON atomically and return its reference."""
        return self._write(run_id, name, dump_artifact_json(data))

    def write_text(self, run_id: str, name: str, text: str) -> ArtifactRef:
        """Store UTF-8 text atomically and return its reference."""
        return self._write(run_id, name, text.encode("utf-8"))

    def read_text(self, run_id: str, name: str) -> str:
        """Return the stored text.

        Raises:
            RunNotFoundError: If the artifact does not exist.
        """
        path = self.path_for(run_id, name)
        try:
            return path.read_text(encoding="utf-8")
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError) as exc:
            msg = f"{name} not found in run {run_id}"
            raise RunNotFoundError(msg) from exc

    def _write(self, run_id: str, name: str, data: bytes) -> ArtifactRef:
        self._writer(self.path_for(run_id, name), data)
        return ArtifactRef(
            name=name,
            sha256=f"{HASH_PREFIX}{sha256_hex(data)}",
            size_bytes=len(data),
        )
