"""Integration tests for the debug console: read-only run listing, timeline and the HTML page.

Driven through the raw ASGI interface like ``test_api.py``; no sockets, no LLM.
"""

import json
from collections.abc import Awaitable, Coroutine, MutableMapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bast_agent.domain.request import RunRequest
from bast_agent.domain.run import RunState, RunStatus
from bast_agent.entrypoints.debug.app import create_debug_app

pytestmark = pytest.mark.integration

RUN_ID = "20261125T101500Z-000001"


def _drive(coro: Awaitable[None]) -> None:
    if not isinstance(coro, Coroutine):
        msg = "the app must return a coroutine"
        raise TypeError(msg)
    try:
        coro.send(None)
    except StopIteration:
        return
    msg = "the request suspended; the debug app must answer without waiting on I/O"
    raise AssertionError(msg)


TEST_TOKEN = "test-console-token"
LOCAL_HOST = (b"host", b"localhost:8000")


def _token_header(token: str = TEST_TOKEN) -> tuple[bytes, bytes]:
    return (b"x-console-token", token.encode())


def get(
    runs_root: Path, path: str, headers: list[tuple[bytes, bytes]] | None = None
) -> tuple[int, str, bytes]:
    """Send one GET request and return ``(status, content_type, body)``."""
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers if headers is not None else [LOCAL_HOST, _token_header()],
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
    }
    messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(dict(message))

    _drive(create_debug_app(runs_root, token=TEST_TOKEN)(scope, receive, send))
    start = messages[0]
    content_type = next(
        (v.decode() for k, v in start.get("headers", []) if k == b"content-type"), ""
    )
    return start["status"], content_type, b"".join(m.get("body", b"") for m in messages[1:])


@pytest.fixture
def runs_root(tmp_path: Path) -> Path:
    run = tmp_path / RUN_ID
    run.mkdir(parents=True)
    (run / "status.json").write_text(
        json.dumps({"run_id": RUN_ID, "state": "COMPLETED", "stage": "s02_extract"}),
        encoding="utf-8",
    )
    (run / "blocks.json").write_text('{"blocks": []}', encoding="utf-8")
    (run / "trace.jsonl").write_text(
        json.dumps({"ts": "t", "run_id": RUN_ID, "event": "run.started", "stage": None, "data": {}})
        + "\n",
        encoding="utf-8",
    )
    return tmp_path


def test_run_list_shows_each_run_folder_with_its_state(runs_root: Path) -> None:
    status, _, body = get(runs_root, "/api/runs")

    assert status == 200
    runs = json.loads(body)
    assert runs == [{"run_id": RUN_ID, "state": "COMPLETED", "stage": "s02_extract"}]


def test_run_timeline_returns_files_and_trace_for_one_run(runs_root: Path) -> None:
    status, _, body = get(runs_root, f"/api/runs/{RUN_ID}/timeline")

    assert status == 200
    timeline = json.loads(body)
    assert {f["name"] for f in timeline["files"]} >= {"status.json", "blocks.json"}
    assert [e["event"] for e in timeline["run_events"]] == ["run.started"]


def test_unknown_run_is_404_not_an_empty_success(runs_root: Path) -> None:
    status, _, _ = get(runs_root, "/api/runs/20991231T235959Z-ffffff/timeline")
    assert status == 404


def test_run_id_path_traversal_is_rejected(runs_root: Path) -> None:
    status, _, _ = get(runs_root, "/api/runs/..%2F..%2Fetc/timeline")
    assert status in (400, 404)


def test_root_serves_the_html_console(runs_root: Path) -> None:
    status, content_type, body = get(runs_root, "/")

    assert status == 200
    assert content_type.startswith("text/html")
    assert b"<html" in body.lower()


def _post_headers(token: str | None = TEST_TOKEN) -> list[tuple[bytes, bytes]]:
    headers = [LOCAL_HOST, (b"content-type", b"application/json")]
    if token is not None:
        headers.append((b"x-console-token", token.encode()))
    return headers


def post(
    runs_root: Path,
    path: str,
    body: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, bytes]:
    """Send one POST request and return ``(status, body)``."""
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers if headers is not None else _post_headers(),
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
    }
    messages: list[dict[str, Any]] = []
    sent = {"done": False}

    async def receive() -> dict[str, Any]:
        if sent["done"]:
            return {"type": "http.disconnect"}
        sent["done"] = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(dict(message))

    _drive(
        create_debug_app(runs_root, runner_factory=_scripted_runner, token=TEST_TOKEN)(
            scope, receive, send
        )
    )
    return messages[0]["status"], b"".join(m.get("body", b"") for m in messages[1:])


def _scripted_runner() -> "_NoopRunner":
    """A runner that never touches the disk or a model: these tests only check HTTP."""
    return _NoopRunner()


def test_stage_run_rejects_an_unknown_stage_name(runs_root: Path) -> None:
    status, body = post(runs_root, "/api/runs", b'{"stage": "s99_nope", "markdown": "# A"}')

    assert status == 400
    assert json.loads(body)["error"] == "unknown_stage"


def test_stage_run_rejects_an_empty_document(runs_root: Path) -> None:
    status, body = post(runs_root, "/api/runs", b'{"stage": "s01_ingest", "markdown": "  "}')

    assert status == 400
    assert json.loads(body)["error"] == "document_empty"


def test_page_receives_the_console_token_and_no_placeholder(runs_root: Path) -> None:
    _, _, body = get(runs_root, "/")

    assert b"__CONSOLE_TOKEN__" not in body
    assert f'content="{TEST_TOKEN}"'.encode() in body


def test_requests_with_a_foreign_host_are_refused(runs_root: Path) -> None:
    """A DNS-rebinding page reaches the console under its own host name: refuse it."""
    status, _, body = get(runs_root, "/api/runs", [(b"host", b"evil.example:8000")])
    assert status == 403
    assert json.loads(body)["error"] == "forbidden_host"

    status, _, _ = get(runs_root, "/api/runs", [])
    assert status == 403


def test_requests_with_a_foreign_origin_are_refused(runs_root: Path) -> None:
    headers = [LOCAL_HOST, (b"origin", b"https://attacker.example")]
    status, _, body = get(runs_root, "/api/runs", headers)

    assert status == 403
    assert json.loads(body)["error"] == "forbidden_origin"


def test_local_origin_and_bracketed_ipv6_host_are_accepted(runs_root: Path) -> None:
    headers = [
        (b"host", b"[::1]:8000"),
        (b"origin", b"http://localhost:8000"),
        _token_header(),
    ]
    status, _, _ = get(runs_root, "/api/runs", headers)

    assert status == 200


def test_stage_run_without_the_console_token_is_refused(runs_root: Path) -> None:
    body = b'{"stage": "s01_ingest", "markdown": "# A"}'

    missing = post(runs_root, "/api/runs", body, headers=_post_headers(token=None))
    wrong = post(runs_root, "/api/runs", body, headers=_post_headers(token="guess"))

    assert missing[0] == 403
    assert json.loads(missing[1])["error"] == "invalid_console_token"
    assert wrong[0] == 403
    assert not any(p.name != RUN_ID for p in runs_root.iterdir() if p.is_dir())


class _NoopRunner:
    """Returns at once without running a pipeline, so no background work outlives the test."""

    def run(
        self, request: RunRequest, *, run_id: str | None = None, only_stage: str | None = None
    ) -> RunStatus:
        return RunStatus(
            run_id=run_id or "noop",
            state=RunState.COMPLETED,
            stage=None,
            started_at=datetime.now(UTC),
        )


def test_stage_run_with_the_console_token_starts(runs_root: Path) -> None:
    scope_headers = _post_headers()
    body = b'{"stage": "s01_ingest", "markdown": "# A"}'
    messages: list[dict[str, Any]] = []
    sent = {"done": False}

    async def receive() -> dict[str, Any]:
        if sent["done"]:
            return {"type": "http.disconnect"}
        sent["done"] = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(dict(message))

    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/runs",
        "raw_path": b"/api/runs",
        "query_string": b"",
        "headers": scope_headers,
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
    }
    app = create_debug_app(runs_root, runner_factory=_NoopRunner, token=TEST_TOKEN)
    _drive(app(scope, receive, send))

    assert messages[0]["status"] == 202


def test_read_routes_need_the_console_token(runs_root: Path) -> None:
    """Run listings and timelines are refused to a local client that lacks the token."""
    status, _, body = get(runs_root, "/api/runs", [LOCAL_HOST])
    assert status == 403
    assert json.loads(body)["error"] == "invalid_console_token"

    status, _, _ = get(runs_root, f"/api/runs/{RUN_ID}/timeline", [LOCAL_HOST])
    assert status == 403

    status, _, _ = get(runs_root, "/api/runs", [LOCAL_HOST, _token_header("guess")])
    assert status == 403
