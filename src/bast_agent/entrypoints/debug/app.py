"""Debug console: a local web view of run folders, plus a single-stage runner.

Routes: ``GET /`` (the page), ``GET /api/runs`` (run folders and their state),
``GET /api/runs/{run_id}/timeline`` (files, stages and trace of one run) and
``POST /api/runs`` with ``{"stage": "<name>", "markdown": "<text>"}`` which runs one stage in a
new run folder (or the whole pipeline when ``stage`` is ``all``). Existing run folders are never
written. One run may be active at a time. Bind the console to localhost only.
"""

import json
import secrets
import threading
from collections.abc import Awaitable, Callable, MutableMapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.domain.run import RunStatus
from bast_agent.entrypoints.bootstrap import build_runner, build_runtime
from bast_agent.entrypoints.debug.guard import lower_headers, request_error
from bast_agent.entrypoints.settings import Settings
from bast_agent.kernel.errors import BastError
from bast_agent.kernel.ids import RUN_ID_TOKEN_BYTES, generate_run_id, validate_run_id
from bast_agent.modules.registry import STAGE_NAMES
from bast_agent.modules.run_timeline import EventEntry, build_timeline

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[Message], Awaitable[None]]

_PAGE = Path(__file__).with_name("console.html")
_STATUS_FILE = "status.json"
_TIMELINE_PATH_PARTS = 4
_ALL = "all"
CONSOLE_TOKEN_BYTES = 32
_TOKEN_PLACEHOLDER = b"__CONSOLE_TOKEN__"


class StageRunner(Protocol):
    """What the console needs from the pipeline (``PipelineRunner`` satisfies it)."""

    def run(
        self, request: RunRequest, *, run_id: str | None = None, only_stage: str | None = None
    ) -> RunStatus:
        """Run the whole pipeline, or only ``only_stage``, and return the final status."""
        ...


RunnerFactory = Callable[[], StageRunner]


def create_debug_app(
    runs_root: Path,
    *,
    runner_factory: RunnerFactory | None = None,
    token: str | None = None,
) -> Callable[[Scope, Receive, Send], Awaitable[None]]:
    """Build the ASGI console over ``runs_root``.

    Every request must name a localhost ``Host`` (this blocks DNS rebinding), and a request
    carrying an ``Origin`` must come from localhost too. Starting a run also needs the console
    token in the ``X-Console-Token`` header; the page receives that token when it is served, so
    another website cannot start runs in the browser of the person using the console.

    Args:
        runs_root: Folder holding one sub-folder per run.
        runner_factory: Builds the runner for a stage run (tests inject a scripted one).
            Defaults to the configured pipeline.
        token: Console token. A random one is generated when ``None``.

    Returns:
        An ASGI application.
    """
    starter = _RunStarter(runs_root, runner_factory or _default_runner_factory)
    console_token = token or secrets.token_urlsafe(CONSOLE_TOKEN_BYTES)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await _respond(send, 404, "application/json", {"error": "not_found"})
            return
        headers = lower_headers(scope)
        error = request_error(scope, headers, console_token)
        if error is not None:
            await _respond(send, 403, "application/json", {"error": error})
            return
        path: str = scope["path"]
        if scope["method"] == "POST":
            if path != "/api/runs":
                await _respond(send, 405, "application/json", {"error": "method_not_allowed"})
                return
            await _start(send, starter, await _read_body(receive))
            return
        if scope["method"] != "GET":
            await _respond(send, 405, "application/json", {"error": "method_not_allowed"})
            return
        await _serve_get(send, runs_root, path, console_token)

    return app


async def _serve_get(send: Send, runs_root: Path, path: str, console_token: str) -> None:
    """Serve one GET route: the page, run listings or one run's timeline."""
    if path == "/":
        page = _PAGE.read_bytes().replace(_TOKEN_PLACEHOLDER, console_token.encode("ascii"))
        await _respond_bytes(send, 200, "text/html; charset=utf-8", page)
        return
    if path == "/api/runs":
        await _respond(send, 200, "application/json", _list_runs(runs_root))
        return
    parts = path.strip("/").split("/")
    if (
        len(parts) == _TIMELINE_PATH_PARTS
        and parts[:2] == ["api", "runs"]
        and parts[3] == "timeline"
    ):
        await _timeline(send, runs_root, parts[2])
        return
    await _respond(send, 404, "application/json", {"error": "not_found"})


class RunInProgressError(Exception):
    """Raised when a stage run is requested while another one is still active."""


class _RunStarter:
    """Runs one stage (or all) in a new run folder on a background thread; one at a time."""

    def __init__(self, runs_root: Path, factory: RunnerFactory) -> None:
        self._runs_root = runs_root
        self._factory = factory
        self._lock = threading.Lock()
        self._active = False

    def start(self, stage: str, markdown: str) -> str:
        """Start the run and return its id; raise ``RunInProgressError`` if one is active."""
        with self._lock:
            if self._active:
                raise RunInProgressError
            self._active = True
        request = RunRequest(document=DocumentInput(doc_id="debug", version="1", markdown=markdown))
        only = None if stage == _ALL else stage
        run_id = generate_run_id(datetime.now(UTC), secrets.token_hex(RUN_ID_TOKEN_BYTES))
        thread = threading.Thread(
            target=self._work,
            args=(request, run_id, only),
            name=f"bast-debug-{run_id}",
            daemon=True,
        )
        thread.start()
        return run_id

    def _work(self, request: RunRequest, run_id: str, only: str | None) -> None:
        try:
            self._factory().run(request, run_id=run_id, only_stage=only)
        finally:
            with self._lock:
                self._active = False


def _default_runner_factory() -> StageRunner:
    return build_runner(build_runtime(Settings()))


async def _read_body(receive: Receive) -> bytes:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message["type"] != "http.request":
            break
        chunks.append(bytes(message.get("body", b"")))
        if not message.get("more_body", False):
            break
    return b"".join(chunks)


async def _start(send: Send, starter: _RunStarter, body: bytes) -> None:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        await _respond(send, 400, "application/json", {"error": "invalid_json"})
        return
    if not isinstance(payload, dict):
        await _respond(send, 400, "application/json", {"error": "invalid_json"})
        return
    stage = payload.get("stage")
    markdown = payload.get("markdown")
    if stage != _ALL and stage not in STAGE_NAMES:
        await _respond(send, 400, "application/json", {"error": "unknown_stage"})
        return
    if not isinstance(markdown, str) or not markdown.strip():
        await _respond(send, 400, "application/json", {"error": "document_empty"})
        return
    try:
        run_id = starter.start(str(stage), markdown)
    except RunInProgressError:
        await _respond(send, 409, "application/json", {"error": "run_in_progress"})
        return
    await _respond(send, 202, "application/json", {"run_id": run_id, "stage": stage})


async def _timeline(send: Send, runs_root: Path, run_id: str) -> None:
    try:
        validate_run_id(run_id)
    except BastError:
        await _respond(send, 400, "application/json", {"error": "invalid_run_id"})
        return
    run_dir = runs_root / run_id
    if not run_dir.is_dir():
        await _respond(send, 404, "application/json", {"error": "run_not_found"})
        return
    timeline = build_timeline(run_dir)
    body: dict[str, Any] = {
        "run_id": run_id,
        "files": [{"name": f.name, "size_bytes": f.size_bytes} for f in timeline.files],
        "stages": [
            {
                "name": s.name,
                "outcome": s.outcome,
                "artifacts": s.artifacts,
                "events": [_event(e) for e in s.events],
            }
            for s in timeline.stages
        ],
        "run_events": [_event(e) for e in timeline.run_events],
        "warnings": timeline.warnings,
    }
    await _respond(send, 200, "application/json", body)


def _list_runs(runs_root: Path) -> list[dict[str, Any]]:
    if not runs_root.is_dir():
        return []
    runs: list[dict[str, Any]] = []
    for run_dir in sorted(runs_root.iterdir(), reverse=True):
        if not run_dir.is_dir():
            continue
        status = _read_status(run_dir / _STATUS_FILE)
        runs.append(
            {
                "run_id": run_dir.name,
                "state": status.get("state"),
                "stage": status.get("stage"),
            }
        )
    return runs


def _read_status(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _event(event: EventEntry) -> dict[str, Any]:
    return {"ts": event.ts, "event": event.event, "stage": event.stage, "data": event.data}


async def _respond(send: Send, status: int, content_type: str, body: object) -> None:
    await _respond_bytes(send, status, content_type, json.dumps(body).encode("utf-8"))


async def _respond_bytes(send: Send, status: int, content_type: str, body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", content_type.encode("ascii"))],
        }
    )
    await send({"type": "http.response.body", "body": body})
