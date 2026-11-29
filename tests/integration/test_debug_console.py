"""Integration tests for the debug console: read-only run listing, timeline and the HTML page.

Driven through the raw ASGI interface like ``test_api.py``; no sockets, no LLM.
"""

import json
from collections.abc import Awaitable, Coroutine, MutableMapping
from pathlib import Path
from typing import Any

import pytest

from bast_agent.entrypoints.bootstrap import build_runner, build_runtime
from bast_agent.entrypoints.debug.app import create_debug_app
from bast_agent.entrypoints.settings import Settings
from tests.fakes.llm import ScriptedLlm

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


def get(runs_root: Path, path: str) -> tuple[int, str, bytes]:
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
        "headers": [],
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
    }
    messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(dict(message))

    _drive(create_debug_app(runs_root)(scope, receive, send))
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


def post(runs_root: Path, path: str, body: bytes = b"") -> tuple[int, bytes]:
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
        "headers": [(b"content-type", b"application/json")],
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

    _drive(create_debug_app(runs_root, runner_factory=_scripted_runner)(scope, receive, send))
    return messages[0]["status"], b"".join(m.get("body", b"") for m in messages[1:])


def _scripted_runner():
    """A runner over fakes: no network, no model key."""
    return build_runner(build_runtime(Settings(runs_root=Path("unused"))), ScriptedLlm())


def test_stage_run_rejects_an_unknown_stage_name(runs_root: Path) -> None:
    status, body = post(runs_root, "/api/runs", b'{"stage": "s99_nope", "markdown": "# A"}')

    assert status == 400
    assert json.loads(body)["error"] == "unknown_stage"


def test_stage_run_rejects_an_empty_document(runs_root: Path) -> None:
    status, body = post(runs_root, "/api/runs", b'{"stage": "s01_ingest", "markdown": "  "}')

    assert status == 400
    assert json.loads(body)["error"] == "document_empty"
