"""Integration tests for the FastAPI REST API using TestClient and offline fakes."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar

import pytest
from pydantic import BaseModel, SecretStr

from src.adapters.storage.fs_run_store import FsRunStore
from src.domain.business_model import BlockCoverage, SectionExtractionPayload
from src.domain.run import RunState, RunStatus
from src.entrypoints.api.app import create_app
from src.entrypoints.settings import Settings
from src.ports.llm_provider import LlmRequest, LlmResponse
from src.ports.target_probe import ProbeResponse
from tests.fakes.time_and_ids import FakeClock

if TYPE_CHECKING:
    from collections.abc import Awaitable, MutableMapping
    from pathlib import Path

    from starlette.types import ASGIApp

T = TypeVar("T", bound=BaseModel)


class _SeqIds:
    """Deterministic sequential id source (run ids are built from ``token_hex``)."""

    def __init__(self) -> None:
        self._n = 0

    def token_hex(self, nbytes: int) -> str:
        self._n += 1
        return f"{self._n:0{2 * nbytes}x}"


class _FakeLlm:
    """Offline LlmProvider double with optional blocking gate for concurrency tests."""

    def __init__(self, gate: threading.Event | None = None) -> None:
        self._gate = gate

    def generate_structured(self, request: LlmRequest[T]) -> LlmResponse[T]:
        if self._gate is not None:
            self._gate.wait(timeout=5.0)
        payload = SectionExtractionPayload(
            block_coverage=[
                BlockCoverage(
                    block_id="B-01-01",
                    disposition="context_only",
                    semantic_review="not_required",
                )
            ]
        )
        if request.purpose == "review_business_document_source":
            windows = json.loads(request.user_prompt)["windows"]
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "window_id": item["window_id"],
                            "answer": {"disposition": "context_only", "claims": []},
                        }
                        for item in windows
                    ]
                }
            )
        elif request.purpose == "reconcile_candidates":
            parsed = request.response_schema.model_validate({"assessments": []})
        elif request.purpose == "review_global_inventory":
            parsed = request.response_schema.model_validate({"issues": []})
        elif request.response_schema.__name__ == "ConsolidationPatch" or request.purpose in {
            "build_system_map",
            "generate_security_scenarios",
        }:
            parsed = request.response_schema()
        else:
            parsed = request.response_schema.model_validate(payload.model_dump())
        return LlmResponse(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model="fake-model",
            model_version="1.0",
            duration_ms=5,
        )


class _OfflineProbeFactory:
    """Per-run probe double for tests that start runs: answers without any network access."""

    def __call__(self, base_url: str, bearer_token: str | None) -> _OfflineProbe:
        del base_url, bearer_token
        return _OfflineProbe()


class _OfflineProbe:
    def get(self, path: str) -> ProbeResponse:
        del path
        return ProbeResponse(status=404)

    def get_json(self, path: str) -> dict[str, Any]:
        del path
        msg = "offline test probe"
        raise OSError(msg)


def _valid_body() -> dict[str, object]:
    return {
        "target": {"base_url": "https://orders-qa.internal:8443"},
        "accounts": [
            {"role": "customer", "username": "alice", "password_env": "BAST_PW_ALICE"},
            {"role": "manager", "username": "mina", "password_env": "BAST_PW_MINA"},
        ],
        "api_docs": {"openapi_url": "https://orders-qa.internal:8443/openapi.json"},
        "build": {"build_id": "20261124.3", "version": "1.8.0", "environment": "qa"},
        "document": {"doc_id": "orders-ba", "version": "7", "markdown": "# Orders\nRule text."},
        "run_level": "qa",
        "gate": {
            "fail_on_severity": "medium",
            "potential_policy": "warn",
            "inconclusive_policy": "fail",
        },
        "hints": {"reset_endpoint": "/internal/reset"},
        "rules_override": None,
    }


def _make_settings(tmp_path: Path, token: str = "test-service-token") -> Settings:  # noqa: S107 - test token
    return Settings(
        runs_root=tmp_path / "runs",
        service_token=SecretStr(token),
        target_allowlist=["orders-qa.internal:8443"],
        password_env_prefix="BAST_PW_",
        max_document_bytes=512_000,
    )


def _auth_headers(token: str = "test-service-token") -> dict[str, str]:  # noqa: S107 - test token
    return {"Authorization": f"Bearer {token}"}


def _drive(coro: Awaitable[None]) -> None:
    """Run an ASGI call that never suspends (async handlers only do quick, synchronous work).

    Event loops are avoided on purpose: the test socket guard blocks the Windows proactor loop.
    """
    try:
        coro.__await__().send(None)
    except StopIteration:
        return
    msg = "the request suspended; handlers must not wait on I/O in tests"
    raise AssertionError(msg)


@dataclass(frozen=True)
class _Response:
    """Minimal HTTP response captured from the ASGI app."""

    status_code: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        """Decode the body as JSON."""
        return json.loads(self.body)


class _Client:
    """Drives the ASGI app with one event loop per request (no HTTP client library needed)."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    def get(self, path: str, *, headers: dict[str, str] | None = None) -> _Response:
        """Send a GET request."""
        return self._send("GET", path, None, headers)

    def post(
        self,
        path: str,
        *,
        json: object = None,
        headers: dict[str, str] | None = None,
    ) -> _Response:
        """Send a POST request with an optional JSON body."""
        return self._send("POST", path, json, headers)

    def _send(
        self,
        method: str,
        path: str,
        payload: object,
        headers: dict[str, str] | None,
    ) -> _Response:
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        raw_headers = [(b"content-type", b"application/json")] if payload is not None else []
        raw_headers += [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": raw_headers,
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
        }
        messages: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message: MutableMapping[str, Any]) -> None:
            messages.append(dict(message))

        _drive(self._app(scope, receive, send))
        start = messages[0]
        response_headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
        response_body = b"".join(m.get("body", b"") for m in messages[1:])
        return _Response(start["status"], response_headers, response_body)


@pytest.mark.integration
def test_create_app_fails_fast_when_service_token_missing(tmp_path: Path) -> None:
    """Service must refuse to start if BAST_SERVICE_TOKEN is empty."""
    settings = _make_settings(tmp_path, token="")
    with pytest.raises(ValueError, match="BAST_SERVICE_TOKEN"):
        create_app(settings=settings, llm=_FakeLlm(), probe_factory=_OfflineProbeFactory())


@pytest.mark.integration
def test_healthz_is_open_and_v1_requires_bearer_token(tmp_path: Path) -> None:
    """GET /healthz needs no auth; /v1/runs rejects missing or wrong tokens with 401."""
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        probe_factory=_OfflineProbeFactory(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
    )
    client = _Client(app)

    assert client.get("/healthz").status_code == 200
    no_auth = client.post("/v1/runs", json=_valid_body())
    assert no_auth.status_code == 401
    assert no_auth.json()["code"] == "UNAUTHORIZED"

    bad_auth = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers("wrong"))
    assert bad_auth.status_code == 401
    assert bad_auth.json()["code"] == "UNAUTHORIZED"


@pytest.mark.integration
def test_post_run_lifecycle_artifacts_and_report_not_ready(tmp_path: Path) -> None:
    """Starting a run returns 202, writes metadata without secrets, and finishes COMPLETED."""
    env = {"BAST_PW_ALICE": "super-secret-alice", "BAST_PW_MINA": "super-secret-mina"}
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        probe_factory=_OfflineProbeFactory(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env=env,
    )
    client = _Client(app)

    resp = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert resp.status_code == 202
    data = resp.json()
    run_id = data["run_id"]
    assert data["state"] == "QUEUED"
    assert resp.headers["location"] == f"/v1/runs/{run_id}"

    # Poll until the background thread finishes
    status_data: dict[str, Any] = {}
    for _ in range(50):
        st = client.get(f"/v1/runs/{run_id}", headers=_auth_headers())
        assert st.status_code == 200
        status_data = st.json()
        if status_data["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)

    assert status_data["state"] == "COMPLETED"

    # Status echoes the run's inputs so a caller needs no run-folder access.
    assert status_data["target"] == {"base_url": "https://orders-qa.internal:8443"}
    assert status_data["document"] == {"doc_id": "orders-ba", "version": "7"}
    assert status_data["build"] == {
        "build_id": "20261124.3",
        "version": "1.8.0",
        "environment": "qa",
    }

    # Stage 10 wrote summary.json: the report is served, with no verdict claimed.
    rep = client.get(f"/v1/runs/{run_id}/report", headers=_auth_headers())
    assert rep.status_code == 200
    assert rep.json()["verdict"] == "not_assessed"

    # Cancel on a finished run -> 409 RUN_ALREADY_FINISHED
    cancel = client.post(f"/v1/runs/{run_id}/cancel", headers=_auth_headers())
    assert cancel.status_code == 409
    assert cancel.json()["code"] == "RUN_ALREADY_FINISHED"

    # Verify run folder files and ensure no secret values were persisted
    run_dir = tmp_path / "runs" / run_id
    store = FsRunStore(run_dir.parent)
    assert store.path_for(run_id, "target.json").exists()
    assert store.path_for(run_id, "accounts.json").exists()
    assert store.path_for(run_id, "run_config.json").exists()
    assert store.path_for(run_id, "hints.json").exists()
    assert not store.path_for(run_id, "rules_override.json").exists()
    for path in run_dir.rglob("*"):
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            assert "super-secret-alice" not in content
            assert "super-secret-mina" not in content


@pytest.mark.integration
def test_second_concurrent_run_returns_409_and_cancel_stops_active_run(tmp_path: Path) -> None:
    """While a run is active, a second POST returns 409 RUN_IN_PROGRESS and cancel returns 202."""
    gate = threading.Event()
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(gate=gate),
        probe_factory=_OfflineProbeFactory(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
    )
    client = _Client(app)

    first = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert first.status_code == 202
    active_id = first.json()["run_id"]

    second = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert second.status_code == 409
    assert second.json()["code"] == "RUN_IN_PROGRESS"
    assert active_id in second.json()["message"]

    cancel = client.post(f"/v1/runs/{active_id}/cancel", headers=_auth_headers())
    assert cancel.status_code == 202
    gate.set()

    for _ in range(50):
        st = client.get(f"/v1/runs/{active_id}", headers=_auth_headers()).json()
        if st["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)
    assert st["state"] in {"CANCELLED", "COMPLETED"}


@pytest.mark.integration
def test_startup_marks_leftover_running_and_queued_runs_as_aborted(tmp_path: Path) -> None:
    """On service start, runs left in RUNNING or QUEUED become ABORTED (service_restarted)."""
    runs_root = tmp_path / "runs"
    orphan_dir = runs_root / "20261127T090000Z-dead01"
    orphan_dir.mkdir(parents=True)
    orphan_status = RunStatus(
        run_id="20261127T090000Z-dead01",
        state=RunState.RUNNING,
        stage="s02_extract",
        started_at=datetime(2026, 11, 27, 9, 0, 0, tzinfo=UTC),
    )
    (orphan_dir / "status.json").write_text(orphan_status.model_dump_json(), encoding="utf-8")

    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        probe_factory=_OfflineProbeFactory(),
        clock=FakeClock(),
        ids=_SeqIds(),
    )
    client = _Client(app)

    res = client.get("/v1/runs/20261127T090000Z-dead01", headers=_auth_headers())
    assert res.status_code == 200
    body = res.json()
    assert body["state"] == "ABORTED"
    assert body["error_code"] == "service_restarted"


@pytest.mark.integration
def test_report_endpoint_returns_summary_json_when_present(tmp_path: Path) -> None:
    """When a finished run has summary.json, GET /v1/runs/{id}/report returns 200 with it."""
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "20261127T090000Z-d0e0e1"
    run_dir.mkdir(parents=True)
    done_status = RunStatus(
        run_id="20261127T090000Z-d0e0e1",
        state=RunState.COMPLETED,
        stage="s10_report",
        started_at=datetime(2026, 11, 27, 9, 0, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 27, 9, 5, 0, tzinfo=UTC),
    )
    (run_dir / "status.json").write_text(done_status.model_dump_json(), encoding="utf-8")
    summary = {"gate_status": "INCONCLUSIVE", "confirmed": 0, "inconclusive": 2}
    (run_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")

    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        probe_factory=_OfflineProbeFactory(),
        clock=FakeClock(),
    )
    client = _Client(app)

    res = client.get("/v1/runs/20261127T090000Z-d0e0e1/report", headers=_auth_headers())
    assert res.status_code == 200
    assert res.json() == summary


class _RecordingProbeFactory:
    """Test double for the per-run probe: serves an OpenAPI document and records GETs."""

    def __init__(self) -> None:
        self.targets: list[str] = []
        self.paths: list[str] = []

    def __call__(self, base_url: str, bearer_token: str | None) -> _RecordingProbe:
        self.targets.append(base_url)
        return _RecordingProbe(self)


class _RecordingProbe:
    _OPENAPI: ClassVar[dict[str, object]] = {
        "openapi": "3.0.0",
        "paths": {"/health": {"get": {}}, "/x/{id}": {"get": {}}},
    }

    def __init__(self, owner: _RecordingProbeFactory) -> None:
        self._owner = owner

    def get(self, path: str) -> ProbeResponse:
        self._owner.paths.append(path)
        return ProbeResponse(status=200)

    def get_json(self, path: str) -> dict[str, object]:
        self._owner.paths.append(path)
        return self._OPENAPI


@pytest.mark.integration
def test_a_run_probes_the_requested_target_through_the_probe_factory(tmp_path: Path) -> None:
    """The API builds one GET-only probe per run; the run fetches the OpenAPI document through it
    and probes only the parameter-free GET paths in that document."""
    probes = _RecordingProbeFactory()
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "x", "BAST_PW_MINA": "y"},
        probe_factory=probes,
    )
    client = _Client(app)
    resp = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]
    for _ in range(100):
        if client.get(f"/v1/runs/{run_id}", headers=_auth_headers()).json()["state"] == "COMPLETED":
            break
        time.sleep(0.02)

    assert probes.targets == ["https://orders-qa.internal:8443"]
    assert probes.paths == ["/openapi.json", "/health"]


class _UnreachableOpenApiProbeFactory:
    """Probe double whose OpenAPI fetch raises OSError."""

    def __init__(self) -> None:
        self.json_paths: list[str] = []
        self.get_paths: list[str] = []

    def __call__(self, base_url: str, bearer_token: str | None) -> _UnreachableOpenApiProbe:
        del base_url, bearer_token
        return _UnreachableOpenApiProbe(self)


class _UnreachableOpenApiProbe:
    def __init__(self, owner: _UnreachableOpenApiProbeFactory) -> None:
        self._owner = owner

    def get(self, path: str) -> ProbeResponse:
        self._owner.get_paths.append(path)
        return ProbeResponse(status=404)

    def get_json(self, path: str) -> dict[str, Any]:
        self._owner.json_paths.append(path)
        msg = f"connection refused for {path}"
        raise OSError(msg)


@pytest.mark.integration
def test_run_completes_when_openapi_fetch_raises_oserror(tmp_path: Path) -> None:
    """When get_json raises OSError, the run treats OpenAPI as empty and reaches COMPLETED."""
    probes = _UnreachableOpenApiProbeFactory()
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
        probe_factory=probes,
    )
    client = _Client(app)

    resp = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    status_data: dict[str, Any] = {}
    for _ in range(100):
        status_data = client.get(f"/v1/runs/{run_id}", headers=_auth_headers()).json()
        if status_data["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)

    assert status_data["state"] == "COMPLETED"
    assert probes.json_paths == ["/openapi.json"]
    assert probes.get_paths == []

    probes_artifact = json.loads(FsRunStore(tmp_path / "runs").read_text(run_id, "probes.json"))
    assert probes_artifact == {"requests": []}


class _BlockingOpenApiProbeFactory:
    """Probe double whose OpenAPI fetch blocks on a gate before raising OSError."""

    def __init__(self, entered: threading.Event, release: threading.Event) -> None:
        self._entered = entered
        self._release = release

    def __call__(self, base_url: str, bearer_token: str | None) -> _BlockingOpenApiProbe:
        del base_url, bearer_token
        return _BlockingOpenApiProbe(self._entered, self._release)


class _BlockingOpenApiProbe:
    def __init__(self, entered: threading.Event, release: threading.Event) -> None:
        self._entered = entered
        self._release = release

    def get(self, path: str) -> ProbeResponse:
        del path
        return ProbeResponse(status=404)

    def get_json(self, path: str) -> dict[str, Any]:
        del path
        self._entered.set()
        self._release.wait(timeout=5.0)
        msg = "target unreachable"
        raise OSError(msg)


@pytest.mark.integration
def test_run_transitions_to_running_before_openapi_fetch(tmp_path: Path) -> None:
    """A slow OpenAPI fetch must not leave the run stuck in QUEUED."""
    entered = threading.Event()
    release = threading.Event()
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
        probe_factory=_BlockingOpenApiProbeFactory(entered, release),
    )
    client = _Client(app)

    try:
        resp = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
        assert resp.status_code == 202
        run_id = resp.json()["run_id"]

        assert entered.wait(timeout=2.0)
        status_during_fetch = client.get(f"/v1/runs/{run_id}", headers=_auth_headers()).json()
        assert status_during_fetch["state"] == "RUNNING"
    finally:
        release.set()

    status_data: dict[str, Any] = {}
    for _ in range(100):
        status_data = client.get(f"/v1/runs/{run_id}", headers=_auth_headers()).json()
        if status_data["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)

    assert status_data["state"] == "COMPLETED"


@pytest.mark.integration
def test_status_poll_survives_transient_windows_permission_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transient PermissionError on status.json read/write must not fail polling or the run."""
    orig_read = FsRunStore.read_text
    orig_write = FsRunStore.write_json
    faults = {"read_failed": False, "write_failed": False}

    def flaky_read(self: FsRunStore, run_id: str, rel_path: str) -> str:
        if rel_path == "status.json" and not faults["read_failed"]:
            faults["read_failed"] = True
            msg = "simulated Windows sharing violation on read"
            raise PermissionError(msg)
        return orig_read(self, run_id, rel_path)

    def flaky_write(self: FsRunStore, run_id: str, rel_path: str, payload: Any) -> Any:
        if (
            rel_path == "status.json"
            and isinstance(payload, RunStatus)
            and payload.state == RunState.RUNNING
            and not faults["write_failed"]
        ):
            faults["write_failed"] = True
            msg = "simulated Windows sharing violation on replace"
            raise PermissionError(msg)
        return orig_write(self, run_id, rel_path, payload)

    monkeypatch.setattr(FsRunStore, "read_text", flaky_read)
    monkeypatch.setattr(FsRunStore, "write_json", flaky_write)

    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        probe_factory=_OfflineProbeFactory(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
    )
    client = _Client(app)

    resp = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    status_data: dict[str, Any] = {}
    for _ in range(100):
        st = client.get(f"/v1/runs/{run_id}", headers=_auth_headers())
        assert st.status_code == 200
        status_data = st.json()
        if status_data["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)

    assert status_data["state"] == "COMPLETED"
    assert faults == {"read_failed": True, "write_failed": True}

    second = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert second.status_code == 202
    second_id = second.json()["run_id"]
    for _ in range(100):
        st2 = client.get(f"/v1/runs/{second_id}", headers=_auth_headers()).json()
        if st2["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)
    assert st2["state"] == "COMPLETED"


class _CancellableOpenApiProbeFactory:
    """Probe double whose OpenAPI fetch blocks until closed and tracks thread exit."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.closed = False

    def __call__(self, base_url: str, bearer_token: str | None) -> _CancellableOpenApiProbe:
        del base_url, bearer_token
        return _CancellableOpenApiProbe(self)


class _CancellableOpenApiProbe:
    def __init__(self, owner: _CancellableOpenApiProbeFactory) -> None:
        self._owner = owner

    def get(self, path: str) -> ProbeResponse:
        del path
        return ProbeResponse(status=404)

    def get_json(self, path: str) -> dict[str, Any]:
        del path
        self._owner.entered.set()
        try:
            self._owner.release.wait(timeout=5.0)
            msg = "cancelled"
            raise OSError(msg)
        finally:
            self._owner.finished.set()

    def close(self) -> None:
        self._owner.closed = True
        self._owner.release.set()


@pytest.mark.integration
def test_cancel_during_slow_openapi_fetch_stops_promptly_without_leaking_thread(
    tmp_path: Path,
) -> None:
    """Cancelling during OpenAPI fetch aborts the fetch promptly and reaps the fetch thread."""
    probes = _CancellableOpenApiProbeFactory()
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
        probe_factory=probes,
    )
    client = _Client(app)

    try:
        resp = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
        assert resp.status_code == 202
        run_id = resp.json()["run_id"]

        assert probes.entered.wait(timeout=2.0)
        started_cancel = time.monotonic()
        cancel = client.post(f"/v1/runs/{run_id}/cancel", headers=_auth_headers())
        assert cancel.status_code == 202

        status_data: dict[str, Any] = {}
        for _ in range(100):
            status_data = client.get(f"/v1/runs/{run_id}", headers=_auth_headers()).json()
            if status_data["state"] not in {"QUEUED", "RUNNING"}:
                break
            time.sleep(0.02)
        elapsed = time.monotonic() - started_cancel
    finally:
        probes.release.set()

    assert status_data["state"] == "CANCELLED"
    assert elapsed < 1.0
    assert probes.closed is True
    assert probes.finished.is_set()


class _TwoPathProbeFactory:
    """Probe double serving two parameter-free GET paths (200 and 403)."""

    def __call__(self, base_url: str, bearer_token: str | None) -> _TwoPathProbe:
        del base_url, bearer_token
        return _TwoPathProbe()


class _TwoPathProbe:
    _OPENAPI: ClassVar[dict[str, Any]] = {
        "openapi": "3.0.0",
        "paths": {
            "/health": {"get": {}},
            "/admin/audit": {"get": {}},
            "/orders/{order_id}": {"get": {}},
            "/orders": {"post": {}},
        },
    }
    _STATUSES: ClassVar[dict[str, int]] = {"/health": 200, "/admin/audit": 403}

    def get(self, path: str) -> ProbeResponse:
        return ProbeResponse(status=self._STATUSES.get(path, 404))

    def get_json(self, path: str) -> dict[str, Any]:
        del path
        return self._OPENAPI


@pytest.mark.integration
def test_run_writes_probes_and_summary_for_two_get_paths_ok_and_denied(tmp_path: Path) -> None:
    """A run with two parameter-free GET paths (200 and 403) records exact probes and summary."""
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
        probe_factory=_TwoPathProbeFactory(),
    )
    client = _Client(app)

    resp = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    status_data: dict[str, Any] = {}
    for _ in range(100):
        status_data = client.get(f"/v1/runs/{run_id}", headers=_auth_headers()).json()
        if status_data["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)

    assert status_data["state"] == "COMPLETED"

    store = FsRunStore(tmp_path / "runs")
    probes_data = json.loads(store.read_text(run_id, "probes.json"))
    assert probes_data == {
        "requests": [
            {"method": "GET", "path": "/health", "status": 200},
            {"method": "GET", "path": "/admin/audit", "status": 403},
        ]
    }

    summary_disk = json.loads(store.read_text(run_id, "summary.json"))
    report_resp = client.get(f"/v1/runs/{run_id}/report", headers=_auth_headers())
    assert report_resp.status_code == 200
    assert report_resp.json() == summary_disk
    assert summary_disk["run_id"] == run_id
    assert summary_disk["verdict"] == "not_assessed"
    assert summary_disk["probes"] == {"total": 2, "ok": 1, "denied": 1, "errors": 0}


@pytest.mark.integration
def test_target_token_env_must_use_the_token_prefix_and_be_set(tmp_path: Path) -> None:
    """A caller cannot name an arbitrary variable (such as the service token) as the probe token."""
    env = {
        "BAST_PW_ALICE": "pw1",
        "BAST_PW_MINA": "pw2",
        "BAST_SERVICE_TOKEN": "test-service-token",
        "BAST_TARGET_TOKEN_QA": "qa-probe-token",
    }
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        probe_factory=_OfflineProbeFactory(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env=env,
    )
    client = _Client(app)

    def body_with_token(token_env: str) -> dict[str, Any]:
        body = _valid_body()
        body["target"] = {"base_url": "https://orders-qa.internal:8443", "token_env": token_env}
        return body

    # The service token is not a probe token, even though it is set in the environment.
    leaked = client.post(
        "/v1/runs", json=body_with_token("BAST_SERVICE_TOKEN"), headers=_auth_headers()
    )
    assert leaked.status_code == 422
    assert leaked.json()["code"] == "VALIDATION_ERROR"

    lowercase = client.post(
        "/v1/runs", json=body_with_token("bast_target_token_qa"), headers=_auth_headers()
    )
    assert lowercase.status_code == 422

    missing = client.post(
        "/v1/runs", json=body_with_token("BAST_TARGET_TOKEN_PROD"), headers=_auth_headers()
    )
    assert missing.status_code == 422
    assert missing.json()["code"] == "TARGET_TOKEN_MISSING"
    assert "qa-probe-token" not in str(missing.json())

    ok = client.post(
        "/v1/runs", json=body_with_token("BAST_TARGET_TOKEN_QA"), headers=_auth_headers()
    )
    assert ok.status_code == 202


@pytest.mark.integration
def test_target_url_with_a_path_or_bad_port_is_422_not_500(tmp_path: Path) -> None:
    """Only a canonical origin reaches the probe; malformed URLs are refused, never crash."""
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        probe_factory=_OfflineProbeFactory(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
    )
    client = _Client(app)

    for base_url in ("https://orders-qa.internal:8443/admin", "https://orders-qa.internal:99999"):
        body = _valid_body()
        body["target"] = {"base_url": base_url}
        resp = client.post("/v1/runs", json=body, headers=_auth_headers())
        assert resp.status_code == 422, base_url
        assert resp.json()["code"] == "VALIDATION_ERROR"
