"""Real ``Clock`` and ``IdSource`` implementations (system time and OS randomness)."""

import secrets
import time
from datetime import UTC, datetime


class SystemClock:
    """``Clock`` backed by the operating system."""

    def now(self) -> datetime:
        """Return the current UTC time."""
        return datetime.now(UTC)

    def monotonic(self) -> float:
        """Return ``time.monotonic()``."""
        return time.monotonic()


class SecureIdSource:
    """``IdSource`` backed by ``secrets.token_hex``."""

    def token_hex(self, nbytes: int) -> str:
        """Return ``nbytes`` cryptographically random bytes as hex."""
        return secrets.token_hex(nbytes)
