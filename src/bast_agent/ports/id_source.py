"""``IdSource`` port: random hex tokens for run, trace and span ids and canaries."""

from typing import Protocol


class IdSource(Protocol):
    """Source of random identifiers."""

    def token_hex(self, nbytes: int) -> str:
        """Return ``nbytes`` random bytes as ``2 * nbytes`` lowercase hex characters."""
        ...
