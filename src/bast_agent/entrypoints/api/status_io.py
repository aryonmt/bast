"""Run-status I/O with retries for transient Windows sharing errors.

A status file may be held open by another reader or an indexer while it is replaced, so reads and
writes are retried a few times with a short pause. A lock serialises access inside one process.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

from bast_agent.domain.run import RunStatus

if TYPE_CHECKING:
    from bast_agent.ports.run_store import RunStore

STATUS_ARTIFACT = "status.json"
_ATTEMPTS = 5
_RETRY_DELAY_SECONDS = 0.01


class StatusIO:
    """Reads and writes ``status.json`` of a run through a ``RunStore``."""

    def __init__(self, store: RunStore) -> None:
        """Keep the store and create the lock that serialises status access."""
        self._store = store
        self._lock = threading.Lock()

    def read(self, run_id: str) -> RunStatus:
        """Return the run's status, retrying transient read errors.

        Raises:
            OSError: If the file stays unreadable after every attempt.
            ValueError: If the file is not a valid status (raised at once, not retried).
        """
        last_error: OSError | None = None
        for attempt in range(_ATTEMPTS):
            try:
                with self._lock:
                    raw = self._store.read_text(run_id, STATUS_ARTIFACT)
            except OSError as exc:
                last_error = exc
                if attempt + 1 < _ATTEMPTS:
                    time.sleep(_RETRY_DELAY_SECONDS)
            else:
                return RunStatus.model_validate_json(raw)
        if last_error is None:
            msg = f"status of run '{run_id}' could not be read"
            raise OSError(msg)
        raise last_error

    def write(self, run_id: str, status: RunStatus) -> None:
        """Store the status, retrying a transient ``PermissionError`` a few times.

        Raises:
            PermissionError: If the replace is still refused after every attempt.
        """
        for attempt in range(_ATTEMPTS):
            try:
                with self._lock:
                    self._store.write_json(run_id, STATUS_ARTIFACT, status)
            except PermissionError:
                if attempt + 1 >= _ATTEMPTS:
                    raise
                time.sleep(_RETRY_DELAY_SECONDS)
            else:
                return
