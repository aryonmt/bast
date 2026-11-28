"""Integration tests for the REST entrypoint (``/healthz`` only for now).

The app is driven through its raw ASGI interface, so the tests need no HTTP client library.
"""

from collections.abc import Coroutine, MutableMapping
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from bast_agent.entrypoints.api.app import create_app
from bast_agent.entrypoints.settings import Settings

pytestmark = pytest.mark.integration


def _settings(runs_root: Path) -> Settings:
    return Settings(service_token=SecretStr("test-service-token"), runs_root=runs_root)


def _drive(coro: Coroutine[Any, Any, None]) -> None:
    """Run a coroutine that never suspends, without an event loop (sockets are blocked in tests)."""
    try:
        coro.send(None)
    except StopIteration:
        return
    msg = "the request suspended; the test app must answer without waiting on I/O"
    raise AssertionError(msg)


def get(path: str) -> tuple[int, bytes]:
    """Send one GET request to the app and return ``(status, body)``."""
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
    }
    messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(dict(message))

    _drive(create_app(_settings(Path("unused-runs-root")))(scope, receive, send))
    status = messages[0]["status"]
    return status, b"".join(m.get("body", b"") for m in messages[1:])


def test_healthz_reports_ok() -> None:
    status, body = get("/healthz")
    assert status == 200
    assert body == b'{"status":"ok"}'


def test_unknown_path_is_404() -> None:
    status, _ = get("/v1/unknown")
    assert status == 404
