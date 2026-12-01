"""Unit tests for optional OpenAPI discovery."""

import pytest

from bast_agent.entrypoints.api.openapi_fetch import fetch_openapi

pytestmark = pytest.mark.unit


class BlockedProbe:
    """Probe that raises when its network request is blocked."""

    def get_json(self, path: str) -> dict[str, object]:
        """Raise the kind of non-I/O exception a test network guard can produce."""
        del path
        msg = "network access is blocked"
        raise UserWarning(msg)


def test_fetch_openapi_continues_when_probe_raises_unexpected_exception() -> None:
    """A failed optional OpenAPI fetch should not fail the pipeline run."""
    assert fetch_openapi(BlockedProbe(), timeout_seconds=0.1) == {}
