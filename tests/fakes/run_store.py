"""In-memory ``RunStore`` with the same validation as ``FsRunStore``."""

from src.domain.run import ArtifactRef
from src.kernel.errors import RunNotFoundError
from src.kernel.hashing import HASH_PREFIX, dump_artifact_json, sha256_hex
from src.kernel.ids import validate_artifact_name, validate_run_id


class InMemoryRunStore:
    """Dictionary-backed run store; ``files`` maps ``(run_id, name)`` to bytes."""

    def __init__(self) -> None:
        self.files: dict[tuple[str, str], bytes] = {}

    def write_json(self, run_id: str, name: str, data: object) -> ArtifactRef:
        return self._write(run_id, name, dump_artifact_json(data))

    def write_text(self, run_id: str, name: str, text: str) -> ArtifactRef:
        return self._write(run_id, name, text.encode("utf-8"))

    def append_text(self, run_id: str, name: str, text: str) -> None:
        key = (validate_run_id(run_id), validate_artifact_name(name))
        self.files[key] = self.files.get(key, b"") + text.encode("utf-8")

    def read_text(self, run_id: str, name: str) -> str:
        key = (validate_run_id(run_id), validate_artifact_name(name))
        try:
            return self.files[key].decode("utf-8")
        except KeyError as exc:
            msg = f"{name} not found in run {run_id}"
            raise RunNotFoundError(msg) from exc

    def read_bytes(self, run_id: str, name: str) -> bytes:
        """Return the exact artifact bytes."""
        key = (validate_run_id(run_id), validate_artifact_name(name))
        try:
            return self.files[key]
        except KeyError as exc:
            msg = f"{name} not found in run {run_id}"
            raise RunNotFoundError(msg) from exc

    def _write(self, run_id: str, name: str, data: bytes) -> ArtifactRef:
        self.files[(validate_run_id(run_id), validate_artifact_name(name))] = data
        return ArtifactRef(
            name=name, sha256=f"{HASH_PREFIX}{sha256_hex(data)}", size_bytes=len(data)
        )
