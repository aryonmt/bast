"""Bounded, cancellable fetch of a target's OpenAPI document (entrypoint helper).

The fetch runs on a daemon thread. The caller waits at most ``timeout_seconds`` and gives up early
when ``cancel_event`` is set. An abandoned fetch cannot write results afterwards, and its probe is
closed so the connection does not stay open.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Protocol

logger = logging.getLogger(__name__)

OPENAPI_PATH = "/openapi.json"
_POLL_INTERVAL_SECONDS = 0.02
_JOIN_TIMEOUT_SECONDS = 0.5


class OpenApiSource(Protocol):
    """The one call this helper needs from a probe."""

    def get_json(self, path: str) -> dict[str, Any]:
        """Return the JSON object at ``path``."""
        ...


def fetch_openapi(
    probe: OpenApiSource,
    *,
    timeout_seconds: float,
    cancel_event: threading.Event | None = None,
    path: str = OPENAPI_PATH,
    close_on_abandon: bool = True,
) -> dict[str, Any]:
    """Return the OpenAPI document, or ``{}`` when it is unavailable, late or cancelled."""
    if _is_cancelled(cancel_event):
        return {}
    box = _FetchBox()
    fetcher = threading.Thread(
        target=box.load, args=(probe, cancel_event, path), name="bast-openapi-fetch", daemon=True
    )
    fetcher.start()
    _wait(box.done, timeout_seconds, cancel_event)
    result = box.finish(cancel_event)
    if box.abandoned.is_set() and close_on_abandon:
        _close(probe)
    fetcher.join(timeout=_JOIN_TIMEOUT_SECONDS)
    return result


class _FetchBox:
    """Shared state between the caller and its fetch thread (guarded by one lock)."""

    def __init__(self) -> None:
        self.done = threading.Event()
        self.abandoned = threading.Event()
        self._lock = threading.Lock()
        self._doc: dict[str, Any] | None = None

    def load(
        self, probe: OpenApiSource, cancel_event: threading.Event | None, path: str = OPENAPI_PATH
    ) -> None:
        """Fetch on the worker thread; store the result only if nobody abandoned the fetch."""
        try:
            if _is_cancelled(cancel_event) or self.abandoned.is_set():
                return
            doc = probe.get_json(path)
        except Exception:  # noqa: BLE001 - optional probe failures must not fail the run
            if not self.abandoned.is_set():
                logger.warning("OpenAPI fetch failed; continuing without OpenAPI")
        else:
            with self._lock:
                if not self.abandoned.is_set():
                    self._doc = doc
        finally:
            self.done.set()

    def finish(self, cancel_event: threading.Event | None) -> dict[str, Any]:
        """Decide the outcome: abandon the fetch if it is late or cancelled."""
        with self._lock:
            if self.done.is_set() and not _is_cancelled(cancel_event):
                return self._doc or {}
            self.abandoned.set()
            return {}


def _wait(done: threading.Event, timeout_seconds: float, cancel: threading.Event | None) -> None:
    deadline = time.monotonic() + timeout_seconds
    while not done.is_set() and not _is_cancelled(cancel):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        done.wait(timeout=min(_POLL_INTERVAL_SECONDS, remaining))


def _is_cancelled(cancel_event: threading.Event | None) -> bool:
    return cancel_event is not None and cancel_event.is_set()


def _close(probe: object) -> None:
    close = getattr(probe, "close", None)
    if callable(close):
        try:
            close()
        except OSError:
            logger.debug("Ignoring OSError while closing an abandoned probe")
