"""``FsRunStore``: ``RunStore`` on the local file system.

Run folders contain console metadata and numbered outputs. The root is created on demand.
Writes are atomic (see ``atomic_write``) and serialized in the service process. Run IDs and
artifact names are validated before constructing a path.
"""

import threading
import time
from collections.abc import Callable
from pathlib import Path

from src.adapters.storage.atomic_write import (
    REPLACE_ATTEMPTS,
    REPLACE_PAUSE_SECONDS,
    atomic_write_bytes,
)
from src.domain.run import ArtifactRef
from src.kernel.errors import RunNotFoundError
from src.kernel.hashing import HASH_PREFIX, dump_artifact_json, sha256_hex
from src.kernel.ids import validate_artifact_name, validate_run_id
from src.kernel.run_layout import (
    CONSOLE_FILES,
    OUTPUTS_FOLDER,
    console_path,
    numbered_outputs,
)

_WRITE_LOCK = threading.Lock()


class FsRunStore:
    """Artifact store rooted at ``root``.

    Args:
        root: Folder holding one sub-folder per run.
        writer: Atomic byte writer (injectable for tests).
        sleep: Pause function between read retries (injectable for tests).
    """

    def __init__(
        self,
        root: Path,
        *,
        writer: Callable[[Path, bytes], None] = atomic_write_bytes,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Remember the root folder, the writer and the pause function."""
        self._root = root
        self._writer = writer
        self._sleep = sleep

    def path_for(self, run_id: str, name: str) -> Path:
        """Return the absolute path of an artifact (it may not exist yet).

        Args:
            run_id: Valid run id.
            name: Valid artifact name.

        Returns:
            Path inside ``<root>/<run_id>``.
        """
        run_dir = self._root / validate_run_id(run_id)
        name = validate_artifact_name(name)
        if name in CONSOLE_FILES:
            return console_path(run_dir, name)
        outputs = numbered_outputs(run_dir)
        if name in outputs:
            return outputs[name][1]
        legacy = run_dir / name
        if legacy.is_file():
            return legacy
        sequence = max((number for number, _ in outputs.values()), default=0) + 1
        path = run_dir / OUTPUTS_FOLDER / name
        return path.with_name(f"{sequence}-{path.name}")

    def write_json(self, run_id: str, name: str, data: object) -> ArtifactRef:
        """Store ``data`` as pretty JSON atomically and return its reference."""
        return self._write(run_id, name, dump_artifact_json(data))

    def write_text(self, run_id: str, name: str, text: str) -> ArtifactRef:
        """Store UTF-8 text atomically and return its reference."""
        return self._write(run_id, name, text.encode("utf-8"))

    def append_text(self, run_id: str, name: str, text: str) -> None:
        """Append UTF-8 text in place, so each journal line is written as one append.

        Appends are not atomic like ``write_text``; a reader may see a partial last line
        while a run is still going, which is acceptable for a debugging journal.
        """
        path = self.path_for(run_id, name)
        with _WRITE_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="") as handle:
                handle.write(text)

    def read_text(self, run_id: str, name: str) -> str:
        """Return the stored text.

        A reader can race the atomic replace of a writer; on Windows that shows up as a
        ``PermissionError``, so the read is retried a few times like the write is.

        Raises:
            RunNotFoundError: If the artifact does not exist.
            PermissionError: If the file stays locked after all attempts.
        """
        path = self.path_for(run_id, name)
        try:
            return _read_with_retry(path, self._sleep)
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError) as exc:
            msg = f"{name} not found in run {run_id}"
            raise RunNotFoundError(msg) from exc

    def _write(self, run_id: str, name: str, data: bytes) -> ArtifactRef:
        with _WRITE_LOCK:
            self._writer(self.path_for(run_id, name), data)
        return ArtifactRef(
            name=name,
            sha256=f"{HASH_PREFIX}{sha256_hex(data)}",
            size_bytes=len(data),
        )

    def read_bytes(self, run_id: str, name: str) -> bytes:
        """Read exact bytes, retrying transient sharing violations."""
        path = self.path_for(run_id, name)
        try:
            for attempt in range(1, REPLACE_ATTEMPTS):
                try:
                    return path.read_bytes()
                except PermissionError:
                    self._sleep(REPLACE_PAUSE_SECONDS * attempt)
            return path.read_bytes()
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError) as exc:
            msg = f"{name} not found in run {run_id}"
            raise RunNotFoundError(msg) from exc


def _read_with_retry(path: Path, sleep: Callable[[float], None]) -> str:
    """Read UTF-8 text, retrying ``PermissionError`` (a writer holds the file)."""
    for attempt in range(1, REPLACE_ATTEMPTS):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            sleep(REPLACE_PAUSE_SECONDS * attempt)
    return path.read_text(encoding="utf-8")
