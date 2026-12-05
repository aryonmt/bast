"""Live status of stages 2 and 4 model calls in the run's ``llm_progress.json``.

The file is an artifact, not a trace event: the console reads it while the stage is running, so
a person can see each request as it is sent, answered, retried or failed.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from bast_agent.kernel.errors import RunNotFoundError

if TYPE_CHECKING:
    from collections.abc import Callable

    from bast_agent.ports.run_store import RunStore

PROGRESS_FILE = "llm_progress.json"
_REVIEW_BATCH_ID = re.compile(r"s04-([0-9]{3,12})")


class CallProgress:
    """Keeps one entry per attempt and rewrites ``llm_progress.json`` after every change."""

    def __init__(
        self,
        store: RunStore,
        run_id: str,
        redact: Callable[[str], str] | None = None,
        *,
        preserve_existing: bool = False,
    ) -> None:
        """Bind the progress log to one run folder."""
        self._store = store
        self._run_id = run_id
        self._redact = redact or (lambda text: text)
        self._calls: list[dict[str, Any]] = []
        if preserve_existing:
            try:
                previous = json.loads(store.read_text(run_id, PROGRESS_FILE))
                if isinstance(previous, dict) and isinstance(previous.get("calls"), list):
                    self._calls = [entry for entry in previous["calls"] if isinstance(entry, dict)]
            except (RunNotFoundError, ValueError):
                pass
        self._lock = threading.Lock()
        self._review_count = max(
            (
                int(match[1])
                for entry in self._calls
                if (match := _REVIEW_BATCH_ID.fullmatch(str(entry.get("batch_id")))) is not None
            ),
            default=0,
        )

    def start(self, batch_id: str, pass_name: str, attempt: int) -> tuple[int, str]:
        """Record an extraction attempt and return its index and log reference."""
        with self._lock:
            call_id = f"s02-{len(self._calls) + 1:03d}"
            return self._append(batch_id, pass_name, attempt, call_id=call_id)

    def start_review(self, pass_name: str) -> tuple[int, str]:
        """Allocate one run-wide review ID and return its index and log reference."""
        with self._lock:
            self._review_count += 1
            batch_id = f"s04-{self._review_count:03d}"
            return self._append(batch_id, pass_name, 1, call_id=batch_id)

    def start_stage_call(
        self,
        stage_prefix: str,
        pass_name: str,
        *,
        attempt: int = 1,
        label: str = "",
    ) -> tuple[int, str]:
        """Record one LLM call for stage 6+ and return its index and log reference."""
        with self._lock:
            seq = (
                sum(
                    1
                    for entry in self._calls
                    if str(entry.get("batch_id", "")).startswith(f"{stage_prefix}-")
                )
                + 1
            )
            call_id = f"{stage_prefix}-{seq:03d}"
            batch_id = f"{call_id}:{label}" if label else call_id
            return self._append(batch_id, pass_name, attempt, call_id=call_id)

    def _append(
        self, batch_id: str, pass_name: str, attempt: int, *, call_id: str
    ) -> tuple[int, str]:
        call_ref = f"{self._run_id}/{call_id}"
        self._calls.append(
            {
                "batch_id": batch_id,
                "pass": pass_name,
                "attempt": attempt,
                "call_ref": call_ref,
                "state": "running",
                "started_at": _now(),
                "ended_at": None,
                "error": None,
            }
        )
        self._flush()
        return len(self._calls) - 1, call_ref

    def finish(
        self,
        index: int,
        state: str,
        error: str | None = None,
        raw_output: str | None = None,
    ) -> None:
        """Record how an attempt ended: ``ok``, ``invalid`` or ``unavailable``.

        ``raw_output`` keeps the text of an invalid answer, so a stopped run still shows it.
        """
        with self._lock:
            entry = self._calls[index]
            entry["state"] = state
            entry["ended_at"] = _now()
            entry["error"] = None if error is None else self._redact(error)
            if raw_output is not None:
                entry["raw_output"] = self._redact(raw_output)
            self._flush()

    def key_error(self, index: int, description: str) -> None:
        """Record a local key label and error while the logical call is still running."""
        with self._lock:
            errors = self._calls[index].setdefault("key_errors", [])
            safe = self._redact(description)
            if safe not in errors:
                errors.append(safe)
                self._flush()

    def _flush(self) -> None:
        self._store.write_json(self._run_id, PROGRESS_FILE, {"calls": self._calls})


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")
