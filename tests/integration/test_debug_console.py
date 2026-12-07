"""Integration tests for the debug console: read-only run listing, timeline and the HTML page.

Driven through the raw ASGI interface like ``test_api.py``; no sockets, no LLM.
"""

import json
import threading
import time
from collections.abc import Awaitable, Callable, Coroutine, MutableMapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from src.domain.request import RunRequest
from src.domain.run import RunState, RunStatus
from src.entrypoints.debug.app import create_debug_app
from src.entrypoints.debug.runs import _RunStarter
from src.entrypoints.debug.test_systems import TargetSystemNotFoundError
from src.modules.registry import STAGE_NAMES
from src.ports.target_probe import ProbeResponse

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
    runs_root: Path,
    path: str,
    headers: list[tuple[bytes, bytes]] | None = None,
    app: Any | None = None,
    **app_kwargs: Any,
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

    application = app or create_debug_app(runs_root, token=TEST_TOKEN, **app_kwargs)
    _drive(application(scope, receive, send))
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


def test_timeline_resolves_numbered_outputs_by_logical_name(runs_root: Path) -> None:
    run = runs_root / RUN_ID
    console = run / "console"
    outputs = run / "outputs"
    console.mkdir()
    outputs.mkdir()
    (run / "status.json").rename(console / "status.json")
    (run / "trace.jsonl").rename(console / "trace.jsonl")
    (run / "blocks.json").rename(outputs / "2-blocks.json")
    (outputs / "11-matrix.json").write_text("{}", encoding="utf-8")

    status, _, body = get(runs_root, f"/api/runs/{RUN_ID}/timeline")

    assert status == 200
    timeline = json.loads(body)
    assert [entry["relative_path"] for entry in timeline["files"]] == [
        "outputs/2-blocks.json",
        "outputs/11-matrix.json",
        "console/status.json",
        "console/trace.jsonl",
    ]
    assert timeline["files"][0]["name"] == "blocks.json"
    assert timeline["run_events"][0]["event"] == "run.started"


def test_timeline_attributes_live_document_review_calls_to_their_stage(runs_root: Path) -> None:
    calls: list[dict[str, object]] = [
        {
            "batch_id": "batch-001",
            "pass": "extract",
            "state": "ok",
            "key_errors": ["BAST_GEMINI_API_KEY_2 · HTTP 429"],
        },
        {"batch_id": "s04-001", "pass": "review_business_document_source", "state": "running"},
    ]
    (runs_root / RUN_ID / "llm_progress.json").write_text(
        json.dumps({"calls": calls}), encoding="utf-8"
    )

    status, _, body = get(runs_root, f"/api/runs/{RUN_ID}/timeline")

    assert status == 200
    assert json.loads(body)["llm_calls"] == [
        {**calls[0], "stage": "s02_extract"},
        {**calls[1], "stage": "s04_semantic_judge"},
    ]


def test_timeline_highlights_a_stage_only_during_its_observed_execution(runs_root: Path) -> None:
    app = create_debug_app(runs_root, token=TEST_TOKEN)
    run = runs_root / RUN_ID
    stage = "s04_semantic_judge"
    status_path = run / "status.json"
    path = f"/api/runs/{RUN_ID}/timeline"
    status_path.write_text(json.dumps({"state": "RUNNING", "stage": stage}), encoding="utf-8")
    assert json.loads(get(runs_root, path, app=app)[2])["active_stage"] is None

    trace = run / "trace.jsonl"
    started = {"ts": "t", "run_id": RUN_ID, "stage": stage, "event": "stage.started"}
    trace.write_text(json.dumps(started) + "\n", encoding="utf-8")
    assert json.loads(get(runs_root, path, app=app)[2])["active_stage"] == stage

    completed = {**started, "event": "stage.completed"}
    trace.write_text(json.dumps(started) + "\n" + json.dumps(completed) + "\n", encoding="utf-8")
    assert json.loads(get(runs_root, path, app=app)[2])["active_stage"] is None

    trace.write_text(json.dumps(started) + "\n", encoding="utf-8")
    status_path.write_text(json.dumps({"state": "ABORTED", "stage": stage}), encoding="utf-8")
    assert json.loads(get(runs_root, path, app=app)[2])["active_stage"] is None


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


class _FakeTargetSystems:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.stopped: list[str] = []

    def list(self) -> list[dict[str, str]]:
        return [{"id": "bank-loans", "name": "تسهیلات بانکی", "state": "stopped"}]

    def start(self, system_id: str) -> dict[str, str]:
        if system_id != "bank-loans":
            raise TargetSystemNotFoundError
        self.started.append(system_id)
        return {"id": system_id, "state": "running"}

    def stop(self, system_id: str) -> dict[str, str]:
        if system_id != "bank-loans":
            raise TargetSystemNotFoundError
        self.stopped.append(system_id)
        return {"id": system_id, "state": "stopped"}


def test_target_system_list_hides_the_base_url_and_shows_controls(runs_root: Path) -> None:
    systems = _FakeTargetSystems()

    status, _, body = get(runs_root, "/api/targets", target_systems=systems)
    _, _, page = get(runs_root, "/")

    assert status == 200
    assert json.loads(body) == [{"id": "bank-loans", "name": "تسهیلات بانکی", "state": "stopped"}]
    assert b"baseUrl" not in page
    assert b"targetSystem" in page


def test_target_system_start_and_stop_are_routed_by_known_id(runs_root: Path) -> None:
    systems = _FakeTargetSystems()

    started = post(runs_root, "/api/targets/bank-loans/start", target_systems=systems)
    stopped = post(runs_root, "/api/targets/bank-loans/stop", target_systems=systems)
    unknown = post(runs_root, "/api/targets/not-configured/start", target_systems=systems)

    assert started == (200, b'{"id": "bank-loans", "state": "running"}')
    assert stopped == (200, b'{"id": "bank-loans", "state": "stopped"}')
    assert unknown[0] == 404
    assert systems.started == ["bank-loans"]
    assert systems.stopped == ["bank-loans"]


@pytest.mark.parametrize(
    ("target_id", "expected_url"),
    [
        ("bank-loans", "http://127.0.0.1:8081"),
        ("procurement", "http://127.0.0.1:8082"),
        ("real-estate", "http://127.0.0.1:8083"),
        ("land-survey", "http://127.0.0.1:8084"),
    ],
)
def test_selected_system_id_resolves_its_address_server_side(
    runs_root: Path, target_id: str, expected_url: str
) -> None:
    factory = _RecordingFactory()
    probed: list[str] = []

    def make_probe(base_url: str, token: str | None) -> _NoProbe:
        del token
        probed.append(base_url)
        return _NoProbe()

    status, _ = post(
        runs_root,
        "/api/runs",
        json.dumps({"stage": "s01_ingest", "target_id": target_id}).encode(),
        runner_factory=factory,
        probe_factory=make_probe,
    )
    deadline = time.monotonic() + 5
    while not factory.targets and time.monotonic() < deadline:
        time.sleep(0.01)

    assert status == 202
    assert probed == [expected_url]


def test_unknown_selected_system_is_refused(runs_root: Path) -> None:
    status, body = post(
        runs_root,
        "/api/runs",
        b'{"stage":"s01_ingest","target_id":"outside"}',
    )

    assert status == 422
    assert json.loads(body)["error"] == "UNKNOWN_TARGET_SYSTEM"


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
    **app_kwargs: Any,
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

    factory = app_kwargs.pop("runner_factory", _scripted_runner)
    app = create_debug_app(runs_root, runner_factory=factory, token=TEST_TOKEN, **app_kwargs)
    _drive(app(scope, receive, send))
    return messages[0]["status"], b"".join(m.get("body", b"") for m in messages[1:])


def _scripted_runner(target: Any = None) -> "_NoopRunner":
    """A runner that never touches the disk or a model: these tests only check HTTP."""
    del target
    return _NoopRunner()


def test_stage_run_rejects_an_unknown_stage_name(runs_root: Path) -> None:
    status, body = post(runs_root, "/api/runs", b'{"stage": "s99_nope", "target_id": "bank-loans"}')

    assert status == 400
    assert json.loads(body)["error"] == "unknown_stage"


def test_page_receives_the_console_token_and_no_placeholder(runs_root: Path) -> None:
    _, _, body = get(runs_root, "/")

    assert b"__CONSOLE_TOKEN__" not in body
    assert f'content="{TEST_TOKEN}"'.encode() in body
    assert "تا این مرحله".encode() in body
    assert b'sel.value = "s07_objectives"' in body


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
    body = b'{"stage": "s01_ingest", "target_id": "bank-loans"}'

    missing = post(runs_root, "/api/runs", body, headers=_post_headers(token=None))
    wrong = post(runs_root, "/api/runs", body, headers=_post_headers(token="guess"))

    assert missing[0] == 403
    assert json.loads(missing[1])["error"] == "invalid_console_token"
    assert wrong[0] == 403
    assert not any(p.name != RUN_ID for p in runs_root.iterdir() if p.is_dir())


class _NoopRunner:
    """Returns at once without running a pipeline, so no background work outlives the test."""

    def run(
        self,
        request: RunRequest,
        *,
        run_id: str | None = None,
        only_stages: frozenset[str] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> RunStatus:
        del request, is_cancelled, only_stages
        return RunStatus(
            run_id=run_id or "noop",
            state=RunState.COMPLETED,
            stage=None,
            started_at=datetime.now(UTC),
        )


def test_queued_run_has_a_folder_while_target_setup_is_pending(runs_root: Path) -> None:
    setup_started = threading.Event()
    release_setup = threading.Event()
    run_finished = threading.Event()

    def build_target() -> None:
        setup_started.set()
        assert release_setup.wait(timeout=5)

    class _TrackingRunner(_NoopRunner):
        def run(
            self,
            request: RunRequest,
            *,
            run_id: str | None = None,
            only_stages: frozenset[str] | None = None,
            is_cancelled: Callable[[], bool] | None = None,
        ) -> RunStatus:
            result = super().run(
                request,
                run_id=run_id,
                only_stages=only_stages,
                is_cancelled=is_cancelled,
            )
            run_finished.set()
            return result

    app = create_debug_app(
        runs_root,
        runner_factory=lambda target: _TrackingRunner(),
        token=TEST_TOKEN,
    )
    starter = _RunStarter(runs_root, lambda target: _TrackingRunner())
    run_id = starter.start("all", "# A", build_target)
    try:
        assert setup_started.wait(timeout=2)
        queued = json.loads(
            (runs_root / run_id / "console/status.json").read_text(encoding="utf-8")
        )
        listed_status, _, listed_body = get(runs_root, "/api/runs", app=app)
        timeline_status, _, _ = get(runs_root, f"/api/runs/{run_id}/timeline", app=app)

        assert queued["state"] == "QUEUED"
        assert listed_status == 200
        assert {item["run_id"]: item["state"] for item in json.loads(listed_body)}[
            run_id
        ] == "QUEUED"
        assert timeline_status == 200
    finally:
        release_setup.set()
    assert run_finished.wait(timeout=2)


def test_target_setup_failure_replaces_queued_status_with_error(runs_root: Path) -> None:
    def fail_setup() -> None:
        msg = "target setup failed"
        raise ValueError(msg)

    starter = _RunStarter(runs_root, _scripted_runner)
    run_id = starter.start("all", "# A", fail_setup)
    status_path = runs_root / run_id / "console/status.json"
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if status_path.is_file():
            data = json.loads(status_path.read_text(encoding="utf-8"))
            if data.get("state") == "ERROR":
                break
        time.sleep(0.01)

    assert data["state"] == "ERROR"
    assert data["error_code"] == "ValueError"


def test_stage_run_with_the_console_token_starts(runs_root: Path) -> None:
    scope_headers = _post_headers()
    body = b'{"stage": "s07_objectives", "target_id": "bank-loans"}'
    messages: list[dict[str, Any]] = []
    sent = {"done": False}
    captured_stages: list[frozenset[str] | None] = []
    run_finished = threading.Event()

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

    class _RecordingRunner(_NoopRunner):
        def run(
            self,
            request: RunRequest,
            *,
            run_id: str | None = None,
            only_stages: frozenset[str] | None = None,
            is_cancelled: Callable[[], bool] | None = None,
        ) -> RunStatus:
            captured_stages.append(only_stages)
            run_finished.set()
            return super().run(
                request,
                run_id=run_id,
                only_stages=only_stages,
                is_cancelled=is_cancelled,
            )

    app = create_debug_app(
        runs_root,
        runner_factory=lambda _target: _RecordingRunner(),
        token=TEST_TOKEN,
    )
    _drive(app(scope, receive, send))

    assert messages[0]["status"] == 202
    assert run_finished.wait(timeout=2)
    assert captured_stages == [frozenset(STAGE_NAMES[:7])]


def test_read_routes_need_the_console_token(runs_root: Path) -> None:
    """Run listings and timelines are refused to a local client that lacks the token."""
    status, _, body = get(runs_root, "/api/runs", [LOCAL_HOST])
    assert status == 403
    assert json.loads(body)["error"] == "invalid_console_token"

    status, _, _ = get(runs_root, f"/api/runs/{RUN_ID}/timeline", [LOCAL_HOST])
    assert status == 403

    status, _, _ = get(runs_root, "/api/runs", [LOCAL_HOST, _token_header("guess")])
    assert status == 403


class _RecordingFactory:
    """Runner factory that records the target inputs of every run it is asked to build."""

    def __init__(self) -> None:
        self.targets: list[object] = []

    def __call__(self, target: object = None) -> _NoopRunner:
        self.targets.append(target)
        return _NoopRunner()


class _NoProbe:
    """A probe double: the target answers 404 and serves no OpenAPI document."""

    def get(self, path: str) -> ProbeResponse:
        del path
        return ProbeResponse(status=404)

    def get_json(self, path: str) -> dict[str, Any]:
        del path
        msg = "no OpenAPI in this test"
        raise OSError(msg)


def test_run_without_a_selected_system_is_refused(runs_root: Path) -> None:
    status, body = post(
        runs_root,
        "/api/runs",
        b'{"stage":"s01_ingest"}',
        runner_factory=_RecordingFactory(),
    )

    assert status == 422
    assert json.loads(body)["error"] == "TARGET_REQUIRED"


class _BlockingFactory:
    """Runner factory whose run lasts until it is asked to stop, like a long stage."""

    def __init__(self) -> None:
        self.finished = threading.Event()

    def __call__(self, target: Any = None) -> "_BlockingRunner":
        del target
        return _BlockingRunner(self.finished)


class _BlockingRunner:
    def __init__(self, finished: threading.Event) -> None:
        self._finished = finished

    def run(
        self,
        request: RunRequest,
        *,
        run_id: str | None = None,
        only_stages: frozenset[str] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> RunStatus:
        del request, only_stages
        deadline = time.monotonic() + 10
        while (is_cancelled is None or not is_cancelled()) and time.monotonic() < deadline:
            time.sleep(0.01)
        self._finished.set()
        return RunStatus(
            run_id=run_id or "blocking",
            state=RunState.CANCELLED,
            stage=None,
            started_at=datetime.now(UTC),
        )


def _call_app(
    app: Callable[[Any, Any, Any], Awaitable[None]], method: str, path: str, body: bytes = b""
) -> tuple[int, dict[str, Any]]:
    """Send one request to an existing app instance, so that its state is shared across calls."""
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": _post_headers(),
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

    _drive(app(scope, receive, send))
    raw = b"".join(m.get("body", b"") for m in messages[1:])
    return messages[0]["status"], json.loads(raw or b"{}")


def _cancel(runs_root: Path, run_id: str, **app_kwargs: Any) -> tuple[int, dict[str, Any]]:
    app = create_debug_app(runs_root, token=TEST_TOKEN, **app_kwargs)
    return _call_app(app, "POST", f"/api/runs/{run_id}/cancel")


def test_stop_ends_the_active_run_and_frees_the_console(runs_root: Path) -> None:
    factory = _BlockingFactory()
    app = create_debug_app(
        runs_root,
        runner_factory=factory,
        token=TEST_TOKEN,
        probe_factory=lambda base_url, bearer_token: _NoProbe(),
    )
    status, body = _call_app(
        app, "POST", "/api/runs", b'{"stage": "all", "target_id": "bank-loans"}'
    )
    assert status == 202
    run_id = body["run_id"]

    stop_status, stop_body = _call_app(app, "POST", f"/api/runs/{run_id}/cancel")
    assert stop_status == 202
    assert stop_body["state"] == "stopping"
    assert factory.finished.wait(timeout=5)


def test_console_startup_marks_interrupted_runs_aborted(runs_root: Path) -> None:
    """A restarted console must not list stale queued or running runs as active."""
    stale_id = "20261125T101501Z-000002"
    stale_dir = runs_root / stale_id
    stale_dir.mkdir()
    for run_id, state in ((RUN_ID, "RUNNING"), (stale_id, "QUEUED")):
        (runs_root / run_id / "status.json").write_text(
            json.dumps({"run_id": run_id, "state": state, "stage": "s02_extract"}),
            encoding="utf-8",
        )

    status, _, body = get(runs_root, "/api/runs", runner_factory=_scripted_runner)

    assert status == 200
    assert all(item["state"] == "ABORTED" for item in json.loads(body))
    for run_id in (RUN_ID, stale_id):
        stored = json.loads((runs_root / run_id / "status.json").read_text(encoding="utf-8"))
        assert stored["state"] == "ABORTED"
        assert stored["error_code"] == "CONSOLE_RESTARTED"


def test_stop_of_a_finished_run_is_refused(runs_root: Path) -> None:
    (runs_root / RUN_ID / "status.json").write_text(
        json.dumps({"run_id": RUN_ID, "state": "COMPLETED", "stage": None}), encoding="utf-8"
    )
    status, body = _cancel(runs_root, RUN_ID, runner_factory=_scripted_runner)

    assert status == 409
    assert body["error"] == "run_not_running"
