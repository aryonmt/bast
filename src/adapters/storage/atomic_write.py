"""Atomic file writes: temp file in the same folder, then ``os.replace``.

A reader never observes a half-written artifact: it sees the old file or the new one.
On Windows ``os.replace`` can fail with ``PermissionError`` while an indexer or antivirus
holds the target open; the write is retried a few times with a short pause.
"""

import contextlib
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

REPLACE_ATTEMPTS = 5
REPLACE_PAUSE_SECONDS = 0.05


def atomic_write_bytes(
    path: Path,
    data: bytes,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Write ``data`` to ``path`` atomically.

    Args:
        path: Destination; parent folders are created.
        data: Bytes to store.
        sleep: Pause function between retries (injectable for tests).

    Raises:
        PermissionError: If the replace still fails after all attempts.
        OSError: On any other I/O failure; the temp file is removed first.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".part")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(tmp, path, sleep)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _replace_with_retry(source: Path, target: Path, sleep: Callable[[float], None]) -> None:
    for attempt in range(1, REPLACE_ATTEMPTS + 1):
        try:
            source.replace(target)
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS:
                raise
            sleep(REPLACE_PAUSE_SECONDS * attempt)
        else:
            return
